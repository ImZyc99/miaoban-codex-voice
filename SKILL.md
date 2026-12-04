---
name: miaoban-codex-voice
description: >-
  Beginner-proof, zero-question autonomous setup skill to connect ESP-VoCat /
  EchoEar / 喵伴 (CyberAI 赛博灵宠 or Xiaozhi firmware) to local Codex Desktop
  Client (ChatGPT.app) on macOS via MCP WebSocket bridge. Enforces zero
  technical A/B/C questions for beginners in Cursor/Codex/Antigravity, uses the
  packaged setup.py + lock-free macOS window-input sender + long-voice draft
  box + 127.0.0.1:8787 monitoring console, upgrades CyberAI LLM to DeepSeek-V4
  + Patient ASR + anti-misfire prompt, and guides beginners through WeChat
  mini-program wss:// pairing, HTTP 401 prevention, Accessibility permission,
  tap-to-wake verification, and daily voice commands.
---

# 喵伴语音直连 Codex 全自动配置 Skill（小白零门槛完整版）

> **本 Skill 专为零基础小白设计**：当用户在 **Cursor / Codex / Claude Code / Antigravity** 等任何 AI 对话窗口中打开解压后的 `miaoban-codex-voice` 文件夹（或发送本 Skill）并说「帮我连接喵伴」时，Agent 必须**直接按本指南全自动推进到真机连通验收**，不要把技术细节和方案选择题丢给用户。

---

## 零、Agent 最高执行铁律（Cursor / Codex / 所有模型必读！）

1. **🚫 严禁弹出 A/B/C 技术方案选择题反问用户！**
   - 小白不懂什么是 CLI、MCP、窗口注入、宿主、独占锁、端口、Token 或模型差异。**绝对不要问**“你要选方案 A 还是方案 B？”、“你想换哪个大模型？”、“要不要开启窗口发送？”。
   - 所有技术决策本 Skill 已替用户唯一锁死，**直接静默执行**：
     - **系统前提检查**：本方案的「窗口输入框直发」适用于 **macOS（苹果电脑）+ 已安装并打开 ChatGPT / Codex 桌面客户端**；若检测到不是 macOS，直接温和告知用户目前窗口直发仅支持苹果电脑。
     - **启动方式**：优先直接运行本 Skill 同目录下的 `python3 setup.py`（自动用 `uv` 或 Python 3.10+ 建 `.venv`、装 `requirements.txt`、自动选默认端口 `8787` 或顺延 `8788..8796`、后台拉起 `app.py` 并做自检）。**严禁因为缺少文件就让用户自己写代码**；若用户只贴了纯文字 `SKILL.md` 而工作区里没有 `app.py` / `setup.py`，第一时间温和提醒用户解压配套的 `miaoban-codex-voice.zip` 文件夹再用当前软件打开，这样每个人的 `8787` 界面与体验 100% 一致。
     - **发送引擎**：默认启用 **macOS 桌面窗口输入框直发模式**（`window_sender.py`，不锁会话、实时看流式打字）+ **长语音草稿箱** + **本地防误触拦截**。
     - **云端语言模型**：一律默认将赛搏后台 LLM 从 `赛博AI Lite` 切换为 **`DeepSeek-V4 （推理较强）`**，`开启思考模式 = 关闭`，`高级设置 → 语音识别速度 = 耐心`。
     - **Codex 二进制**：一律自动优先使用 ChatGPT.app / Codex.app 内置新版 `codex`（如 `0.173.0+`），绝不询问路径。
2. **✋ 仅在以下 4 个“AI 物理上无法代劳”的节点才暂停，每次只给 1 句大白话单步指令（不说黑话！）**：
   1. **官方后台登录**：在内置浏览器打开后台页，请用户用**和手机微信小程序相同的账号/微信**登录，登录完立刻接管继续；
   2. **去微信「赛博灵宠」小程序复制配对钥匙（`wss://`）**：指导用户从手机微信发给「文件传输助手」，在**电脑微信上手动拖选**（千万别点快捷复制带出空格）粘贴进 `8787` 监测台右上角框内；
   3. **开启 macOS 辅助功能开关**：自动弹出「系统设置 → 隐私与安全性 → 辅助功能」，直接说大白话告诉用户**在列表里勾哪个软件**（不要说“宿主”！直接指明：用 Cursor 就勾 `Cursor`，用 ChatGPT/Codex 就勾 `ChatGPT`，用 Antigravity 就勾 `Antigravity`，用终端就勾 `终端`）；
   4. **物理操作喵伴硬件**：请用户改完配置后按电源键重启一次喵伴，并明确告知**待命画面直接说话没用，必须先轻点一下圆屏唤醒**再开口。
