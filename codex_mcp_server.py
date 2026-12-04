#!/usr/bin/env python3
"""
Standard MCP (Model Context Protocol) JSON-RPC 2.0 stdio server for 喵伴 -> Codex voice development.
- Zero third-party dependencies (100% Python stdlib)
- Strictly reserves stdout for MCP JSON-RPC frames; all logs go to stderr
- Compatible with Xiaozhi official `mcp_pipe.py` and `xiaozhi_pipe.py`
"""

from __future__ import annotations

import json
import logging
import sys
from typing import Any, Callable, Dict, List

import codex_desktop
import codex_engine

logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s [CODEX-MCP] %(levelname)s %(message)s",
)
logger = logging.getLogger("codex_mcp_server")

SERVER_INFO = {
    "name": "miaoban-codex-voice",
    "version": "1.0.0",
}

TOOLS_SCHEMA: List[Dict[str, Any]] = [
    {
        "name": "codex_desktop_list",
        "description": (
            "列出用户电脑上 Codex 桌面客户端最近打开的对话会话列表，以及每个会话当前是「运行中」还是「空闲/已完成」。"
            "当用户问“我电脑上 Codex 客户端有哪些任务/会话”“哪些在跑”时优先调用。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "可选：返回最近多少条会话，默认 8。",
                },
            },
        },
    },
    {
        "name": "codex_desktop_status",
        "description": (
            "查看用户 Codex 桌面客户端当前默认（或指定标题/ID）会话的实时状态：是否正在运行、当前执行到哪一步、以及最新回复摘要。"
            "当用户问“Codex 客户端做到哪了”“跑完了吗”“现在什么状态”时优先调用。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "thread_query": {
                    "type": "string",
                    "description": "可选：会话标题关键词或会话 ID 前缀；不填则查当前默认/最近活跃会话。",
                },
            },
        },
    },
    {
        "name": "codex_desktop_send",
        "description": (
            "直接通过电脑上的 Codex 桌面客户端窗口发送消息并自动回车。"
            "【严格限制】只有当用户**明确说出“发给 Codex”“让 Codex 做/写/查……”**且需求内容明确时才允许调用！"
            "严禁在用户闲聊（如“你好”“睡觉”“晚安”“等一下”）、还没说完长需求时调用；"
            "如果用户只说“新建一个会话”但还没说具体需求，严禁自己编造“你好、新会话已开”之类的话发出去，请改用 codex_desktop_new_empty。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "message": {
                    "type": "string",
                    "description": "要发送给 Codex 客户端窗口的具体需求或消息内容（必须来自用户原意，严禁编造占位问候语）。",
                },
                "thread_query": {
                    "type": "string",
                    "description": "可选：如果要切换到指定旧会话再发，填标题关键词或 ID；不填则直接发到当前正打开的窗口里。",
                },
                "new_thread": {
                    "type": "boolean",
                    "description": "可选：如果用户要求“新建会话并发送某需求”，设为 true。",
                },
            },
            "required": ["message"],
        },
    },
    {
        "name": "codex_desktop_new_empty",
        "description": (
            "仅在 Codex 桌面客户端里按 Cmd+N 打开一个全新的空白会话，**不发送任何文字**。"
            "当用户只说“帮我新建一个会话 / 开个新窗口”但还没说出具体任务时，必须调用此工具，严禁往新会话里乱发“你好”。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "codex_draft_add",
        "description": (
            "【长语音草稿箱-追加】把用户说的一段长需求先暂存到草稿箱，**绝对不会发给 Codex**。"
            "当用户说“记一下”“写进草稿”“先记下来”“第一点…第二点…”或需求很长还没说完时，调用此工具一段段攒起来，避免说话停顿被提前发出去。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "要追加进草稿箱的一段需求内容。",
                },
            },
            "required": ["text"],
        },
    },
    {
        "name": "codex_draft_send",
        "description": (
            "【长语音草稿箱-确认发送】把草稿箱里攒好的多段内容合并成一整条完整消息，一次性发进 Codex 桌面窗口并清空草稿箱。"
            "只有当用户明确说“把草稿发给 Codex”“确认发送草稿”“可以发了”时才调用。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "new_thread": {
                    "type": "boolean",
                    "description": "可选：是否先新建一个会话再发，默认 false（发进当前窗口）。",
                },
                "thread_query": {
                    "type": "string",
                    "description": "可选：指定旧会话关键词。",
                },
            },
        },
    },
    {
        "name": "codex_draft_clear",
        "description": "查看或清空语音草稿箱。当用户说“看看草稿里记了什么”传 clear=false；说“清空草稿/作废”传 clear=true。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "clear": {
                    "type": "boolean",
                    "description": "true 为清空草稿，false 为只朗读草稿内容。",
                },
            },
        },
    },
    {
        "name": "codex_desktop_reply",
        "description": (
            "读取用户 Codex 桌面客户端最新一条完整回复，并精简成适合语音朗读的中文口语。"
            "当用户说“念一下 Codex 回复了什么”“刚才客户端怎么说”时调用。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "thread_query": {
                    "type": "string",
                    "description": "可选：会话标题关键词或 ID；不填则读当前默认/最近会话。",
                },
            },
        },
    },
    {
        "name": "codex_desktop_select",
        "description": "切换语音默认绑定的 Codex 桌面客户端会话（之后查状态、发消息、听回复都会默认针对这个会话）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "thread_query": {
                    "type": "string",
                    "description": "目标会话的标题关键词或 ID 前缀。",
                },
            },
            "required": ["thread_query"],
        },
    },
    {
        "name": "codex_run",
        "description": (
            "在电脑上的 Codex 桌面客户端中**创建一个全新的独立会话**并立即执行编程、修改代码、排查 Bug、运行测试或代码问答任务"
            "（新会话会直接同步显示在 Codex 客户端当前项目左侧列表里）。"
            "当用户说“新建一个会话”“开一个新对话”“让 Codex 写/改/做/查某个功能”时调用。"
            "若任务耗时超过几秒会自动转入后台，避免语音等待超时，随后可用 codex_status 查询结果。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "给 Codex 的具体开发或代码分析指令（中文或英文）。",
                },
                "project_name": {
                    "type": "string",
                    "description": "可选：指定工作空间下的项目文件夹名；不填则使用当前默认项目。",
                },
                "sandbox_mode": {
                    "type": "string",
                    "enum": ["read-only", "workspace-write"],
                    "description": "可选：只读问答用 read-only，写代码改文件用 workspace-write；不填走默认设置。",
                },
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "codex_continue",
        "description": (
            "在最近一次（或指定编号的）Codex 对话会话里继续追问、补充需求或修改刚才生成的代码。"
            "当用户说“接着刚才的改一下”“继续让 Codex 加上……”时优先调用。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "继续发送给同一个 Codex 会话的追加指令。",
                },
                "task_id": {
                    "type": "string",
                    "description": "可选：要续聊的任务编号（如 T001）；不填则自动续聊最近一个会话。",
                },
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "codex_status",
        "description": (
            "查询 Codex 任务的最新进度、改动文件列表和最终结果摘要。"
            "当用户问“Codex 做完了吗”“进度怎么样”“刚才结果是什么”时调用。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {
                    "type": "string",
                    "description": "可选：任务编号（如 T001）；不填则查最近一个任务。",
                },
            },
        },
    },
    {
        "name": "codex_stop",
        "description": "立即停止当前正在电脑后台运行的 Codex 任务。当用户说“停掉 Codex”“取消刚才的任务”时调用。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {
                    "type": "string",
                    "description": "可选：要停止的任务编号；不填则停止最近一个运行中的任务。",
                },
            },
        },
    },
    {
        "name": "codex_list_projects",
        "description": "列出当前工作空间目录下有哪些可供 Codex 开发的项目文件夹，以及目前选中的默认项目。",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "codex_switch_project",
        "description": "把 Codex 的默认开发目录切换到指定项目文件夹。当用户说“切到 XX 项目”时调用。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_name": {
                    "type": "string",
                    "description": "目标项目文件夹名称（支持简称模糊匹配）。",
                },
            },
            "required": ["project_name"],
        },
    },
    {
        "name": "codex_git_summary",
        "description": "快速查看当前项目的目录文件与 Git 修改状态（秒回，不消耗 Codex 模型额度）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_name": {
                    "type": "string",
                    "description": "可选：项目名称；不填查看当前默认项目。",
                },
            },
        },
    },
]


