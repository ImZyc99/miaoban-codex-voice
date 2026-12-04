#!/usr/bin/env python3
"""
Core task manager and Codex CLI executor for 喵伴 (Xiaozhi MCP) -> Codex voice development.
Designed to be safe, voice-friendly (fast replies without MCP timeouts), and stateful across runs.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("codex_engine")

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CONFIG_FILE = DATA_DIR / "config.json"
STATE_FILE = DATA_DIR / "tasks.json"
LOG_DIR = DATA_DIR / "logs"

_ENV_WS = os.environ.get("MIAOBAN_WORKSPACE", "").strip()
DEFAULT_WORKSPACE_ROOT = _ENV_WS if (_ENV_WS and Path(_ENV_WS).is_dir()) else str(BASE_DIR.parent)
VALID_SANDBOX_MODES = ("read-only", "workspace-write")

_LOCK = threading.RLock()
_ACTIVE_PROCS: Dict[str, subprocess.Popen] = {}


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)


def find_codex_binary() -> Optional[str]:
    # Prefer the Codex Desktop app's bundled binary first (matches ~/.codex/config.toml
    # models like gpt-6.2-astra and shared Desktop session format), then fall back to PATH.
    for candidate in (
        Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"),
        Path("/Applications/Codex.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"),
    ):
        if candidate.exists() and os.access(candidate, os.X_OK):
            return str(candidate)
    found = shutil.which("codex")
    if found:
        return found
    for candidate in (
        Path.home() / ".local" / "bin" / "codex",
        Path("/usr/local/bin/codex"),
        Path("/opt/homebrew/bin/codex"),
    ):
        if candidate.exists() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def load_config() -> Dict[str, Any]:
    _ensure_dirs()
    defaults: Dict[str, Any] = {
        "workspace_root": DEFAULT_WORKSPACE_ROOT,
        "workdir": DEFAULT_WORKSPACE_ROOT,
        "sandbox_mode": "workspace-write",
        "model": "",
        "mcp_endpoint": os.environ.get("MCP_ENDPOINT", ""),
        "wait_seconds": 6,
    }
    if CONFIG_FILE.exists():
        try:
            saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                defaults.update(saved)
        except Exception as exc:
            logger.warning("Failed to read config.json: %s", exc)
    # Environment override takes precedence if explicitly set at launch
    if os.environ.get("MCP_ENDPOINT"):
        defaults["mcp_endpoint"] = os.environ["MCP_ENDPOINT"]
    return defaults


def save_config(updates: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        cfg = load_config()
        for key in ("workspace_root", "workdir", "sandbox_mode", "model", "mcp_endpoint", "wait_seconds"):
            if key in updates and updates[key] is not None:
                val = updates[key]
                if key == "sandbox_mode" and val not in VALID_SANDBOX_MODES:
                    continue
                if key in ("workspace_root", "workdir"):
                    p = Path(str(val)).expanduser().resolve()
                    if not p.exists() or not p.is_dir():
                        raise ValueError(f"目录不存在：{p}")
                    val = str(p)
                if key == "wait_seconds":
                    val = max(0, min(20, int(val)))
                cfg[key] = val
        _ensure_dirs()
        CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        return cfg


def load_tasks() -> List[Dict[str, Any]]:
    _ensure_dirs()
    if not STATE_FILE.exists():
        return []
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception as exc:
        logger.warning("Failed to read tasks.json: %s", exc)
        return []


def _save_tasks(tasks: List[Dict[str, Any]]) -> None:
    _ensure_dirs()
    # Keep latest 50 tasks
    trimmed = tasks[-50:]
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(trimmed, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATE_FILE)


def _update_task(task_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
    with _LOCK:
        tasks = load_tasks()
        for task in tasks:
            if task["id"] == task_id:
                task.update(fields)
                task["updated_at"] = _now_iso()
                _save_tasks(tasks)
                return dict(task)
    return None


def _append_event(task_id: str, text: str) -> None:
    with _LOCK:
        tasks = load_tasks()
        for task in tasks:
            if task["id"] == task_id:
                events = task.setdefault("events", [])
                events.append(f"[{datetime.now().strftime('%H:%M:%S')}] {text}")
                if len(events) > 80:
                    task["events"] = events[-80:]
                task["last_step"] = text
                task["updated_at"] = _now_iso()
                _save_tasks(tasks)
                return


def summarize_for_voice(text: str, max_chars: int = 210) -> str:
    """Clean markdown/code blocks into concise spoken Chinese/text suitable for 喵伴 TTS."""
    if not text:
        return ""
    # Replace fenced code blocks with a brief spoken marker
    cleaned = re.sub(r"```[\s\S]*?```", "（包含代码片段，可在电脑屏幕查看）", text)
    # Remove inline markdown formatting
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"^[#>\-\*\s]+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip("，。；,; ") + "……详细内容已显示在电脑控制台。"
    return cleaned


def resolve_project_dir(project_name: Optional[str] = None) -> Path:
    cfg = load_config()
    root = Path(cfg["workspace_root"]).expanduser().resolve()
    current = Path(cfg["workdir"]).expanduser().resolve()

    if not project_name:
        return current

    raw = project_name.strip()
    # Allow direct absolute path ONLY if inside workspace_root or equals workspace_root
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = (root / raw).resolve()
    else:
        candidate = candidate.resolve()

    if candidate.exists() and candidate.is_dir():
        try:
            candidate.relative_to(root)
            return candidate
        except ValueError:
            pass

    # Fuzzy case-insensitive substring match inside workspace_root
    lowered = raw.lower()
    for child in sorted(root.iterdir()):
        if child.is_dir() and not child.name.startswith("."):
            if child.name.lower() == lowered or lowered in child.name.lower():
                return child.resolve()

    raise ValueError(f"在工作空间 {root.name} 下找不到名为「{project_name}」的项目文件夹。")


def list_projects() -> Dict[str, Any]:
    cfg = load_config()
    root = Path(cfg["workspace_root"]).expanduser().resolve()
    projects: List[Dict[str, Any]] = []
    if root.exists():
        for child in sorted(root.iterdir()):
            if child.is_dir() and not child.name.startswith("."):
                projects.append({
                    "name": child.name,
                    "path": str(child),
                    "is_git": (child / ".git").exists(),
                    "is_current": str(child.resolve()) == str(Path(cfg["workdir"]).resolve()),
                })
    names = [p["name"] for p in projects[:12]]
    voice = (
        f"当前工作目录是 {Path(cfg['workdir']).name}。可选项目有：{'、'.join(names)}。"
        if names
        else f"当前目录是 {Path(cfg['workdir']).name}，里面还没有子项目文件夹。"
    )
    return {
        "workspace_root": str(root),
        "current_workdir": cfg["workdir"],
        "projects": projects,
        "voice_reply": voice,
    }


def switch_project(project_name: str) -> Dict[str, Any]:
    target = resolve_project_dir(project_name)
    save_config({"workdir": str(target)})
    return {
        "ok": True,
        "workdir": str(target),
        "project": target.name,
        "voice_reply": f"好的，已把 Codex 开发目录切换到「{target.name}」。",
    }


def get_workspace_summary(project_name: Optional[str] = None) -> Dict[str, Any]:
    target = resolve_project_dir(project_name)
    files = [p.name for p in sorted(target.iterdir()) if not p.name.startswith(".")][:15]
    is_git = (target / ".git").exists()
    git_summary = "当前目录不是 Git 仓库。"
    changed_files: List[str] = []

    if is_git:
        try:
            proc = subprocess.run(
                ["git", "status", "--short", "-b"],
                cwd=str(target),
                capture_output=True,
                text=True,
                timeout=5,
            )
            lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
            branch = lines[0].replace("## ", "") if lines else "unknown"
            changed_files = lines[1:12]
            if changed_files:
                git_summary = f"分支 {branch}，有 {len(changed_files)} 处未提交改动。"
            else:
                git_summary = f"分支 {branch}，工作区很干净，没有未提交改动。"
        except Exception as exc:
            git_summary = f"读取 Git 状态失败：{exc}"

    voice = f"当前在项目 {target.name}。{git_summary} 目录里有 {len(files)} 个主要文件或文件夹。"
    return {
        "workdir": str(target),
        "project": target.name,
        "is_git": is_git,
        "git_summary": git_summary,
        "changed_files": changed_files,
        "top_entries": files,
        "voice_reply": voice,
    }


def _parse_codex_json_line(task_id: str, raw_line: str, touched_files: List[str]) -> Optional[str]:
    """Extract thread_id and concise human-readable progress from codex exec --json events."""
    line = raw_line.strip()
    if not line or not line.startswith("{"):
        return None
    try:
        evt = json.loads(line)
    except json.JSONDecodeError:
        return None

    etype = evt.get("type", "")
    thread_id = evt.get("thread_id") or evt.get("session_id")
    if thread_id:
        _update_task(task_id, session_id=thread_id)

    if etype == "thread.started":
        _append_event(task_id, f"Codex 会话已启动 ({str(thread_id)[:8]})")
        return None

    if etype == "turn.started":
        _append_event(task_id, "Codex 开始分析需求...")
        return None

    if etype in ("item.started", "item.completed"):
        item = evt.get("item") or {}
        itype = item.get("type", "")
        if itype == "command_execution":
            cmd = str(item.get("command") or "")[:90]
            prefix = "正在执行命令" if etype == "item.started" else "命令完成"
            _append_event(task_id, f"{prefix}：{cmd}")
        elif itype == "file_change":
            changes = item.get("changes") or []
            for ch in changes:
                path = ch.get("path")
                if path and path not in touched_files:
                    touched_files.append(path)
            if changes:
                names = ", ".join(Path(c.get("path", "")).name for c in changes[:4])
                _append_event(task_id, f"更新了文件：{names}")
                _update_task(task_id, touched_files=list(touched_files))
        elif itype == "agent_message" and etype == "item.completed":
            text = item.get("text") or ""
            if text:
                _append_event(task_id, "Codex 生成了回复")
                return text
        elif itype == "reasoning" and etype == "item.completed":
            text = str(item.get("text") or "").strip().splitlines()[0][:80] if item.get("text") else ""
            if text:
                _append_event(task_id, f"思考：{text}")

    if etype == "error":
        msg = evt.get("message") or str(evt)
        _append_event(task_id, f"报错：{msg[:120]}")

    return None


def _run_codex_worker(
    task_id: str,
    cmd: List[str],
    workdir: str,
    last_msg_file: Path,
    log_file: Path,
) -> None:
    started = time.time()
    touched_files: List[str] = []
    fallback_agent_msg = ""

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=workdir,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=os.environ.copy(),
            start_new_session=True,
        )
        with _LOCK:
            _ACTIVE_PROCS[task_id] = proc
        _update_task(task_id, status="running", pid=proc.pid)
        _append_event(task_id, f"已启动 Codex（目录：{Path(workdir).name}）")

        stderr_lines: List[str] = []

        def _drain_stderr() -> None:
            assert proc.stderr is not None
            for ln in proc.stderr:
                stderr_lines.append(ln)
                if len(stderr_lines) > 80:
                    stderr_lines.pop(0)

        t_err = threading.Thread(target=_drain_stderr, daemon=True)
        t_err.start()

        with log_file.open("w", encoding="utf-8") as lf:
            assert proc.stdout is not None
            for raw in proc.stdout:
                lf.write(raw)
                lf.flush()
                maybe_msg = _parse_codex_json_line(task_id, raw, touched_files)
                if maybe_msg:
                    fallback_agent_msg = maybe_msg

        rc = proc.wait()
        t_err.join(timeout=2)
        elapsed = round(time.time() - started, 1)

        final_text = ""
        if last_msg_file.exists():
            final_text = last_msg_file.read_text(encoding="utf-8", errors="replace").strip()
        if not final_text:
            final_text = fallback_agent_msg.strip()

        with _LOCK:
            was_stopped = task_id not in _ACTIVE_PROCS
            _ACTIVE_PROCS.pop(task_id, None)

        if was_stopped:
            _update_task(
                task_id,
                status="stopped",
                elapsed_sec=elapsed,
                final_output=final_text,
                voice_summary="任务已按你的要求停止。",
            )
            return

        if rc == 0:
            summary = summarize_for_voice(final_text) or "Codex 已完成任务，可以在电脑控制台查看详情。"
            _append_event(task_id, f"任务完成（耗时 {elapsed} 秒）")
            updated = _update_task(
                task_id,
                status="completed",
                exit_code=rc,
                elapsed_sec=elapsed,
                touched_files=touched_files,
                final_output=final_text,
                voice_summary=summary,
            )
            # Automatically open the newly created/updated thread right inside Codex Desktop Client!
            sid = (updated or {}).get("session_id") or ""
            if sid:
                try:
                    subprocess.Popen(
                        ["open", f"codex://threads/{sid}"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                except Exception:
                    pass
        else:
            err_tail = "".join(stderr_lines[-8:]).strip()
            msg = final_text or err_tail or f"Codex 退出码 {rc}"
            _append_event(task_id, f"任务失败（退出码 {rc}）")
            _update_task(
                task_id,
                status="failed",
                exit_code=rc,
                elapsed_sec=elapsed,
                touched_files=touched_files,
                final_output=msg,
                voice_summary=f"Codex 执行出错了：{summarize_for_voice(msg, 150)}",
            )
    except Exception as exc:
        with _LOCK:
            _ACTIVE_PROCS.pop(task_id, None)
        _append_event(task_id, f"启动异常：{exc}")
        _update_task(
            task_id,
            status="failed",
            elapsed_sec=round(time.time() - started, 1),
            final_output=str(exc),
            voice_summary=f"启动 Codex 失败：{exc}",
        )


def start_codex_task(
    prompt: str,
    project_name: Optional[str] = None,
    sandbox_mode: Optional[str] = None,
    resume_session_id: Optional[str] = None,
    wait_seconds: Optional[int] = None,
    explicit_workdir: Optional[str] = None,
    fork_session_id: Optional[str] = None,
) -> Dict[str, Any]:
    codex_bin = find_codex_binary()
    if not codex_bin:
        return {
            "ok": False,
            "error": "codex_not_found",
            "voice_reply": "电脑上没有找到 codex 命令行工具，请先确认 Codex CLI 已安装。",
        }

    cfg = load_config()
    if explicit_workdir and Path(explicit_workdir).expanduser().is_dir():
        workdir = str(Path(explicit_workdir).expanduser().resolve())
    else:
        try:
            workdir = str(resolve_project_dir(project_name))
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "voice_reply": str(exc)}

    mode = sandbox_mode if sandbox_mode in VALID_SANDBOX_MODES else cfg["sandbox_mode"]
    wait_sec = cfg.get("wait_seconds", 6) if wait_seconds is None else max(0, min(20, int(wait_seconds)))

    with _LOCK:
        tasks = load_tasks()
        next_num = len(tasks) + 1
        task_id = f"T{next_num:03d}"
        last_msg_file = LOG_DIR / f"{task_id}_last.txt"
        log_file = LOG_DIR / f"{task_id}.jsonl"

        # Wrap prompt gently so Codex stays concise & practical for voice handoff
        enhanced_prompt = (
            f"{prompt.strip()}\n\n"
            "[补充要求：最后请用 2～3 句简洁中文总结你做了什么以及结果，方便语音播报给用户。]"
        )

        if fork_session_id:
            cmd = [
                codex_bin,
                "exec",
                "fork",
                fork_session_id,
                "--thread-source",
                "vscode",
                "--json",
                "--skip-git-repo-check",
                "-o",
                str(last_msg_file),
            ]
            if cfg.get("model"):
                cmd += ["-m", cfg["model"]]
            cmd.append(enhanced_prompt)
        elif resume_session_id:
            cmd = [
                codex_bin,
                "exec",
                "resume",
                resume_session_id,
                "--json",
                "--skip-git-repo-check",
                "-o",
                str(last_msg_file),
            ]
            if cfg.get("model"):
                cmd += ["-m", cfg["model"]]
            cmd.append(enhanced_prompt)
        else:
            cmd = [
                codex_bin,
                "exec",
                "--thread-source",
                "vscode",
                "--json",
                "-C",
                workdir,
                "-s",
                mode,
                "--skip-git-repo-check",
                "-o",
                str(last_msg_file),
            ]
            if cfg.get("model"):
                cmd += ["-m", cfg["model"]]
            cmd.append(enhanced_prompt)

        record: Dict[str, Any] = {
            "id": task_id,
            "prompt": prompt.strip(),
            "workdir": workdir,
            "project": Path(workdir).name,
            "sandbox_mode": mode,
            "resumed_from": resume_session_id or "",
            "session_id": resume_session_id or "",
            "status": "starting",
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
            "elapsed_sec": 0,
            "last_step": "正在拉起 Codex...",
            "events": [f"[{datetime.now().strftime('%H:%M:%S')}] 收到指令：{prompt.strip()[:80]}"],
            "touched_files": [],
            "final_output": "",
            "voice_summary": "",
        }
        tasks.append(record)
        _save_tasks(tasks)

    worker = threading.Thread(
        target=_run_codex_worker,
        args=(task_id, cmd, workdir, last_msg_file, log_file),
        daemon=True,
    )
    worker.start()

    # Smart hybrid wait: if fast task completes within wait_sec, return result directly!
    deadline = time.time() + wait_sec
    while time.time() < deadline:
        latest = get_task(task_id)
        if latest and latest["status"] in ("completed", "failed", "stopped"):
            return {
                "ok": latest["status"] == "completed",
                "task_id": task_id,
                "status": latest["status"],
                "project": latest["project"],
                "session_id": latest.get("session_id", ""),
                "touched_files": latest.get("touched_files", []),
                "summary": latest.get("voice_summary", ""),
                "voice_reply": latest.get("voice_summary", "任务已完成。"),
            }
        time.sleep(0.35)

    action_label = "继续之前的对话处理" if resume_session_id else "开始处理"
    return {
        "ok": True,
        "task_id": task_id,
        "status": "running",
        "project": Path(workdir).name,
        "voice_reply": (
            f"已交给 Codex 在项目 {Path(workdir).name} 里{action_label}，任务编号 {task_id}。"
            f"复杂开发需要一点时间，你可以过十几秒再问我「Codex 做到哪了」。"
        ),
    }


def continue_codex_task(prompt: str, task_id: Optional[str] = None) -> Dict[str, Any]:
    tasks = load_tasks()
    target: Optional[Dict[str, Any]] = None
    if task_id:
        for t in reversed(tasks):
            if t["id"].lower() == task_id.strip().lower():
                target = t
                break
    else:
        for t in reversed(tasks):
            if t.get("session_id"):
                target = t
                break

    if not target or not target.get("session_id"):
        # Fall back cleanly to starting a fresh task
        return start_codex_task(prompt=prompt)

    return start_codex_task(
        prompt=prompt,
        project_name=target.get("workdir"),
        sandbox_mode=target.get("sandbox_mode"),
        resume_session_id=target["session_id"],
    )


def get_task(task_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    tasks = load_tasks()
    if not tasks:
        return None
    if not task_id:
        return tasks[-1]
    for t in reversed(tasks):
        if t["id"].lower() == task_id.strip().lower():
            return t
    return None


def get_codex_status(task_id: Optional[str] = None) -> Dict[str, Any]:
    task = get_task(task_id)
    if not task:
        return {
            "ok": True,
            "has_task": False,
            "voice_reply": "目前还没有发给 Codex 的开发任务，你可以直接说出你想让它写什么代码。",
        }

    status = task["status"]
    tid = task["id"]
    proj = task.get("project", "")
    files = [Path(f).name for f in task.get("touched_files", [])[:5]]
    files_txt = f"已改动文件：{'、'.join(files)}。" if files else ""

    if status in ("starting", "running"):
        voice = (
            f"任务 {tid} 正在项目 {proj} 里运行，最新进度是：{task.get('last_step', '处理中')}。"
            f"{files_txt} 还需要稍等一会儿。"
        )
    elif status == "completed":
        voice = f"任务 {tid} 已经完成！{files_txt} {task.get('voice_summary', '')}"
    elif status == "stopped":
        voice = f"任务 {tid} 已经手动停止。"
    else:
        voice = f"任务 {tid} 执行失败：{task.get('voice_summary', '请在电脑控制台查看报错日志。')}"

    return {
        "ok": True,
        "has_task": True,
        "task": task,
        "voice_reply": voice.strip(),
    }


def stop_codex_task(task_id: Optional[str] = None) -> Dict[str, Any]:
    with _LOCK:
        target_id = task_id
        if not target_id:
            if _ACTIVE_PROCS:
                target_id = list(_ACTIVE_PROCS.keys())[-1]
            else:
                return {
                    "ok": True,
                    "stopped": False,
                    "voice_reply": "当前没有正在运行的 Codex 任务。",
                }

        proc = _ACTIVE_PROCS.pop(target_id, None)
        if not proc:
            return {
                "ok": False,
                "stopped": False,
                "voice_reply": f"任务 {target_id} 当前不在运行中。",
            }

        try:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        except Exception as exc:
            logger.warning("Failed terminating %s: %s", target_id, exc)

        _append_event(target_id, "用户手动停止了任务")
        _update_task(target_id, status="stopped", voice_summary="任务已停止。")
        return {
            "ok": True,
            "stopped": True,
            "task_id": target_id,
            "voice_reply": f"好的，已经帮你在电脑上停止了 Codex 任务 {target_id}。",
        }