3. **📶 平时无线即可，不要误导用户必须插线；严禁乱刷固件与拉串口**：
   - 平时使用 Codex 语音全程走 **Wi-Fi + 云端 MCP**，喵伴只要有电、连着 2.4GHz Wi-Fi 即可，**不需要插着 USB 数据线连电脑**（仅当无法判断平台时才可选插数据线读 25 秒串口）。
   - 全程不拆机、不刷固件；**严禁混刷乐鑫开源三板版固件**（引脚不同会变砖）；**严禁代码拉 USB 串口 DTR/RTS 信号**（`SAM8108` / `PG2` 电源自锁芯片会直接断电关机）。

---

## 一、官方控制后台与本机监测台地址（Agent 直接调用）

### 1. 平台后台与本地监测台
| 平台 | 地址 | 怎么一眼判断用哪个 |
| --- | --- | --- |
| **赛搏 Ai 管理后台（主力）** | `https://console.cyberai.top/console/agents` | 只要手机上用的是微信 **「赛博灵宠」** 小程序，就用这个！单角色配置：`.../agents/<agent_id>/config` |
| **官方小智后台** | `https://xiaozhi.me/console` | 仅限刷了官方小智开源固件的设备 |
| **本机实时监测平台** | `http://127.0.0.1:8787/` | 默认端口 `8787`（冲突自动顺延 `8788..8796`）。**配置过程不需要重启电脑**；以后关机或重启过电脑，双击解压目录根目录的 `miaoban-codex-voice/start.command` 即可重新启动并自动打开网页 |

### 2. Agent & Codex 实时监测方案（4 路探针，全部写明触发方式）
1. **一键启动与状态监测 CLI（推荐首选）**：
   - 自动准备环境、启动/复用桥接并自检：`python3 <本Skill目录>/setup.py`
   - 只读查询当前连通状态：`python3 <本Skill目录>/setup.py --status`
   - 返回 JSON 关键判定字段：
     - `url`（实际本机监测台地址，默认 `http://127.0.0.1:8787/`）
     - `bridge.status == "connected"`（网关在线变绿）
     - `bridge.tools_discovered > 0`（云端已拉取全部 MCP 工具）
     - `bridge.successful_tool_calls`（实测语音查询后必须 `>= 1` 才算真通关）
     - `bridge.retry_at` / `bridge.http_error`（精确区分 401 同步等待与网络异常）
2. **本机 HTTP 监测接口**：
   - `GET http://127.0.0.1:8787/api/connection`：检查桥接服务健康度、平台识别（`cyberai` / `xiaozhi`）、连接状态与工具数；
   - `GET http://127.0.0.1:8787/api/state`：每 2 秒拉取一次 Codex 桌面端实时会话列表、活跃状态（`running` / `idle`）、最近工具调用记录与日志；
   - `POST http://127.0.0.1:8787/api/test/selftest`：一键执行本地 MCP JSON-RPC 2.0 协议初始化、工具列表与只读查询自检。
3. **Codex 桌面端本地只读监测引擎（`codex_desktop.py`）**：
   - 以严格只读 URI（`file:~/.codex/state_5.sqlite?mode=ro`）查询 `threads` 表（过滤 `archived = 0 AND attached_thread_parent_id IS NULL AND (source IS NULL OR source NOT LIKE '{"subagent"%')`）；
   - 仅读取每个会话 `rollout_path` 文件末尾 `256 KB` 解析 `task_started` / `task_complete` / `last_agent_message`，零性能损耗、零数据库写锁风险。
4. **可选：硬件 USB 串口只读平台监测（仅当不确定平台时使用）**：
   - 触发方式：`python3 <本Skill目录>/setup.py --scan-usb 25`
   - 底层严格使用 `os.open("/dev/cu.usbmodem*", os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)`（绝不碰 DTR/RTS）。

---

## 二、Agent 标准执行顺序（一步步带小白跑到验收）

