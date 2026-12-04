#!/usr/bin/env python3
"""
Direct integration with the local Codex Desktop Client (ChatGPT / Codex Aperitif app).
- Strictly READ-ONLY access to ~/.codex/state_5.sqlite and rollout JSONL files (never mutates DB).
- Uses official `codex queue --thread <UUID> --message <TEXT>` to send messages into live desktop sessions.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import codex_engine
import window_sender

logger = logging.getLogger("codex_desktop")

CODEX_HOME = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()
STATE_DB = CODEX_HOME / "state_5.sqlite"
DEFAULT_THREAD_FILE = codex_engine.DATA_DIR / "desktop_default_thread.json"
DRAFT_FILE = codex_engine.DATA_DIR / "voice_draft.json"

# Phrases that are almost always accidental chitchat or LLM-fabricated placeholders
# when the user never asked to send a real prompt to Codex.
_MISFIRE_EXACT = {
    "睡觉", "晚安", "再见", "拜拜", "退下", "闭嘴", "停", "停止", "等一下", "等等", "先别发",
    "新建会话", "新建一个会话", "新建一个绘画", "开一个新会话", "开新对话",
}
_MISFIRE_SUBSTRINGS = (
    "新会话已开",
    "新会话已经开好",
    "新会话已创建",
    "已开好，我们开始吧",
)


def _is_misfire_message(text: str) -> Optional[str]:
    clean = text.strip().strip("。！？!?.，, ")
    if not clean:
        return "消息为空"
    if clean in _MISFIRE_EXACT:
        return f"「{clean}」看起来是闲聊或口令而不是要发给 Codex 的任务"
    for bad in _MISFIRE_SUBSTRINGS:
        if bad in clean:
            return "检测到云端自动编造的占位问候语，已拦截以免污染 Codex 对话"
    return None


def _load_draft_chunks() -> List[str]:
    if DRAFT_FILE.exists():
        try:
            data = json.loads(DRAFT_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [str(x) for x in data if str(x).strip()]
        except Exception:
            pass
    return []


def _save_draft_chunks(chunks: List[str]) -> None:
    codex_engine._ensure_dirs()
    DRAFT_FILE.write_text(json.dumps(chunks, ensure_ascii=False, indent=2), encoding="utf-8")


def draft_add(text: str) -> Dict[str, Any]:
    clean = (text or "").strip()
    if not clean:
        return {"ok": False, "voice_reply": "请说出你想记进草稿箱的内容。"}
    chunks = _load_draft_chunks()
    chunks.append(clean)
    _save_draft_chunks(chunks)
    total_chars = sum(len(c) for c in chunks)
    return {
        "ok": True,
        "count": len(chunks),
        "total_chars": total_chars,
        "draft": "\n".join(chunks),
        "voice_reply": f"已记下第 {len(chunks)} 段草稿（共 {total_chars} 字），不会提前发送。你可以继续补充，说完喊「把草稿发给 Codex」。",
    }


def draft_get_or_clear(clear: bool = False) -> Dict[str, Any]:
    chunks = _load_draft_chunks()
    if clear:
        _save_draft_chunks([])
        return {"ok": True, "count": 0, "voice_reply": "草稿箱已清空。"}
    if not chunks:
        return {"ok": True, "count": 0, "draft": "", "voice_reply": "草稿箱目前是空的。"}
    full = "\n".join(chunks)
    return {
        "ok": True,
        "count": len(chunks),
        "draft": full,
        "voice_reply": f"草稿箱里有 {len(chunks)} 段内容：{codex_engine.summarize_for_voice(full, 160)}",
    }


def draft_send(new_thread: bool = False, thread_query: Optional[str] = None) -> Dict[str, Any]:
    chunks = _load_draft_chunks()
    if not chunks:
        return {"ok": False, "voice_reply": "草稿箱里还没有内容，请先说「记草稿：……」再发送。"}
    full_message = "\n".join(chunks)
    res = send_to_desktop_session(
        message=full_message,
        thread_query=thread_query,
        new_thread=new_thread,
        bypass_misfire_check=True,
    )
    if res.get("ok"):
        _save_draft_chunks([])
        res["sent_chunks"] = len(chunks)
        res["voice_reply"] = (
            f"已把草稿箱里的 {len(chunks)} 段内容拼成一整条发进 Codex 窗口并清空草稿！"
            "你现在可以在窗口实时看着它回复。"
        )
    return res


def _fmt_ts(ts: Any) -> str:
    try:
        v = float(ts)
        if v > 1e12:
            v /= 1000.0
        return datetime.fromtimestamp(v).strftime("%m-%d %H:%M:%S")
    except Exception:
        return ""


def _read_tail_lines(path: Path, max_bytes: int = 262_144) -> List[str]:
    """Read the last ~256KB of a rollout JSONL file quickly without loading multi-MB history."""
    if not path or not path.exists():
        return []
    try:
        size = path.stat().st_size
        with path.open("rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
                f.readline()  # discard partial first line
            raw = f.read()
        return raw.decode("utf-8", errors="replace").splitlines()
    except Exception as exc:
        logger.warning("Failed reading rollout tail %s: %s", path, exc)
        return []


def _extract_content_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, dict):
                txt = item.get("text") or item.get("output_text") or ""
                if isinstance(txt, str) and txt.strip():
                    parts.append(txt.strip())
            elif isinstance(item, str) and item.strip():
                parts.append(item.strip())
        return "\n".join(parts).strip()
    return ""


def _inspect_rollout(rollout_path: str) -> Dict[str, Any]:
    """Determine live running/idle state, latest activity, and latest assistant reply from rollout JSONL."""
    p = Path(rollout_path) if rollout_path else None
    if not p or not p.exists():
        return {
            "status": "unknown",
            "last_activity": "未找到会话日志文件",
            "last_reply": "",
            "last_user_msg": "",
            "duration_sec": None,
        }

    lines = _read_tail_lines(p)
    last_started_turn: Optional[str] = None
    last_completed_turn: Optional[str] = None
    last_reply = ""
    last_activity = ""
    last_user_msg = ""
    duration_sec: Optional[float] = None

    for ln in lines:
        ln = ln.strip()
        if not ln or not ln.startswith("{"):
            continue
        try:
            evt = json.loads(ln)
        except json.JSONDecodeError:
            continue

        etype = evt.get("type", "")
        payload = evt.get("payload") if isinstance(evt.get("payload"), dict) else {}
        ptype = payload.get("type", "")

        if etype == "event_msg":
            if ptype == "task_started":
                last_started_turn = payload.get("turn_id") or "active"
                last_activity = "正在处理你的请求..."
            elif ptype == "task_complete":
                last_completed_turn = payload.get("turn_id") or last_started_turn or "done"
                msg = str(payload.get("last_agent_message") or "").strip()
                if msg:
                    last_reply = msg
                dur_ms = payload.get("duration_ms")
                if isinstance(dur_ms, (int, float)):
                    duration_sec = round(dur_ms / 1000.0, 1)
                last_activity = "本轮任务已完成"
        elif etype == "response_item":
            role = payload.get("role")
            if ptype == "message" and role == "assistant":
                txt = _extract_content_text(payload.get("content"))
                if txt:
                    last_reply = txt
                    last_activity = f"回复：{txt.splitlines()[0][:60]}"
            elif ptype == "message" and role == "user":
                txt = _extract_content_text(payload.get("content"))
                if txt:
                    last_user_msg = txt[:140]
            elif ptype in ("function_call", "custom_tool_call"):
                tname = payload.get("name") or "tool"
                last_activity = f"正在调用工具：{tname}"
            elif ptype == "reasoning":
                summary = payload.get("summary")
                if isinstance(summary, list) and summary:
                    first = summary[0]
                    stxt = first.get("text", "") if isinstance(first, dict) else str(first)
                    if stxt:
                        last_activity = f"思考：{stxt.strip().splitlines()[0][:60]}"

    # Determine whether the thread is actively running right now
    mtime_age = time.time() - p.stat().st_mtime
    if last_started_turn and last_started_turn != last_completed_turn:
        status = "running" if mtime_age < 600 else "idle"
    elif last_completed_turn:
        status = "idle"
    else:
        status = "running" if mtime_age < 45 else "idle"

    return {
        "status": status,
        "last_activity": last_activity or ("运行中" if status == "running" else "等待新指令"),
        "last_reply": last_reply,
        "last_user_msg": last_user_msg,
        "duration_sec": duration_sec,
        "mtime_age_sec": round(mtime_age, 1),
    }


def get_default_desktop_thread_id() -> str:
    if DEFAULT_THREAD_FILE.exists():
        try:
            data = json.loads(DEFAULT_THREAD_FILE.read_text(encoding="utf-8"))
            return str(data.get("thread_id") or "")
        except Exception:
            pass
    return ""


def set_default_desktop_thread_id(thread_id: str) -> None:
    codex_engine._ensure_dirs()
    DEFAULT_THREAD_FILE.write_text(
        json.dumps({"thread_id": thread_id}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def list_desktop_sessions(limit: int = 12) -> Dict[str, Any]:
    if not STATE_DB.exists():
        return {
            "ok": False,
            "available": False,
            "sessions": [],
            "voice_reply": "电脑上没有找到 Codex 客户端的本地会话数据库。",
        }

    default_id = get_default_desktop_thread_id()
    sessions: List[Dict[str, Any]] = []

    try:
        con = sqlite3.connect(f"file:{STATE_DB}?mode=ro", uri=True, timeout=3)
        cur = con.cursor()
        rows = cur.execute(
            """
            SELECT id, name, title, first_user_message, cwd, updated_at, rollout_path, source, model
            FROM threads
            WHERE archived = 0
              AND attached_thread_parent_id IS NULL
              AND (source IS NULL OR source NOT LIKE '{"subagent"%')
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
        con.close()
    except Exception as exc:
        return {
            "ok": False,
            "available": False,
            "error": str(exc),
            "sessions": [],
            "voice_reply": f"读取 Codex 客户端会话失败：{exc}",
        }

    for r in rows:
        tid, name, title, first_msg, cwd, updated_at, rollout_path, source, model = r
        display_title = (name or title or first_msg or "(未命名会话)").replace("\n", " ").strip()[:60]
        inspected = _inspect_rollout(rollout_path or "")
        sessions.append({
            "id": tid,
            "short_id": tid[:8],
            "title": display_title,
            "project": Path(cwd).name if cwd else "",
            "cwd": cwd or "",
            "updated_at": _fmt_ts(updated_at),
            "source": source or "",
            "model": model or "",
            "status": inspected["status"],
            "last_activity": inspected["last_activity"],
            "last_reply": inspected["last_reply"],
            "voice_reply_preview": codex_engine.summarize_for_voice(inspected["last_reply"], 180),
            "duration_sec": inspected["duration_sec"],
            "is_default": tid == default_id,
        })

    # If no explicit default selected, treat most recent session as active default
    if sessions and not any(s["is_default"] for s in sessions):
        sessions[0]["is_default"] = True

    running = [s for s in sessions if s["status"] == "running"]
    top_names = [f"「{s['title'][:18]}」（{'运行中' if s['status'] == 'running' else '空闲'}）" for s in sessions[:4]]
    if running:
        voice = f"Codex 客户端目前有 {len(running)} 个会话正在运行，最近会话有：{'、'.join(top_names)}。"
    elif sessions:
        voice = f"Codex 客户端当前没有正在跑的任务，最近的会话有：{'、'.join(top_names)}。"
    else:
        voice = "Codex 客户端里目前没有活跃的会话。"

    return {
        "ok": True,
        "available": True,
        "sessions": sessions,
        "running_count": len(running),
        "voice_reply": voice,
    }