def _dispatch_tool(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    if name == "codex_desktop_list":
        limit = int(args.get("limit") or 8)
        return codex_desktop.list_desktop_sessions(limit=max(1, min(20, limit)))

    if name == "codex_desktop_status":
        if args.get("task_id"):
            return codex_engine.get_codex_status(task_id=str(args.get("task_id")))
        return codex_desktop.get_desktop_session_status(thread_query=args.get("thread_query"))

    if name == "codex_desktop_send":
        return codex_desktop.send_to_desktop_session(
            message=str(args.get("message") or ""),
            thread_query=args.get("thread_query"),
            new_thread=bool(args.get("new_thread", False)),
        )

    if name == "codex_desktop_new_empty":
        return codex_desktop.window_sender.open_new_codex_thread_empty()

    if name == "codex_draft_add":
        return codex_desktop.draft_add(str(args.get("text") or ""))

    if name == "codex_draft_send":
        return codex_desktop.draft_send(
            new_thread=bool(args.get("new_thread", False)),
            thread_query=args.get("thread_query"),
        )

    if name == "codex_draft_clear":
        return codex_desktop.draft_get_or_clear(clear=bool(args.get("clear", False)))

    if name == "codex_desktop_reply":
        return codex_desktop.read_desktop_reply(thread_query=args.get("thread_query"))

    if name == "codex_desktop_select":
        q = str(args.get("thread_query") or "").strip()
        session, _ = codex_desktop._resolve_session(q)
        if not session:
            return {"ok": False, "voice_reply": f"没找到包含「{q}」的 Codex 客户端会话。"}
        codex_desktop.set_default_desktop_thread_id(session["id"])
        return {
            "ok": True,
            "session_id": session["id"],
            "title": session["title"],
            "voice_reply": f"好的，之后语音沟通都会默认连到客户端会话「{session['title'][:22]}」。",
        }

    if name == "codex_run":
        prompt = str(args.get("prompt") or "").strip()
        if not prompt:
            return {"ok": False, "voice_reply": "请告诉我你想让 Codex 做什么。"}
        # Route new-session requests directly into the live Codex Desktop window (Cmd+N + paste + Return)
        # so there is ZERO writer-lock and the user can watch live streaming right inside Codex Desktop!
        if not args.get("project_name"):
            return codex_desktop.send_to_desktop_session(
                message=prompt,
                new_thread=True,
            )
        res = codex_engine.start_codex_task(
            prompt=prompt,
            project_name=args.get("project_name"),
            sandbox_mode=args.get("sandbox_mode"),
        )
        if res.get("session_id"):
            codex_desktop.set_default_desktop_thread_id(res["session_id"])
        return res

    if name == "codex_continue":
        prompt = str(args.get("prompt") or "").strip()
        if not prompt:
            return {"ok": False, "voice_reply": "请说出你想继续补充的要求。"}
        return codex_engine.continue_codex_task(
            prompt=prompt,
            task_id=args.get("task_id"),
        )

    if name == "codex_status":
        return codex_engine.get_codex_status(task_id=args.get("task_id"))

    if name == "codex_stop":
        return codex_engine.stop_codex_task(task_id=args.get("task_id"))

    if name == "codex_list_projects":
        return codex_engine.list_projects()

    if name == "codex_switch_project":
        proj = str(args.get("project_name") or "").strip()
        if not proj:
            return {"ok": False, "voice_reply": "请告诉我你想切换到哪个项目名。"}
        try:
            return codex_engine.switch_project(proj)
        except ValueError as exc:
            return {"ok": False, "voice_reply": str(exc)}

    if name == "codex_git_summary":
        try:
            return codex_engine.get_workspace_summary(project_name=args.get("project_name"))
        except ValueError as exc:
            return {"ok": False, "voice_reply": str(exc)}

    raise KeyError(f"Unknown tool: {name}")


def _write_json(payload: Dict[str, Any]) -> None:
    line = json.dumps(payload, ensure_ascii=False)
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def handle_message(msg: Dict[str, Any]) -> None:
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    # Notifications have no id and expect no response
    if req_id is None:
        logger.debug("Received notification: %s", method)
        return

    try:
        if method == "initialize":
            client_ver = params.get("protocolVersion") or "2024-11-05"
            _write_json({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": client_ver,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": SERVER_INFO,
                },
            })
            return

        if method == "ping":
            _write_json({"jsonrpc": "2.0", "id": req_id, "result": {}})
            return

        if method == "tools/list":
            _write_json({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"tools": TOOLS_SCHEMA},
            })
            return

        if method == "tools/call":
            tool_name = params.get("name", "")
            tool_args = params.get("arguments") or {}
            logger.info("Tool call: %s(%s)", tool_name, json.dumps(tool_args, ensure_ascii=False)[:140])
            result = _dispatch_tool(tool_name, tool_args)
            is_err = result.get("ok") is False
            _write_json({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(result, ensure_ascii=False),
                        }
                    ],
                    "isError": is_err,
                },
            })
            return

        _write_json({
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        })
    except Exception as exc:
        logger.exception("Error handling %s", method)
        _write_json({
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32603, "message": str(exc)},
        })


def main() -> None:
    logger.info("Starting miaoban-codex-voice MCP stdio server...")
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            logger.warning("Ignoring malformed JSON line: %s", exc)
            continue
        handle_message(msg)


if __name__ == "__main__":
    main()