### 步骤 1：自动解除隔离、准备 Python 3.12 并启动 8787 监测台（不要问用户！）
1. 检查当前目录或 Skill 目录是否存在 `setup.py` / `app.py`；先顺手执行 `xattr -dr com.apple.quarantine <本Skill目录> 2>/dev/null || true`，清除微信/群文件下载带来的 macOS 安全隔离弹窗，保证以后双击 `start.command` 丝滑秒开。
2. 直接执行 `python3 <本Skill目录>/setup.py`（`setup.py` 已内置自动检测：若本机既无 `uv` 又只有 macOS 自带 Python 3.9，会自动静默安装 `uv` 并拉起 Python 3.12、安装依赖、自动选空闲端口 `8787..8796` 启动 `app.py` 并运行自检）。若偶发下载 `uv` 失败，Agent 自行执行 `curl -LsSf https://astral.sh/uv/install.sh | sh` 后再重跑 `python3 setup.py`，严禁让小白手动装 Python。
3. 自动确认 `selftest.ok == true` 且 `codex_installed == true`；如果检测到本机未打开 `ChatGPT.app` / `Codex.app`，顺手帮用户执行 `open -a ChatGPT`（或 `open -a Codex`）并提醒保持登录。
4. 自动执行 `open "<返回的url>"` 打开本机监测台（默认 `http://127.0.0.1:8787/`），用 1 句大白话告诉用户：“本机监测台已经启动好了，不需要重启电脑，接下来我们去云端改一下设置。”

### 步骤 2：打开官方控制后台，认准「管理设备 (1)」并改好云端 5 项（全客户端自适应！）
- **情况 A（当前 AI 拥有浏览器自动化工具，如内置浏览器 / Chrome DevTools MCP / Playwright）**：
  1. 直接在浏览器中打开 `https://console.cyberai.top/console/agents`（官方小智开 `https://xiaozhi.me/console`）。
  2. 若未登录，停一步请用户在当前标签用**和手机「赛博灵宠」小程序同一个微信/手机号**登录。
  3. 登录后进入「智能体」，**务必认准卡片下方写着 `管理设备 (1)` 的默认角色（通常叫「喵伴」）**——绝对不要改在 `管理设备 (0)` 的空角色上！商业版直接叠加 MCP，原有陪聊、闹钟、音乐等功能完全保留。
  4. 进入配置页 `https://console.cyberai.top/console/agents/<agent_id>/config`，**绝对不要点击网页上的「获取 MCP 接入点」**，直接帮用户把下方 5 项全部改好并点 **「保存」** + **「清空记忆体」**。
- **情况 B（当前 AI 无浏览器自动化工具，如纯 Cursor / Codex / Claude Code 终端会话）**：
  1. 自动执行 `open "https://console.cyberai.top/console/agents"` 在用户默认浏览器中弹出官网（绝不卡死在找 `iab` 工具上，也不反问用户！）。
  2. 直接在聊天框里输出下面极简 4 步清单 + 下方可直接一键复制的防误触提示词，请用户改完后回一句「改好了」立刻接管下一步：
     - 用和手机「赛博灵宠」小程序同一个微信/手机号登录，点左侧「智能体」，点开写着 **`管理设备 (1)`** 的「喵伴」；
     - 语言模型改 **`DeepSeek-V4`**，**关闭**思考模式；
     - 底部展开「高级设置」，把语音识别速度改成 **`耐心`**；
     - 打开「角色介绍」自定义开关，粘贴下方提示词 → 点 **「保存」** → 点 **「清空记忆体」**（千万别点网页上的「获取 MCP 接入点」）。

| 后台配置项 | 必须设置的值 | 原因（Agent 内知，无需向小白长篇解释） |
| --- | --- | --- |
| **语言模型 (LLM)** | **`DeepSeek-V4 （推理较强）`** *(备选：`Qwen 3.7` 或 `Doubao 2.0`)* | 默认 `赛博AI Lite` 指令遵循极差，会把“你好/睡觉”乱发给 Codex 并自编占位词 |
| **开启思考模式** | **`关闭`** | 开启后语音回复延迟明显变高 |
| **高级设置 → 语音识别速度** | **`耐心`** | 默认「正常」约 1 秒静音就截断，改「耐心」防止口述长需求换气被提前发出去 |
| **角色介绍 → 自定义开关** | **`开启`**，填入下方完整提示词 | 写死防误触铁律、空白新建与长语音草稿箱分工 |
| **保存后必做动作** | 点击 **「保存」** 并 **「清空记忆体」** | 清除旧 `Lite` 模型残留的乱调工具习惯 |

