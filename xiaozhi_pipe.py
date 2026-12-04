#!/usr/bin/env python3
"""
Xiaozhi MCP WebSocket <-> stdio bridge for 喵伴 -> Codex.
Implements the exact bidirectional newline JSON-RPC protocol of official `78/mcp-calculator/mcp_pipe.py`,
with status hooks for the local web control center and standalone CLI support.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

logger = logging.getLogger("xiaozhi_pipe")

BASE_DIR = Path(__file__).resolve().parent
MCP_SERVER_SCRIPT = BASE_DIR / "codex_mcp_server.py"

PLATFORM_DOMAINS = {
    "cyberai": ("cyberai.top", "cyberailife.com"),
    "xiaozhi": ("xiaozhi.me", "tenclass.net"),
}
PLATFORM_NAMES = {"cyberai": "赛搏 Ai", "xiaozhi": "小智", "unknown": "MCP 平台"}


def identify_platform(hostname: str) -> str:
    hostname = hostname.casefold().rstrip(".")
    for platform, domains in PLATFORM_DOMAINS.items():
        if any(hostname == domain or hostname.endswith("." + domain) for domain in domains):
            return platform
    return "unknown"


def parse_endpoint(url: str):
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise ValueError("MCP 接入点的主机名或端口无效。") from None
    if parsed.scheme not in {"ws", "wss"} or not parsed.hostname or port == 0 or any(ch.isspace() for ch in url):
        raise ValueError("请输入有效的 wss:// 或 ws:// MCP 接入点。")
    return parsed


class XiaozhiBridgeController:
    """Manages a background asyncio loop connecting Xiaozhi's wss:// MCP endpoint to codex_mcp_server.py."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._operations = threading.RLock()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._status = "disconnected"  # disconnected | connecting | connected | error
        self._last_error = ""
        self._endpoint_masked = ""
        self._endpoint_url = ""
        self._platform = "unknown"
        self._connected_at = ""
        self._call_count = 0
        self._successful_tool_calls = 0
        self._tools_discovered = 0
        self._retry_at = None
        self._http_error = None
        self._logs: List[str] = []

    def _log(self, msg: str) -> None:
        if self._endpoint_url:
            msg = msg.replace(self._endpoint_url, self._endpoint_masked)
        stamp = datetime.now().strftime("%H:%M:%S")
        entry = f"[{stamp}] {msg}"
        with self._lock:
            self._logs.append(entry)
            if len(self._logs) > 80:
                self._logs = self._logs[-80:]
        logger.info("%s", msg)

    @staticmethod
    def mask_endpoint(url: str) -> str:
        if not url:
            return ""
        try:
            parsed = parse_endpoint(url)
        except ValueError:
            return "[地址已隐藏]"
        hostname = parsed.hostname
        host = f"[{hostname}]" if ":" in hostname else hostname
        authority = f"{host}:{parsed.port}" if parsed.port is not None else host
        return f"{parsed.scheme}://{authority}/…"

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "status": self._status,
                "last_error": self._last_error,
                "endpoint_masked": self._endpoint_masked,
                "platform": self._platform,
                "platform_name": PLATFORM_NAMES[self._platform],
                "connected_at": self._connected_at,
                "call_count": self._call_count,
                "successful_tool_calls": self._successful_tool_calls,
                "tools_discovered": self._tools_discovered,
                "retry_at": self._retry_at,
                "http_error": self._http_error,
                "logs": list(self._logs[-30:]),
            }

    def start(self, endpoint_url: str) -> Dict[str, Any]:
        url = (endpoint_url or "").strip()
        parsed = parse_endpoint(url)
        with self._operations:
            if self._endpoint_url == url and self._thread and self._thread.is_alive() and not self._stop_event.is_set():
                return self.get_state()
            self.stop()
            with self._lock:
                self._stop_event.clear()
                self._status = "connecting"
                self._last_error = ""
                self._endpoint_url = url
                self._endpoint_masked = self.mask_endpoint(url)
                self._platform = identify_platform(parsed.hostname)
                self._successful_tool_calls = 0
                self._log(f"准备连接 {PLATFORM_NAMES[self._platform]} 的接入点 {self._endpoint_masked}")
                self._thread = threading.Thread(target=self._run_loop_thread, args=(url,), daemon=True)
                self._thread.start()
        return self.get_state()

    def stop(self) -> Dict[str, Any]:
        with self._operations:
            return self._stop_bridge()

    def _stop_bridge(self) -> Dict[str, Any]:
        with self._lock:
            self._stop_event.set()
            loop = self._loop
            thread = self._thread

        if loop and loop.is_running():
            for task in asyncio.all_tasks(loop):
                loop.call_soon_threadsafe(task.cancel)

        if thread and thread.is_alive():
            thread.join(timeout=6)
            if thread.is_alive():
                raise RuntimeError("桥接正在关闭，请稍后再试。")

        with self._lock:
            self._thread = None
            self._loop = None
            self._status = "disconnected"
            self._connected_at = ""
            self._last_error = ""
            self._http_error = None
            self._retry_at = None
            self._tools_discovered = 0
            self._endpoint_url = ""
            if thread:
                self._log("桥接已停止。")
        return self.get_state()

    def _run_loop_thread(self, endpoint_url: str) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        with self._lock:
            self._loop = loop
        try:
            loop.run_until_complete(self._connect_with_retry(endpoint_url))
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            error = str(exc).replace(endpoint_url, self._endpoint_masked)
            with self._lock:
                self._status = "error"
                self._last_error = error
            self._log(f"桥接循环异常退出：{error}")
        finally:
            try:
                loop.close()
            except Exception:
                pass
            with self._lock:
                self._loop = None
                if self._stop_event.is_set():
                    self._status = "disconnected"

    async def _connect_with_retry(self, uri: str) -> None:
        try:
            import websockets  # type: ignore
        except ImportError:
            with self._lock:
                self._status = "error"
                self._last_error = "缺少 websockets 库，请使用项目 .venv/bin/python 启动。"
            self._log(self._last_error)
            return

        backoff = 1
        attempt = 0

        while not self._stop_event.is_set():
            try:
                if attempt > 0:
                    self._log(f"等待 {backoff} 秒后进行第 {attempt} 次重连...")
                    await asyncio.sleep(backoff)
                    if self._stop_event.is_set():
                        break

                with self._lock:
                    self._status = "connecting"
                    self._retry_at = None

                await self._run_single_session(websockets, uri)
                backoff = 1
                attempt = 0
            except asyncio.CancelledError:
                break
            except Exception as exc:
                attempt += 1
                backoff = min(backoff * 2, 60)
                error = str(exc).replace(uri, self._endpoint_masked)
                response = getattr(exc, "response", None)
                with self._lock:
                    self._status = "error"
                    self._last_error = error
                    self._http_error = getattr(response, "status_code", None)
                    self._retry_at = time.time() + backoff
                    self._tools_discovered = 0
                self._log(f"连接中断（第 {attempt} 次）：{error}")

    async def _run_single_session(self, websockets: Any, uri: str) -> None:
        process: Optional[subprocess.Popen] = None
        try:
            async with websockets.connect(uri, ping_interval=20, ping_timeout=20, close_timeout=2) as ws:
                with self._lock:
                    self._status = "connected"
                    self._last_error = ""
                    self._http_error = None
                    self._successful_tool_calls = 0
                    self._connected_at = datetime.now().strftime("%H:%M:%S")
                self._log(f"已连通 {PLATFORM_NAMES[self._platform]} 的 MCP 网关，等待工具发现。")

                process = subprocess.Popen(
                    [sys.executable, str(MCP_SERVER_SCRIPT)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    bufsize=1,
                    env=os.environ.copy(),
                )
                self._log("本地 codex_mcp_server.py 子进程已启动。")
                pending_methods = {}

                async def ws_to_proc() -> None:
                    assert process is not None and process.stdin is not None
                    while not self._stop_event.is_set():
                        message = await ws.recv()
                        if isinstance(message, bytes):
                            message = message.decode("utf-8", errors="replace")
                        # Log tool calls cleanly
                        try:
                            parsed = json.loads(message)
                            m = parsed.get("method", "")
                            request_id = parsed.get("id")
                            if m in {"tools/list", "tools/call"} and isinstance(request_id, (str, int)):
                                pending_methods[request_id] = m
                            if m == "tools/call":
                                tname = (parsed.get("params") or {}).get("name", "")
                                with self._lock:
                                    self._call_count += 1
                                self._log(f"收到喵伴语音工具调用：{tname}")
                            elif m == "tools/list":
                                self._log("云端正在读取 Codex 工具列表。")
                        except Exception:
                            pass
                        process.stdin.write(message + "\n")
                        process.stdin.flush()

                async def proc_to_ws() -> None:
                    assert process is not None and process.stdout is not None
                    while not self._stop_event.is_set():
                        data = await asyncio.to_thread(process.stdout.readline)
                        if not data:
                            self._log("MCP 子进程输出已结束。")
                            break
                        await ws.send(data)
                        reply = json.loads(data)
                        method = pending_methods.pop(reply.get("id"), None)
                        result = reply.get("result")
                        if isinstance(result, dict) and not result.get("isError", False):
                            if method == "tools/list":
                                count = len(result.get("tools", []))
                                with self._lock:
                                    self._tools_discovered = count
                                self._log(f"已将 {count} 个 Codex 工具提供给云端。")
                            elif method == "tools/call":
                                with self._lock:
                                    self._successful_tool_calls += 1

                async def stderr_pump() -> None:
                    assert process is not None and process.stderr is not None
                    while not self._stop_event.is_set():
                        err_line = await asyncio.to_thread(process.stderr.readline)
                        if not err_line:
                            break
                        cleaned = err_line.strip()
                        if cleaned:
                            self._log(cleaned)

                await asyncio.gather(ws_to_proc(), proc_to_ws(), stderr_pump())
        finally:
            if process is not None:
                try:
                    if process.stdin and not process.stdin.closed:
                        process.stdin.close()
                    process.terminate()
                    process.wait(timeout=3)
                except Exception:
                    try:
                        process.kill()
                    except Exception:
                        pass


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [XIAOZHI-PIPE] %(levelname)s %(message)s",
    )
    endpoint = os.environ.get("MCP_ENDPOINT", "").strip()
    if not endpoint:
        print("请先设置环境变量 MCP_ENDPOINT='wss://你的小智接入点地址'", file=sys.stderr)
        sys.exit(1)

    ctrl = XiaozhiBridgeController()
    ctrl.start(endpoint)
    try:
        while True:
            threading.Event().wait(1)
    except KeyboardInterrupt:
        ctrl.stop()


if __name__ == "__main__":
    main()