def _resolve_session(thread_query: Optional[str] = None) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    data = list_desktop_sessions(limit=20)
    sessions = data.get("sessions", [])
    if not sessions:
        return None, []

    if not thread_query or not thread_query.strip():
        for s in sessions:
            if s.get("is_default"):
                return s, sessions
        return sessions[0], sessions

    q = thread_query.strip().lower()
    # Exact / prefix ID match first
    for s in sessions:
        if s["id"].lower() == q or s["id"].lower().startswith(q):
            return s, sessions
    # Fuzzy title or project match
    for s in sessions:
        if q in s["title"].lower() or q in s["project"].lower():
            return s, sessions

    return None, sessions


def get_desktop_session_status(thread_query: Optional[str] = None) -> Dict[str, Any]:
    session, sessions = _resolve_session(thread_query)
    if not session:
        if not sessions:
            return {"ok": False, "voice_reply": "Codex 客户端里暂时没有找到会话。"}
        names = "、".join(s["title"][:16] for s in sessions[:3])
        return {
            "ok": False,
            "voice_reply": f"没找到叫「{thread_query}」的客户端会话，最近的会话有：{names}。",
        }

    title = session["title"][:24]
    if session["status"] == "running":
        voice = (
            f"Codex 客户端会话「{title}」正在运行中，最新动态是：{session['last_activity']}。"
            + (f"上一条回复提到：{session['voice_reply_preview']}" if session["voice_reply_preview"] else "")
        )
    else:
        dur = f"（上次耗时 {session['duration_sec']} 秒）" if session.get("duration_sec") else ""
        if session["voice_reply_preview"]:
            voice = f"Codex 客户端会话「{title}」目前已完成{dur}。它最新回复说：{session['voice_reply_preview']}"
        else:
            voice = f"Codex 客户端会话「{title}」目前处于空闲状态，随时可以接收新指令。"

    return {
        "ok": True,
        "session": session,
        "voice_reply": voice.strip(),
    }