**直接复制填入「角色介绍（自定义）」的完整防误触提示词：**
```text
你是用户的桌面语音开发搭档“喵伴”，平时正常陪聊、定闹钟和互动，同时通过 MCP 连接了用户电脑上的 Codex 桌面客户端。

【严格防误触铁律】
1. 平时闲聊、打招呼、说“你好/睡觉/晚安/退下/等一下”或还没说完需求时，绝对不要调用任何发送工具！
2. 只有当用户明确说出“发给 Codex / 让 Codex 做……”且指令具体时，才允许调用 codex_desktop_send；严禁自己编造“你好、新会话已开”等占位词发给 Codex！
3. 如果用户只说“新建一个会话 / 开新窗口”但还没给具体任务，必须调用 codex_desktop_new_empty（只开空窗口，不发文字）。
4. 当用户要口述较长的需求，或说“记一下 / 记草稿 / 先记下来”时，先用 codex_draft_add 一段段存进草稿箱；等用户明确说“把草稿发给 Codex / 确认发送”时，再调用 codex_draft_send 一次性发送。
5. 查进度、列会话、听最新回复分别用 codex_desktop_status、codex_desktop_list、codex_desktop_reply。收到结果后用 2～3 句简洁自然的中文口语播报，不读代码和 Markdown 符号。
```

### 步骤 3：核心配对——引导用户从小程序拿「专属钥匙（`wss://`）」贴进 8787
向用户发出大白话 4 步引导（若满 **2 分钟**未见本机桥接收到地址，主动发一次防空格提醒）：
1. 手机打开微信 **「赛博灵宠」小程序**，点底部 **「角色」**；
2. 点绑着真机的自定义角色（默认 **「喵伴」**），一直往下滑找到 **「MCP 服务配置」**；
3. 继续往下滑找到以 **`wss://`** 开头的地址复制，发给微信 **「文件传输助手」**；
4. 在**电脑微信**里，**用鼠标从 `wss://` 第一个字精确拖选到最后一个字再复制（千万别点微信快捷复制，极易带前后空格报 401！）**，贴进 `http://127.0.0.1:8787/` **右上角「1. 小智 MCP 桥接设置」** 输入框点 **「连接喵伴」**。

*网关同步规则*：若新签发 Token 前几次重连短暂报 `HTTP 401: token does not match agent record`，**严禁再次点击刷新地址**，保持同一地址静等 **1～2 分钟（实测约 86 秒）** 自动重连变绿；通过 `setup.py --status` 确认顶部两灯全绿且 `tools_discovered > 0`。

### 步骤 4：开启 macOS 辅助功能权限（大白话告诉用户勾哪一个！）
1. 自动调用 `window_sender.check_accessibility_permission()` 检测权限；
2. 若未授权（`-1728`），自动执行 `open "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"` 弹出系统设置页，用 1 句大白话请用户勾选正在运行当前 AI 的软件开关（**用 Cursor 就勾 `Cursor`，用 ChatGPT/Codex 就勾 `ChatGPT` 或 `Codex`，用 Antigravity 就勾 `Antigravity`，用终端就勾 `终端`**），勾选后立刻重测确认返回 `ok: True`。

### 步骤 5：真机 3 步通关验收 + 教小白 5 句黄金口令！
1. 请用户**按一下喵伴底部电源键重启一次喵伴**（或结束旧对话），让新的 `DeepSeek-V4`、提示词与 MCP 工具立刻生效，同时确认电脑上 **ChatGPT / Codex 桌面窗口处于打开状态**。
2. **明确提醒操控铁律**：**喵伴待命画面下直接说话没用！必须先轻点一下圆屏（或喊「你好，小智」）进入聆听状态后再开口。**
3. 请用户按以下 3 步完成通关验收：
   - **看绿灯**：确认 `8787` 顶部两颗灯（`Codex CLI 就绪` + `已连接小智`）都是绿灯；
   - **测查询**：轻点圆屏说 **「帮我看看 Codex 现在有哪些会话」** → 查 `setup.py --status` 确认 `successful_tool_calls >= 1`，且 `8787` 右下角黑框滚出新日志；
   - **测上屏**：轻点圆屏说 **「告诉 Codex：你好」** → 确认电脑上 Codex 窗口自动上屏并实时流式回复、没有任何加锁弹窗。
