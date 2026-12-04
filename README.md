# miaoban-codex-voice

喵伴（ESP-VoCat / 赛博灵宠 / 小智固件）语音直连 macOS **Codex / ChatGPT 桌面客户端** 的完整 MCP 桥接工程与小白零门槛一键配置 Skill。

## 核心特性

- **真正小白零门槛一键配置（`SKILL.md`）**：把整个文件夹拖进 Cursor / Codex / Claude Code / Antigravity，说一句「按 `SKILL.md` 帮我连接喵伴」，AI 自动解除隔离、自动准备 Python 3.12（无 `uv` 自动安装）、启动本机监测台并全流程引导连通，不弹出 A/B/C 技术选择题。
- **零独占锁窗口直发（`window_sender.py`）**：直接把语音消息贴入 macOS `ChatGPT.app` / `Codex.app` 实时窗口并回车发送，彻底避免 `already has an active writer` 会话加锁冲突，发完自动还原原剪贴板。
- **长语音草稿箱 + 防误触双保险**：支持分段「记草稿」再统一发送、纯空白新建会话（`codex_desktop_new_empty`）以及本地闲聊误触拦截。
- **本机实时监测台（`http://127.0.0.1:8787/`）**：固定四区布局，实时查看绿灯状态、Codex 桌面会话进度、MCP 桥接设置与每次语音工具调用日志。

## 快速开始（macOS）

1. 下载本仓库（`git clone` 或直接下载 ZIP 解压）。
2. 用 **Cursor / Codex / Antigravity** 打开解压后的 `miaoban-codex-voice` 文件夹。
3. 直接对 AI 说：**「按 SKILL.md 帮我连接喵伴」**。
4. 以后如果关机或重启过电脑，双击根目录的 **`start.command`** 即可重新启动并自动打开本机监测台（配置过程无需重启电脑）。

## 常用语音口令

- 查所有任务：`「帮我看看 Codex 现在有哪些会话」`
- 开空白新窗口：`「帮我新建一个 Codex 空会话」`
- 直接派活：`「告诉 Codex，帮我写一个……」`
- 口述长需求：`「记草稿：……」` → `「把草稿发给 Codex」`
- 查进度 / 听回复：`「帮我看看 Codex 跑完了没」` / `「读一下最新回复」`

## 安全声明

本仓库不含任何个人 `wss://` Token 或本地 `data/` 配置；运行时的个人配置保存在本地 `.gitignore` 忽略的 `data/` 目录中。