def read_desktop_reply(thread_query: Optional[str] = None) -> Dict[str, Any]:
    session, _ = _resolve_session(thread_query)
    if not session:
        return {"ok": False, "voice_reply": "没有找到对应的 Codex 客户端会话。"}

    raw_reply = session.get("last_reply", "").strip()
    if not raw_reply:
        return {
            "ok": True,
            "session": session,
            "voice_reply": f"会话「{session['title'][:22]}」还没有生成新的文字回复，当前状态：{session['last_activity']}。",
        }

    spoken = codex_engine.summarize_for_voice(raw_reply, max_chars=260)
    prefix = "还在运行中，上一条进展说：" if session["status"] == "running" else "Codex 最新回复说："
    return {
        "ok": True,
        "session_id": session["id"],
        "title": session["title"],
        "status": session["status"],
        "raw_reply": raw_reply,
        "voice_reply": f"{prefix}{spoken}",
    }


def send_to_desktop_session(
    message: str,
    thread_query: Optional[str] = None,
    fallback_resume: bool = True,
    new_thread: bool = False,
    bypass_misfire_check: bool = False,
) -> Dict[str, Any]:
    text = (message or "").strip()
    if not text:
        if new_thread:
            return window_sender.open_new_codex_thread_empty()
        return {"ok": False, "voice_reply": "请告诉我你想发给 Codex 客户端什么内容。"}

    if not bypass_misfire_check:
        reason = _is_misfire_message(text)
        if reason:
            if new_thread and any(k in text for k in ("新建", "新会话", "开新")):
                # User just wanted an empty new thread without bogus text
                return window_sender.open_new_codex_thread_empty()
            return {
                "ok": False,
                "blocked": True,
                "reason": reason,
                "voice_reply": f"已防误触拦截：{reason}。如果真的要发，请先说「记草稿」或明确说具体需求。",
            }

    # Primary mode: macOS native Codex Desktop window paste + Return (ZERO lock, live streaming!)
    target_tid: Optional[str] = None
    target_title = ""
    if not new_thread and thread_query and thread_query.strip():
        session, _ = _resolve_session(thread_query)
        if session:
            target_tid = session["id"]
            target_title = session["title"][:24]
            set_default_desktop_thread_id(target_tid)

    win_res = window_sender.send_via_codex_window(
        message=text,
        thread_id=target_tid,
        new_thread=new_thread,
    )
    if win_res.get("ok"):
        if target_title:
            win_res["title"] = target_title
            win_res["voice_reply"] = (
                f"已经切到「{target_title}」并通过 Codex 窗口直接发出去了！你现在可以实时看着它回复，不会锁会话。"
            )
        return win_res

    # If Accessibility permission is missing, return the clear permission prompt (do NOT silently lock!)
    if win_res.get("permission_denied"):
        return win_res

    return win_res