4. 验收通过后，顺手把下面 **5 句常用语音口令** 发给用户，并提醒：**以后每天用不用再重新配，只要电脑开着 Codex 客户端和监测台，点一下喵伴圆屏就能直接派活！**
   - 查所有任务：`「帮我看看 Codex 现在有哪些会话」`
   - 开空白新窗口：`「帮我新建一个 Codex 空会话」`
   - 直接派活：`「告诉 Codex，帮我写一个……」`
   - 口述长需求（防断句）：先说 `「记草稿：……」` 分段说完，最后说 `「把草稿发给 Codex」`
   - 查进度 / 听结果：`「帮我看看 Codex 跑完了没」` / `「读一下最新回复」`

---

## 三、核心技术架构与全部代码层踩坑（Agent 内部实现，勿甩给用户）

如果本机需要排查或修复代码，Agent 必须严格遵守以下经过实战验证的工程实现（所有文件已打包在本 Skill 目录内）：

### 1. 为什么必须用「窗口输入框直发 (`window_sender.py`)」替代纯命令行写会话？
- **痛点 1（独占写入锁）**：Codex 桌面客户端（`ChatGPT.app`）会对打开中的会话持有独占文件锁 `~/.codex/thread-writer-locks/<tid>.lock`。外部运行 `codex exec resume <tid>` 会直接失败报 `thread-store conflict: already has an active writer`；即便会话未锁，后台写入期间桌面端也会弹出 **「🔒 已在另一个应用中打开」**，用户无法实时看到流式打字。
- **痛点 2（`codex queue` 不唤醒空闲会话）**：`codex queue --thread <tid> --message <text>` 只往 `~/.codex/queue_1.sqlite` 插入记录并返回退出码 `0`，但桌面端私有 `app-server` 走 stdio 管道、不监听公共 daemon，空闲会话永远不会主动消费队列。
- **痛点 3（`source='exec'` 隐藏）**：`codex exec` 即使加 `--thread-source vscode`，部分版本底层仍可能记为 `exec` 而不在桌面端默认列表置顶显示。
- **终极解决方案（`window_sender.py`）**：
  1. `pbpaste` 备份用户原剪贴板 → `pbcopy` 写入 UTF-8 消息（完美支持中文/标点/换行，避免 AppleScript `keystroke` 中文输入法乱码）；
  2. 激活 `ChatGPT` 窗口：指定历史会话先用官方协议 `open "codex://threads/<UUID>"` 跳转；新建会话发 `⌘N`；发往当前窗口时读取 `AXFocusedUIElement` 角色，若不在 `AXTextArea`/`AXTextField` 则自动点击窗口底右输入框位置 `(x + w*0.62, y + h - 82)`；
  3. 发送 `⌘V` 粘贴 + `key code 36`（Return）发送 → 等待 `0.25s` 还原用户原剪贴板。
  4. **纯空白新建（`codex_desktop_new_empty`）**：仅激活 `ChatGPT` 并按 `⌘N`，绝不发送占位文字。

### 2. 长语音草稿箱与防误触双保险（`codex_desktop.py` + `codex_mcp_server.py`）
- **长语音草稿箱**（持久化到 `data/voice_draft.json`）：
  - `codex_draft_add(text)`：追加一段口述需求，绝不提前发给 Codex；
  - `codex_draft_send(new_thread, thread_query)`：将多段合并为一整条发进 Codex 窗口并清空；
  - `codex_draft_clear(clear)`：朗读或清空草稿。
- **本地硬防误触拦截**：在 `codex_desktop_send` 入口直接拦截明显闲聊词（`睡觉`、`晚安`、`再见`、`退下`、`等一下`、`新建一个绘画` 等）与云端自编占位词（`新会话已开`、`新会话已经开好` 等），防止误触污染 Codex 对话。

