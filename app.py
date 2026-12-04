#!/usr/bin/env python3
"""
Local Web Control Center & Live Monitor for 喵伴 -> Codex Voice Development.
Runs on http://127.0.0.1:8787 (configurable via PORT env var).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import mimetypes
import os
import re
import subprocess
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict

import codex_desktop
import codex_engine
import codex_mcp_server
from xiaozhi_pipe import XiaozhiBridgeController, identify_platform, parse_endpoint

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [APP] %(levelname)s %(message)s",
)
logger = logging.getLogger("miaoban_codex_app")

BASE_DIR = Path(__file__).resolve().parent
INSTANCE = hashlib.sha256(str(BASE_DIR).encode()).hexdigest()[:16]
WEB_DIR = BASE_DIR / "web"
AVATAR_DIR = codex_engine.DATA_DIR / "avatars"
AVATAR_META_FILE = codex_engine.DATA_DIR / "avatars.json"
VALID_AVATAR_STATES = ("idle", "listening", "working", "codex_idle", "codex_error", "done", "thinking", "confirm")
ALLOWED_AVATAR_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm", ".mov"}
PORT = int(os.environ.get("PORT", "8787"))

BRIDGE = XiaozhiBridgeController()


def load_avatars() -> Dict[str, Dict[str, str]]:
    codex_engine._ensure_dirs()
    AVATAR_DIR.mkdir(parents=True, exist_ok=True)
    if AVATAR_META_FILE.exists():
        try:
            data = json.loads(AVATAR_META_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_avatars(meta: Dict[str, Dict[str, str]]) -> None:
    codex_engine._ensure_dirs()
    AVATAR_DIR.mkdir(parents=True, exist_ok=True)
    AVATAR_META_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def run_mcp_selftest() -> Dict[str, Any]:
    """Spawn codex_mcp_server.py and perform a genuine JSON-RPC initialize + tools/list + tools/call check."""
    proc = subprocess.Popen(
        [sys.executable, str(BASE_DIR / "codex_mcp_server.py")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    assert proc.stdin is not None and proc.stdout is not None
    try:
        requests = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "local-selftest", "version": "1.0"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "codex_list_projects", "arguments": {}},
            },
        ]
        for req in requests:
            proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
        proc.stdin.flush()
        proc.stdin.close()

        responses = []
        for _ in range(3):
            line = proc.stdout.readline()
            if not line:
                break
            responses.append(json.loads(line))

        proc.wait(timeout=5)
        tools = []
        if len(responses) >= 2:
            tools = [t["name"] for t in (responses[1].get("result") or {}).get("tools", [])]
        sample_reply = ""
        if len(responses) >= 3:
            content = (responses[2].get("result") or {}).get("content", [])
            if content:
                parsed = json.loads(content[0].get("text", "{}"))
                sample_reply = parsed.get("voice_reply", "")

        return {
            "ok": len(responses) == 3 and len(tools) >= 7,
            "tool_count": len(tools),
            "tools": tools,
            "sample_voice_reply": sample_reply,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        try:
            proc.terminate()
        except Exception:
            pass


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        # Keep terminal quiet for frequent polling
        if any(route in (str(args[0]) if args else "") for route in ("/api/state", "/api/connection")):
            return
        logger.info("%s - %s", self.address_string(), fmt % args)

    def _send_json(self, data: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {}

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]

        if path == "/api/connection":
            cfg = codex_engine.load_config()
            endpoint = cfg.get("mcp_endpoint", "")
            status = BRIDGE.get_state()
            status.pop("logs", None)
            status.pop("last_error", None)
            if endpoint and status.get("platform") == "unknown":
                try:
                    status["platform"] = identify_platform(parse_endpoint(endpoint).hostname)
                except ValueError:
                    pass
            self._send_json({
                "service": "miaoban-codex-voice",
                "instance": INSTANCE,
                "codex_installed": bool(codex_engine.find_codex_binary()),
                "has_endpoint": bool(endpoint),
                "bridge": status,
            })
            return

        if path in ("/", "/index.html"):
            index_file = WEB_DIR / "index.html"
            if not index_file.exists():
                self.send_error(HTTPStatus.NOT_FOUND, "index.html not found")
                return
            data = index_file.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if path in ("/stage", "/stage.html"):
            stage_file = WEB_DIR / "stage.html"
            if not stage_file.exists():
                self.send_error(HTTPStatus.NOT_FOUND, "stage.html not found")
                return
            data = stage_file.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if path.startswith("/avatars/"):
            fname = Path(path[len("/avatars/"):]).name
            target = (AVATAR_DIR / fname).resolve()
            if not target.exists() or target.parent != AVATAR_DIR.resolve():
                self.send_error(HTTPStatus.NOT_FOUND, "Avatar not found")
                return
            ctype, _ = mimetypes.guess_type(str(target))
            data = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/api/state":
            cfg = codex_engine.load_config()
            proj_info = codex_engine.list_projects()
            codex_bin = codex_engine.find_codex_binary()
            desktop_info = codex_desktop.list_desktop_sessions(limit=10)
            safe_cfg = {
                "workspace_root": cfg["workspace_root"],
                "workdir": cfg["workdir"],
                "sandbox_mode": cfg["sandbox_mode"],
                "model": cfg.get("model", ""),
                "wait_seconds": cfg.get("wait_seconds", 6),
                "has_endpoint": bool(cfg.get("mcp_endpoint")),
                "endpoint_masked": XiaozhiBridgeController.mask_endpoint(cfg.get("mcp_endpoint", "")),
            }
            self._send_json({
                "codex_installed": bool(codex_bin),
                "codex_bin": codex_bin or "",
                "config": safe_cfg,
                "projects": proj_info["projects"],
                "desktop": desktop_info,
                "avatars": load_avatars(),
                "bridge": BRIDGE.get_state(),
                "tasks": list(reversed(codex_engine.load_tasks()[-20:])),
                "tools": [
                    {"name": t["name"], "description": t["description"]}
                    for t in codex_mcp_server.TOOLS_SCHEMA
                ],
            })
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        try:
            body = self._read_json()

            if path == "/api/config":
                updates: Dict[str, Any] = {}
                for k in ("workspace_root", "workdir", "sandbox_mode", "model", "wait_seconds"):
                    if k in body:
                        updates[k] = body[k]
                if body.get("mcp_endpoint"):
                    endpoint_val = str(body["mcp_endpoint"]).strip()
                    parse_endpoint(endpoint_val)
                    updates["mcp_endpoint"] = endpoint_val
                cfg = codex_engine.save_config(updates)
                self._send_json({
                    "ok": True,
                    "workdir": cfg["workdir"],
                    "sandbox_mode": cfg["sandbox_mode"],
                    "has_endpoint": bool(cfg.get("mcp_endpoint")),
                })
                return

            if path == "/api/bridge/start":
                endpoint = str(body.get("mcp_endpoint") or "").strip()
                if endpoint:
                    parse_endpoint(endpoint)
                    codex_engine.save_config({"mcp_endpoint": endpoint})
                else:
                    endpoint = codex_engine.load_config().get("mcp_endpoint", "").strip()
                if not endpoint:
                    self._send_json(
                        {"ok": False, "error": "请先粘贴小智控制台的 wss:// MCP 接入点地址。"},
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                state = BRIDGE.start(endpoint)
                self._send_json({"ok": True, "bridge": state})
                return

            if path == "/api/bridge/stop":
                state = BRIDGE.stop()
                self._send_json({"ok": True, "bridge": state})
                return

            if path == "/api/avatar/upload":
                state = str(body.get("state") or "").strip()
                if state not in VALID_AVATAR_STATES:
                    self._send_json({"ok": False, "error": f"不支持的状态：{state}"}, status=400)
                    return
                filename = Path(str(body.get("filename") or "avatar.png")).name
                ext = Path(filename).suffix.lower()
                if ext not in ALLOWED_AVATAR_EXTS:
                    self._send_json({"ok": False, "error": f"不支持的文件格式：{ext}"}, status=400)
                    return
                b64 = str(body.get("data_base64") or "")
                if "," in b64:
                    b64 = b64.split(",", 1)[1]
                raw = base64.b64decode(b64)
                if len(raw) > 30 * 1024 * 1024:
                    self._send_json({"ok": False, "error": "单个素材请控制在 30MB 以内"}, status=400)
                    return
                AVATAR_DIR.mkdir(parents=True, exist_ok=True)
                safe_name = f"{state}_{int(os.times().elapsed * 1000) % 1000000}{ext}"
                out_path = AVATAR_DIR / safe_name
                out_path.write_bytes(raw)
                media_type = "video" if ext in (".mp4", ".webm", ".mov") else "image"
                meta = load_avatars()
                meta[state] = {
                    "url": f"/avatars/{safe_name}",
                    "type": media_type,
                    "filename": filename,
                }
                save_avatars(meta)
                self._send_json({"ok": True, "state": state, "avatar": meta[state], "avatars": meta})
                return

            if path == "/api/avatar/clear":
                state = str(body.get("state") or "").strip()
                meta = load_avatars()
                if state == "all":
                    meta = {}
                elif state in meta:
                    meta.pop(state, None)
                save_avatars(meta)
                self._send_json({"ok": True, "avatars": meta})
                return

            if path == "/api/desktop/select":
                tid = str(body.get("thread_id") or "").strip()
                if not tid:
                    self._send_json({"ok": False, "error": "缺少 thread_id"}, status=400)
                    return
                codex_desktop.set_default_desktop_thread_id(tid)
                self._send_json({"ok": True, "thread_id": tid})
                return

            if path == "/api/desktop/send":
                msg = str(body.get("message") or "").strip()
                tid = body.get("thread_id")
                res = codex_desktop.send_to_desktop_session(message=msg, thread_query=tid)
                self._send_json(res)
                return

            if path == "/api/desktop/reply":
                tid = body.get("thread_id")
                res = codex_desktop.read_desktop_reply(thread_query=tid)
                self._send_json(res)
                return

            if path == "/api/test/selftest":
                self._send_json(run_mcp_selftest())
                return

            if path == "/api/test/git":
                self._send_json(codex_engine.get_workspace_summary())
                return

            if path == "/api/test/run":
                prompt = str(body.get("prompt") or "").strip()
                if not prompt:
                    self._send_json({"ok": False, "error": "请输入要发给 Codex 的指令"}, status=400)
                    return
                if body.get("continue_last"):
                    res = codex_engine.continue_codex_task(prompt=prompt)
                else:
                    res = codex_engine.start_codex_task(
                        prompt=prompt,
                        sandbox_mode=body.get("sandbox_mode"),
                        wait_seconds=2,
                    )
                self._send_json(res)
                return

            if path == "/api/test/stop":
                res = codex_engine.stop_codex_task(task_id=body.get("task_id"))
                self._send_json(res)
                return

            self.send_error(HTTPStatus.NOT_FOUND, "Unknown API")
        except ValueError as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            logger.exception("API error on %s", path)
            self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)


def main() -> None:
    cfg = codex_engine.load_config()
    if os.environ.get("AUTO_CONNECT", "").lower() in ("1", "true", "yes") and cfg.get("mcp_endpoint"):
        try:
            BRIDGE.start(cfg["mcp_endpoint"])
        except Exception as exc:
            logger.warning("Auto-connect failed: %s", exc)

    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    logger.info("喵伴语音控 Codex 控制台已启动：http://127.0.0.1:%d", PORT)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("正在关闭服务...")
    finally:
        BRIDGE.stop()
        server.server_close()


if __name__ == "__main__":
    main()
