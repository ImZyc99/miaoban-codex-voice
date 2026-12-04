#!/usr/bin/env python3
"""
macOS Native Window Sender for Codex Desktop Client (ChatGPT.app).

Sends voice-transcribed messages DIRECTLY into the live Codex Desktop window
by focusing the app (optionally jumping to a specific thread via `codex://threads/<id>`
or opening a new thread via Cmd+N), pasting via clipboard (UTF-8 safe for Chinese),
pressing Return, and restoring the user's previous clipboard contents.

Benefits:
  - 100% sent by Codex Desktop itself -> ZERO writer-lock conflicts!
  - Live token-by-token streaming right in the user's open Desktop window!
  - Zero ugly CLI prompt wrappers injected into the conversation!
"""

from __future__ import annotations

import logging
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger("window_sender")

ACCESSIBILITY_SETTINGS_URL = (
    "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"
)


def detect_codex_app_name() -> str:
    """Detect whether the user is running standalone Codex.app or ChatGPT.app."""
    try:
        proc = subprocess.run(
            [
                "osascript",
                "-e",
                'tell application "System Events" to get name of every application process',
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=3,
        )
        if proc.returncode == 0:
            names = [n.strip() for n in proc.stdout.split(",")]
            if "Codex" in names:
                return "Codex"
            if "ChatGPT" in names:
                return "ChatGPT"
    except Exception:
        pass
    if Path("/Applications/Codex.app").exists() and not Path("/Applications/ChatGPT.app").exists():
        return "Codex"
    return "ChatGPT"


def open_accessibility_settings() -> None:
    try:
        subprocess.Popen(
            ["open", ACCESSIBILITY_SETTINGS_URL],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def check_accessibility_permission(app_name: Optional[str] = None) -> Dict[str, Any]:
    """Read-only probe to verify macOS Accessibility permission for System Events."""
    target = app_name or detect_codex_app_name()
    script = f'tell application "System Events" to tell process "{target}" to get count of windows'
    try:
        proc = subprocess.run(
            ["osascript", "-e", script],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            return {"ok": True, "windows": proc.stdout.strip()}
        err = (proc.stderr or proc.stdout).strip()
        is_perm = ("-1728" in err) or ("1002" in err) or ("辅助访问" in err) or ("assistive" in err.lower())
        return {"ok": False, "permission_denied": is_perm, "error": err}
    except Exception as exc:
        return {"ok": False, "permission_denied": False, "error": str(exc)}


def _read_clipboard() -> Optional[bytes]:
    try:
        proc = subprocess.run(
            ["pbpaste"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=2,
        )
        return proc.stdout if proc.returncode == 0 else None
    except Exception:
        return None


def _write_clipboard(data: bytes) -> bool:
    try:
        proc = subprocess.run(
            ["pbcopy"],
            input=data,
            capture_output=True,
            timeout=2,
        )
        return proc.returncode == 0
    except Exception:
        return False


def open_new_codex_thread_empty() -> Dict[str, Any]:
    """Open a brand-new empty thread in Codex Desktop via Cmd+N without pasting fake text."""
    app_name = detect_codex_app_name()
    perm = check_accessibility_permission(app_name)
    if not perm.get("ok"):
        if perm.get("permission_denied"):
            open_accessibility_settings()
            return {
                "ok": False,
                "permission_denied": True,
                "voice_reply": "电脑还没给辅助功能授权，请在系统设置里打开权限开关。",
            }
        return {"ok": False, "voice_reply": f"无法控制 Codex 窗口：{perm.get('error', '')}"}

    applescript = f'''
tell application "{app_name}" to activate
delay 0.35
tell application "System Events"
    tell process "{app_name}"
        set frontmost to true
        delay 0.15
        keystroke "n" using command down
    end tell
end tell
'''
    proc = subprocess.run(
        ["osascript", "-e", applescript],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if proc.returncode != 0:
        return {"ok": False, "error": (proc.stderr or proc.stdout).strip(), "voice_reply": "在 Codex 窗口新建空白会话失败。"}
    return {
        "ok": True,
        "method": "macos_window_new_empty",
        "voice_reply": "已在 Codex 桌面窗口帮你打开了一个全新的空白会话，可以直接说你的需求了。",
    }


def send_via_codex_window(
    message: str,
    thread_id: Optional[str] = None,
    new_thread: bool = False,
) -> Dict[str, Any]:
    """
    Paste `message` into the live Codex Desktop (ChatGPT.app) window and press Return.
    """
    text = (message or "").strip()
    if not text:
        return {"ok": False, "voice_reply": "请告诉我你想发给 Codex 窗口什么内容。"}

    app_name = detect_codex_app_name()
    # Check Accessibility permission first (read-only, fast)
    perm = check_accessibility_permission(app_name)
    if not perm.get("ok"):
        if perm.get("permission_denied"):
            open_accessibility_settings()
            return {
                "ok": False,
                "permission_denied": True,
                "error": perm.get("error", ""),
                "voice_reply": (
                    "电脑还没给辅助功能授权，我已经在 Mac 上帮你打开了「辅助功能」设置页，"
                    "勾选开启后就能直接往 Codex 窗口发消息了。"
                ),
            }
        # App might not be running yet; try launching it
        subprocess.run(["open", "-a", app_name], stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
        time.sleep(1.0)
        perm2 = check_accessibility_permission(app_name)
        if not perm2.get("ok"):
            if perm2.get("permission_denied"):
                open_accessibility_settings()
            return {
                "ok": False,
                "permission_denied": bool(perm2.get("permission_denied")),
                "error": perm2.get("error", ""),
                "voice_reply": f"无法控制 Codex 桌面窗口：{perm2.get('error', '请检查辅助功能权限')}",
            }

    # Optional: jump to a specific thread first via official codex://threads/<id> deep link
    if thread_id and not new_thread:
        subprocess.run(
            ["open", f"codex://threads/{thread_id}"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
        )
        time.sleep(0.65)

    prev_clip = _read_clipboard()
    if not _write_clipboard(text.encode("utf-8")):
        return {"ok": False, "voice_reply": "写入剪贴板失败，没能发到 Codex 窗口。"}

    try:
        if new_thread:
            applescript = f'''
tell application "{app_name}" to activate
delay 0.35
tell application "System Events"
    tell process "{app_name}"
        set frontmost to true
        delay 0.15
        keystroke "n" using command down
        delay 0.55
        keystroke "v" using command down
        delay 0.22
        key code 36
    end tell
end tell
'''
        else:
            # Activate window; if focus is not already on a text input, click the bottom-right composer area
            applescript = f'''
tell application "{app_name}" to activate
delay 0.35
tell application "System Events"
    tell process "{app_name}"
        set frontmost to true
        delay 0.15
        set needClick to true
        try
            set focusedElem to value of attribute "AXFocusedUIElement"
            set elemRole to value of attribute "AXRole" of focusedElem
            if elemRole is "AXTextArea" or elemRole is "AXTextField" then
                set needClick to false
            end if
        end try
        if needClick then
            try
                set wPos to position of front window
                set wSize to size of front window
                set cx to (item 1 of wPos) + ((item 1 of wSize) * 0.62)
                set cy to (item 2 of wPos) + (item 2 of wSize) - 82
                click at {{cx as integer, cy as integer}}
                delay 0.18
            end try
        end if
        keystroke "v" using command down
        delay 0.22
        key code 36
    end tell
end tell
'''

        proc = subprocess.run(
            ["osascript", "-e", applescript],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=12,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip()
            logger.warning("AppleScript window send failed: %s", err)
            if ("-1728" in err) or ("1002" in err) or ("辅助访问" in err):
                open_accessibility_settings()
                return {
                    "ok": False,
                    "permission_denied": True,
                    "error": err,
                    "voice_reply": "电脑还没给辅助功能授权，请在刚打开的系统设置里勾一下权限开关。",
                }
            return {
                "ok": False,
                "error": err,
                "voice_reply": f"往 Codex 窗口发送消息失败：{err[:100]}",
            }
    finally:
        # Restore the user's previous clipboard contents cleanly
        if prev_clip is not None:
            time.sleep(0.25)
            _write_clipboard(prev_clip)

    action = "在 Codex 窗口新建会话并发送" if new_thread else "直接发进你正在看的 Codex 窗口"
    return {
        "ok": True,
        "method": "macos_window_paste",
        "new_thread": new_thread,
        "thread_id": thread_id or "",
        "voice_reply": f"已经{action}了！你现在就能在 Codex 桌面窗口实时看着它回复，不会锁会话。",
    }