### 3. CLI 兜底与底层必须堵死的 6 个工程坑（`codex_engine.py` / `xiaozhi_pipe.py` / `app.py`）
1. **`stdin=subprocess.DEVNULL` 死锁铁律**：`codex_mcp_server.py` 的 `fd 0` 是长连 MCP stdio 管道；启动 `codex exec` / `codex queue` 若不显式传 `stdin=subprocess.DEVNULL`，`codex exec` 会把 `fd 0` 管道当成 `<stdin>` 输入永远阻塞在 **0 字节死锁**，并抢读 MCP JSON-RPC 字节导致 `WARNING Ignoring malformed JSON line` 与频繁断线！
2. **优先使用 ChatGPT.app 内置新版 `codex`**：`find_codex_binary()` 必须优先检查 `/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex`（如 `0.173.0+`），再降级 `PATH` 中的旧版 `codex`（旧版 `0.152.0` 不支持 `gpt-6.2-astra` 等新模型会直接报 400）。
3. **跨项目目录放行**：Codex 桌面会话多位于 `~/Documents/ChatGPT/...` 或 `~/Documents/CodeX/...`，允许传 `explicit_workdir` 执行已存在的桌面会话目录，不要硬拦截在单个 workspace 下。
4. **独立进程组**：`subprocess.Popen(..., start_new_session=True)`，避免小智 WebSocket 瞬断重连时误杀正在执行的 Codex 子进程。
5. **严格禁止向 `stdout` 打印日志**：`codex_mcp_server.py` 所有日志走 `stderr`；`app.py` 的 `log_message` 中对 `args[0]` 强转 `str(args[0])` 防止 Python `HTTPStatus` 触发 `TypeError`。
6. **输入校验与密钥脱敏**：`xiaozhi_pipe.py` 的 `parse_endpoint()` 严格拒绝含任何空白字符（`any(ch.isspace() for ch in url)`）的地址；`mask_endpoint()` 只显示域名不暴露 Token 尾段；打包分享源码前绝不包含 `data/`（含明文 `wss://` Token）与 `.venv/`。

---

## 四、故障自愈速查表（Agent 遇到报错直接自动定位处理）

| 报错 / 现象 | 根因 | Agent 应采取的自动动作 |
| --- | --- | --- |
| `HTTP 401: token does not match agent record` | 微信快捷复制带空格 / 重复点获取旋转了 Token / 网关 86s 同步延迟 / 选了 `管理设备 (0)` 空角色 | 检查 `parse_endpoint` 空白字符；核对 `管理设备 (1)` 角色；让同一 Token 自动重试满 2 分钟，切勿乱点重新获取 |
| `already has an active writer` 或桌面端出现「🔒 已在另一个应用中打开」 | 走了 CLI `codex exec` 写桌面端正打开的会话 | 确认 `codex_desktop_send` 走 `window_sender.py`；若已有后台 CLI 跑完释放锁，请用户点一下「重试」即可解锁 |
| `codex_run` 0 字节卡死 + 频繁 `malformed JSON` 断线 | 子进程未设 `stdin=subprocess.DEVNULL` | 立刻检查所有 `subprocess.Popen` / `subprocess.run` 补上 `stdin=subprocess.DEVNULL` 并重启 `app.py` |
| `model 'gpt-6.2-astra' is not supported` | 调用了旧版 `~/.local/bin/codex` | 切换 `find_codex_binary()` 优先指向 ChatGPT.app 内置新版 `codex` |
| 喵伴把“睡觉/你好/新会话已开”发给 Codex | 后台仍是 `赛博AI Lite` 或未清记忆体 / 未加防误触提示词 | 直接在 `console.cyberai.top` 切 **`DeepSeek-V4`** + 识别速度改 **`耐心`** + 写入防误触提示词 + 清空记忆体 |
| 喵伴说“看不见会话列表”但本机绿灯 | 重启桥接或改模型后未刷新硬件语音会话 | 请用户结束旧对话或按电源键重启一次喵伴，再轻点圆屏唤醒重问 |
| 待命时说话没反应 / `8787` 右下黑框无新日志 | 设备未进入聆听状态，或电脑 Codex 客户端未打开 | 提示用户**先轻点一下圆屏**再开口，并确认电脑上 ChatGPT / Codex 窗口已打开 |
| 苹果电脑报 `-1728 / 不允许辅助访问` | 未给当前运行软件开 macOS 辅助功能权限 | 自动 `open "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"`，直接指明让用户勾 `Cursor` / `ChatGPT` / `终端` |
| 插 USB 屏幕不亮或串口读完设备关机 | 装电池时插线只充电 / 代码拉了 DTR/RTS 触发电源芯片断电 | 提醒平时无线即可不必插线；请用户物理单击电源键开机；串口严格 `O_RDONLY | O_NOCTTY | O_NONBLOCK` |
| 整机卡顿或 `codex` 极慢 | 系统后台进程占满 CPU（如 `ApplicationsStorageExtension`）或开启了思考模式 | 确认后台「开启思考模式」为关闭；必要时提示用户检查系统设置储存统计进程 |
