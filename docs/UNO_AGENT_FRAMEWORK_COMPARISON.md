# UNO Agent 开源实时视觉 Agent / 桌面框架对比（2026-12-18）

> 任务边界：本文件仅做公开源码/文档阅读与本机只读环境检查，不修改任何现有代码、协议 v1.50、人工标注或历史实验；不下载模型、不启动游戏、不调用付费 API、不向第三方发送截图。  
> 证据标签：**[源码]** 已直接阅读仓库源码或配置；**[官方]** 官方项目页/文档/帮助中心；**[公开数据]** 项目方或第三方公开测试；**[推断]** 基于代码/架构的合理推论；**[待实测]** 必须在本机验证。

## 0. 结论摘要

1. **OpenAI Skydive（官方拼写为 Skydive，不是 SkyDrive）** 是 ChatGPT macOS 桌面端的闭源实时功能：连续上传整屏视频与音频 token、边听边执行，模型属于 GPT-6 系列；没有公开的第三方模型接入、开发者 API 或细粒度延迟/FPS 指标。它对 UNO 项目**不可直接接入、不可离线测试**，只能作为架构参照。
2. **Freefall** 与 **DeskDive** 都不是“SkyDive 同款持续视频-动作模型”，而是**“屏幕截取/变化门控 + 多轮截图请求 + 流式命令/工具调用 + 本地执行器 + 安全门”**的桌面 Agent 框架。两者都可以把 DeepSeek 作为 Planner 接入，但 DeepSeek 收到的是**普通 Chat Completions 的多模态请求（一张最新截图 + 文本历史/上下文）**，不是音视频实时流。
3. **Freefall 更适合作为 UNO 的“参考/候选集成框架”**：Linux 客户端源码明确有 X11 与 Wayland（ScreenCast portal + PipeWire）采集、XTest/RemoteDesktop portal 驱动输入；DeepSeek planner 实际走流式 Chat Completions、图片以 data URL 发送、默认不使用 thinking，并支持逐行流式输出和独立 Decision Model。**但 Freefall 的 Planner 默认每轮只送最新 1 帧**，历史截图不会持续回放，真正连续输入只存在于其 Gemini Live/OpenAI Realtime 的 preview Live 模式。
4. **DeskDive 更偏“低延迟 Rust 桌面控制运行时/MCP 执行器”**：X11 MIT-SHM 1080p 捕获公开数据为 p50 5.74 ms / p95 8.71 ms，X11 XTest 输入、原生 Wayland 仅 feature-gated 且只支持 wlroots(`grim`) / KDE Plasma，**没有 GNOME Wayland 采集实现，也没有 Wayland 原生输入注入**。本机是 GNOME Wayland + XWayland，DeskDive 的原生捕获风险高。其 DeepSeek 适配路径固定 `512px + detail: low + JPEG q85`，并在每次新图到达时裁掉历史截图（只保留最新一张），对 1706×960 UNO 截图的小牌面文字很可能过于激进。
5. **两者都不能直接“开箱玩 UNO”**：它们不理解 UNO 的顶牌/有效颜色/手牌/回合归属，也不输出冻结协议 v1.50 的 `P/UP/PC/UPC/C/D/N`；需要额外的协议提示、解析器/适配器和本地合法性校验。当前最值得先验证的不是完整接入这两个框架，而是用它们验证过的**“流式请求 + 单帧视觉 + 逐行动作”链路**测试 DeepSeek Flash 的 UNO 视觉/决策能力，再决定是否引入 Freefall/DeskDive 的采集与执行层。

## 1. 对比总表

| 维度 | OpenAI Skydive（官方） | Freefall v0.3.0 | DeskDive v0.3.0 | OpenSkydive（社区替代） |
| :--- | :--- | :--- | :--- | :--- |
| 性质/开源 | 闭源 ChatGPT macOS 功能 [官方] | MIT，Python brain + Rust 本机客户端 [源码] | Rust 单二进制，MIT OR Apache-2.0 [源码] | MIT，Python brain + Swift/Rust 客户端 [源码] |
| 平台 | macOS 26+，ChatGPT 桌面端 [官方] | macOS 14+ ARM 正式；Windows/Linux x86_64 AppImage 为 preview [源码/官方] | Linux x86_64(主测 X11)、macOS 14+、Windows x64 [源码/官方] | macOS/Windows/Linux，macOS 未公证 [源码] |
| 屏幕采集 | 连续 live video feed，动作执行期间仍持续 [官方] | 连续后台轮询 4 FPS，变化门控、JPEG q70、长边≤1280、ring 8；Linux 客户端支持 X11 与 Wayland portal/PipeWire [源码/官方] | 按需截图；X11 MIT-SHM/XGetImage，任意 Rect；Wayland 仅 wlroots(`grim`)/KDE(`ScreenShot2`/Spectacle)，无 GNOME 实现 [源码] | change-gated 截图流，downscale；Rust Linux 客户端 [源码] |
| 模型看到的视频/帧 | 单次持续视频+音频流（具体协议未公开） [官方] | Planner 每轮默认**最新 1 帧**（`frames_per_turn=1`）+ 文本上下文；ring 保留 8 帧但不回放给普通 planner [源码] | 云端 turn-based 每轮当前截图；Gemini Live WebSocket 周期性音频+截图；其余为按需 [源码] | 每轮 change-gated 当前截图；Gemini Live 预览 [源码] |
| 请求模式 | 持续会话、流式多模态 [官方] | 每规划轮一次流式 Chat/Responses 请求；输出命令逐行流式执行 [源码] | 每用户 turn 一次请求；工具调用流式返回但每个 Update 串行执行；Gemini Live 为持续 WebSocket [源码] | 每轮一次流式请求，命令逐行执行 [源码] |
| Planner 模型 | GPT-6 家族（官方页面提及 GPT-6.1 Terra 对比） [官方] | OpenAI Responses、Anthropic、Gemini、OpenRouter、DeepSeek、Ollama/vLLM/OpenAI-compatible 等 [源码/官方] | deepseek-chat 配置示例、Gemini Live、Ollama/OpenAI-compatible/OpenAI Responses 等 [源码] | OpenAI/Anthropic/Gemini/OpenRouter/DeepSeek/Ollama/vLLM/OpenAI-compatible [源码] |
| DeepSeek 是否可接入 | 否（无第三方 model/API 接入文档） [官方] | 是：`deepseek:<model>`，README 明确示例 `deepseek:deepseek-flash`，流式 Chat Completions，关闭 thinking，图片 data URL [源码/官方] | 是：`deepseek.rs` adapter 存在，流式 Chat Completions，可关 thinking；但示例模型 `deepseek-chat` 与 2026-12 官方模型表不一致，且图像限 512px/low [源码] | 是（同 Freefall 系） [源码] |
| Decision/Fast 模型 | 官方称实时安全探针 + 二次复核，不等于公开的独立 Decision API [官方] | 独立 `Decider` 接口：predicate/choice/score；可文本/图像；本地 heuristic **忽略图像**；OpenAI Decisions 送图；`structured:<provider>` 可把图像传给任一所配 Provider [源码] | 本地 workers：Dexter-1-0.8B（指针）、VLX-Decide-1.0-2B（视觉决策/验证）；也可 Gemini/OS verify [源码/官方] | Decision backend 可为 Gemini 或本地 Nemotron（文本-only）[源码] |
| 典型单帧动作延迟 | 官方未公布 ms/FPS；称比旧 computer use 快 17×/26×，OSWorld 2.1 约 2 分钟/任务 [官方] | 纯框架开销 instant 23/27 ms p50/p95；注入 1.2 s TTFT + 0.4 s safety 的模拟点击首个动作 1660/1796 ms，done 2220/2352 ms（**离线模拟，非真实 DeepSeek 测试**）[公开数据] | X11 1080p 捕获 5.74/8.71 ms；Xvfb 1280×720 无模型循环 49.32/78.09 ms；DeepSeek TTFT 1,358.83 ms p50 fast（n=5）；无完整 DeepSeek 动作闭环公开数据 [公开数据] | 未给出延迟数据 [源码] |
| UNO v1.50 兼容 | 不可用 [官方] | 不原生支持；需把命令映射到 `P/UP/PC/UPC/C/D/N` 并接入自有执行器；命令层可流式，动作协议需适配层 [源码/推断] | 不原生支持；MCP `desktop_act` 为指针/键鼠，需外部把协议坐标映射成 click；D/N 无对应执行；需适配层 [源码/推断] | 同 Freefall 系，需适配层 [推断] |
| 本任务优先级 | 仅架构研究，不部署 | **优先参考/候选** | 备选（低延迟执行/X11 本地 worker），非首选框架 | 备选参考，无独特优势 |

## 2. OpenAI Skydive 公开架构与真实边界

### 2.1 已由官方文档证实 [官方]

- 官方页面：<https://openai.com/index/meet-skydive/>；文档：<https://learn.chatgpt.com/docs/features/skydive>；帮助中心：<https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac>；发布报道：<https://techcrunch.com/2026/12/14/openais-skydive-offers-high-speed-voice-controlled-computer-use/>（2026-12-14 上线，macOS）。
- Skydive 在 ChatGPT 桌面端 macOS 内运行；语音模式下**持续接收整屏 live video 与麦克风音频**，用户话音未落即可开始点击/打字/滚动；动作执行期间视频流继续，用户移动鼠标可接管。
- 官方将其与旧“请求截图→动作→再截图”循环作对比；推理栈针对实时音视频流优化，模型为 GPT-6 家族（页面与系统卡引用 GPT-6.1 Terra 作为对比基准）。
- 官方性能声明：相对旧 ChatGPT computer use（GPT-6.1 Terra Fast）Default 快 **17×**、Fastest 快 **26×**，整体 >10×；OSWorld 2.1 约 **2 分钟/任务**（旧 11 分钟）。**未公布 FPS、首 token ms、首个有效动作 ms 或上下文长度**；TechCrunch 仅称 Fastest 模式约 300 clicks/min。
- 平台/权限：macOS 26+，ChatGPT desktop app；需要 Screen Recording、Accessibility/Device Control；仅 Pro 100/200/500（除 EEA/UK/瑞士）与 Business Premium；语音与视频不落盘保留；限额与 credits 计费。
- **没有公开开发者 API、SDK、第三方模型替换或脚本接口** [官方]；因此不能把 Skydive 用于本机离线评测，也不能在 DeepSeek/本地模型上“复刻其底层实时模型”。社区项目是独立反向实现，不是 OpenAI 官方组件。

### 2.2 Skydive 类架构与传统 CUA 多轮截图的本质差异

| 方面 | 传统 CUA / 现有多轮 VLM | Skydive 类实时交互 |
| :--- | :--- | :--- |
| 视觉输入 | 每轮请求一张（或少数几张）截图；轮次间有请求边界 [已证实：Freefall/DeskDive 源码] | 单个持续会话中不断涌入的视频帧+音频 token [官方] |
| 动作开始 | 通常等完整响应/工具调用返回后执行 [已证实：DeskDive 串行执行] | 可在用户说话未完或模型仍在推理时提前执行 [官方；Freefall 的命令流式执行是部分近似] |
| 时间对齐 | 截图与动作之间有上传/排队时间，画面可能已变 | 持续帧流让模型跟当前屏幕状态，低延迟栈缩小过期窗口 [官方/推断] |
| 模型/系统 | 通用 LLM/VLM + 外部循环 | 面向流式多模态与实时工具调用联合优化的闭源模型+服务端系统 [官方] |
| 真实 FPS/延迟 | 取决于请求、网络、模型完整输出 | 官方未公布；不能假定 30 FPS 或 500 ms |

## 3. Freefall 源码级分析

仓库：<https://github.com/walidboulanouar/freefall>（v0.3.0，2026-12-17；MIT；约 28.1k stars）。核心源码：`src/freefall/brain/loop.py`、`prompt.py`、`capture/capturer.py`、`capture/ring.py`、`providers/deepseek.py`、`providers/openai_compatible.py`、`decide/base.py`、`decide/local.py`、`decide/openai_decisions.py`、`decide/structured.py`；Linux 客户端：`clients/linux/src/`；文档：README、`BENCHMARKS.md`、`docs/what-leaves-your-computer`。

### 3.1 屏幕采集：连续采、但普通 Planner 不等价于连续视觉 [源码]

- Python brain 侧 `capture/capturer.py`：后台线程按 `fps`（默认 **4.0**）轮询抓屏；抓图后经 `ChangeGate` 比较；未变化帧丢弃、不编码，只更新 ring 最新帧的 `verified_t`；保留帧以 **JPEG quality 70**、长边默认上限 **1280** 编码；`FrameRing` 默认 `maxlen=8`，没有按时间自动过期机制（只按容量淘汰）；记录 `grab_ms`、`encode_ms` 等时间。
- 实际抓图由 `capture/backends.py` 选择：macOS ScreenCaptureKit；其他平台走 `mss` 可移植回退（该 Python 模块是旧的 macOS brain 路径，Linux 原生采集/输入在 Rust Linux 客户端实现）。
- Linux Rust 客户端（`clients/linux`，源码摘要）：
  - X11：根窗口 + RandR 显示器捕获；private 模式使用目标窗口的 Composite pixmap；截图按整数因子降采样到最大宽度（`--max-width` 320–7680，默认上限 1920）。
  - Wayland：**ScreenCast portal + PipeWire**；全屏为 monitor source，private 为 window source；只接受 portal 授权的 stream（校验 `pipewire-serial`/旧 node id），不降级到全屏。这对本机 **GNOME Shell Wayland** 比 DeskDive 的 `grim`/KWin 专用实现更有希望，但 Waydroid 窗口能否被 portal 作为 window source 捕获需实测 [待实测]。
- 输入：Linux **Background 模式**通过 AT-SPI `Action`/`EditableText`/`Component.GrabFocus`，**拒绝坐标点击**；**Drive 模式** X11 用 **XTest**，Wayland 用 **RemoteDesktop portal**；停止监视 X11 用 XInput2，Wayland 用 GlobalShortcuts portal；headless 客户端拒绝 Drive 的同意流程（需要 app 同意）。UNO 需要坐标点牌和确认操作，因此只能考虑 **Drive 模式或自写执行器**，Background 不适用 [源码/推断]。

### 3.2 Planner / Decision Model 分层与 DeepSeek 路径 [源码]

- **Planner**：读当前帧 + 上下文，以 SSE 流式输出“一行一条命令”；`LineParser` 在换行到达时立即解析；命令入队，单一 dispatcher 按顺序做安全门检查与执行；因此**先到的命令可在外层模型仍生成后续命令时执行**。默认 `max_turns=6`、`max_seconds=120`、`frames_per_turn=1`、`max_tokens=600`、response timeout 1.5 s。流中断/分叉/未闭合尾行不会执行：中断只丢弃该行，已完成行已经运行；`done` 之后忽略后续行 [源码]。
- **DeepSeek**：`providers/deepseek.py` 继承 `OpenAICompatibleProvider`，`vendor="deepseek"`；发 `POST {base_url}/chat/completions`、`stream=true`、`thinking={"type":"disabled"}`；设置 `coordinate_space=NORM1000`（注释：直接要像素时 `deepseek-flash` 垂直定位常偏，0–1000 网格更准）；README 示例 `deepseek:deepseek-flash`，并明确 `deepseek-v4-pro` 不能读图。`openai_compatible.py` 把每帧作为 `{"type":"image_url","image_url":{"url": data_url}}` 附在最后一条 user 消息，未显式设置 `detail`/重采样（由 DeepSeek API 自动处理）；默认 `max_tokens=800`、temperature 0.2 [源码]。
- **传输的是图像还是文本**：DeepSeek Flash 作为 Planner 时收到**真实图像（data URL）+ 文本 prompt/上下文**，不是 OCR 描述；当使用本地模型 planner 时，图片同理发往本地服务；`deepseek-v4-pro` 或纯文本本地模型不能承担视觉规划 [源码/官方]。
- **Decision Model**：`decide/base.py` 定义 `Question(kind: predicate|choice|score, instructions, options/levels)`，可带 `images` 与 `state`；返回概率/选项/分数，**不是自由文本，也不能直接控制鼠标键盘**。本地 `decide/local.py` 是纯文本多语言词法 heuristic，明确**忽略 `images` 与 `state`**；因此**本地默认 Decision Model 不具备视觉理解**。`openai_decisions.py` 把当前图像发给 OpenAI `gpt-6-luna` Decisions API（单次请求、30 s timeout，图片输入）；`structured.py` 将问题 JSON + images 传给任意 `Provider`（理论上可配 `ollama:`/`vllm:`/`openai-compatible:` 的视觉模型，或 `deepseek:deepseek-flash`；但需验证模型遵守严格 JSON schema，且不是默认测试路径）[源码/推断]。Planner 与 Decision Model 可用不同供应商/密钥 [源码]。
- **上下文/状态**：每轮用 `ring.latest(frames_per_turn)` 的最新帧；`inspect` 裁剪图只保留到下一轮然后清空；`prompt.py` 中 transcript 保留最近 5 条、confirmed commands 最近 12 条、feedback 最近 6 条、global notes 最近 5 条；任务摘要/notes/无障碍元素表随轮次携带；**没有发现显式 token-budget 对话历史压缩器**，主要靠条数截断与 `max_turns=6`/`max_seconds=120` 会话寿命限制 [源码]。
- **本地简单动作**：Freefall 有 instant 命令（滚动、标签页、缩放、点击、输入、打开、`again` 等）可跳过模型；但这是固定桌面命令集合，**不含 UNO 的规则判断**。可在外部加本地规则引擎跳过 DeepSeek，Freefall 本身无 UNO 插件机制 [源码/推断]。

### 3.3 Freefall 延迟数据的真实口径 [公开数据]

- `BENCHMARKS.md`（2026-12-15~17，Apple M1 Pro，离线模拟；消息模型与安全决策用 stand-in，并非真实 DeepSeek 请求）：
  - Freefall 纯开销：instant command action p50/p95 **23/27 ms**；注入 1,200 ms 模型 TTFT 与 400 ms safety decision 后，pixel click first acknowledged action p50/p95 **1,660/1,796 ms**，done p50/p95 **2,220/2,352 ms**；type 场景 action p50/p95 1,194/1,370 ms，done 2,178/2,282 ms。
  - 高亮/滚动等局部更新：指针反馈可早于安全确认，但**真正执行动作仍需等待安全判定与调度**；首 token 不等于首个有效动作，更不等于动作执行完成。
- Freefall 未提供真实 DeepSeek 的 43 图/游戏测试数据；`tested_models.json` 目前为空（2026-12-15）。因此“Freefall + DeepSeek”端到端延迟必须本机实测，不能引用上表当作 DeepSeek 数据 [源码/待实测]。
- DeskDive README 公开的 DeepSeek TTFT：fast 模式 p50 **1,358.83 ms**、low reasoning p50 **1,489.22 ms**（n=5，测试机 i9-14900KF + RTX 4090 + Linux X11；网络条件未披露）。这是首 token，不是完整动作或执行完成 [公开数据]。

## 4. DeskDive 源码级分析

仓库：<https://github.com/lymvista/DeskDive>（v0.3.0；Rust 单二进制约 17.1 MiB；MIT OR Apache-2.0）。关键源码：`src/desktop/x11.rs`、`src/desktop/wayland.rs`、`src/desktop/driver.rs`、`src/models/brain/chat.rs`、`media.rs`、`deepseek.rs`、`openai_compat.rs`、`tools.rs`、`src/control/work.rs`、`src/models/verify/`、`engine/`。

### 4.1 架构与输入输出 [源码]

- `Driver` trait 抽象 `capture(bounds)`, `active_window()`, `pointer()`, `move_to`, `button`, `wheel`, `key`, `type_text`, `input_events()`；`observe()` 抓帧、归一化 pointer、缩放、保留最多 16 个 observation，并分配 observation id；动作执行带串行锁、缓动移动（90–220 ms）、按下状态跟踪、失败自动释放、stale observation 拒绝。
- Rust 本地运行时默认 `motor="direct"`、`verify="os"`，不强制 CUDA；可选 Python GPU workers：`engine/dexter`（Dexter-1 0.8B 指针）、`engine/vlx`（VLX-Decide 1.0 2B 视觉验证/决策），一次只能跑一个本地 GPU worker [源码/官方]。
- MCP server：`deskdive mcp` 通过 stdio JSON-RPC 提供 `desktop_observe`（HUD 排除的 PNG+屏幕几何）、`desktop_act`（单个指针/键/等待或语义动作）、`overlay_annotate`、`session_status/resume/stop`；这是请求/响应工具接口，**不是持续视频流** [源码/官方]。适合作为后续“执行器 + 截图接口”，但不是视觉 Agent 本体。

### 4.2 屏幕捕获与 Linux 兼容性 [源码]

- **X11**：`x11rb` 连接，独立 capture connection；`Capture::new/grab`，使用 MIT-SHM（测试验证 `uses_shm()==true`），不可用时回退 `XGetImage`；接受任意 `Rect` 并返回 RGBA；支持 active window 查询与裁切；公开 1080p 实测 **p50 5.74 ms / p95 8.71 ms（n=20，i9-14900KF/RTX 4090，Live X11）**。输入通过 **XTest** `fake_input`（pointer、button 1/2/3、wheel 4/5、keyboard），坐标超过 `i16` 会报 `InvalidInput`；物理输入监控可用 XI2。
- **Wayland**：原生 Wayland 采集是 **feature-gated** 且**只有采集**；支持 **wlroots `grim`**（`wlr-screencopy`）和 **KDE Plasma**（KWin `ScreenShot2`/Spectacle fallback）；**源码没有 portal、PipeWire 或 GNOME 专用实现**，非 KDE/wlroots 会走到 `grim` 并报错；原生 Wayland 下**没有 pointer/keyboard 注入**（点击/打字/打开 URL 等 mutating action 被拒绝），只能 observe/annotate/wait。文档称 Wayland 使用 XWayland 默认路径，但当前桌面是 **GNOME Shell 50.1, XDG_SESSION_TYPE=wayland**，若 Waydroid 窗口是原生 Wayland surface，X11 capture 可能看不到它；必须本机验证 [源码/待实测]。
- 图片编码：`media.rs` 取 RGBA → 若超过 `limit` 用三角滤波等比缩小 → JPEG quality **85** → base64 data URL；**DeepSeek 专用 limit=512、`detail:"low"`**（OpenAI 为 1024、auto）[源码]。

### 4.3 请求模式、上下文、DeepSeek 限制 [源码]

- `chat.rs` 的实现是 OpenAI Chat Completions 风格：维护 `Transcript`（messages、pending calls/results、scene、generation）；**每次请求只附加一张最新 JPEG**；一旦请求带有新图，**从历史副本中移除先前所有 screenshot blocks**（替换成 `[prior screenshot omitted]`，纯文本保留）；新响应校验通过后才提交裁剪后的历史；无新图时不会裁剪（旧图仍可能留在 context）。因此**不是每轮重新上传所有历史截图**，但会把当前整帧压到 512/low 再上传，且文本/工具历史会随会话累积（没有看到 token-budget 截断器）[源码]。
- `deepseek.rs` 表明 DeepSeek 适配支持 fast（`thinking={"type":"disabled"}`）与 reasoning（`thinking={"type":"enabled"}` + `reasoning_effort`）两种模式；reasoning 时必须保留 `reasoning_content`；配置示例写的是 `deepseek-chat`。**注意**：2026-12-18 DeepSeek 官方文档当前模型是 `deepseek-flash`（支持视觉）与 `deepseek-v4-pro`（不支持视觉），未列出 `deepseek-chat`；因此配置示例可能过期，实际接入前必须改为官方视觉模型并实测 [源码/官方]。
- 工具 schema：`tools.rs` 定义 `click/drag/scroll/key/text/inspect/wait/...`，坐标是屏幕归一化 `[0,1]` 的点或像素框；只接受完整 function call；`finish_on_success` 决定是否结束 turn；**没有 UNO 语义动作 `P/D/N`** [源码]。

### 4.4 DeskDive 公开性能数据与适用边界 [公开数据]

- 硬件：Intel i9-14900KF、24 核/32 线程，RTX 4090 24 GiB，Linux X11，kernel 5.15.0-204，driver 615.71.09。
- 1080p capture p50/p95：**5.74 / 8.71 ms**（n=20，现场 X11 MIT-SHM）。
- 隔离 `os_gui_20` loop（1280×720 Xvfb，无模型）：**49.32 / 78.09 ms**（n=20，约 20 actions/s）；注意不是 1080p 物理桌面、也不是完整模型闭环。
- DeepSeek TTFT（n=5）：**1,358.83 ms p50 fast / 1,489.22 ms p50 low reasoning**；无完整动作响应/执行耗时。
- Dexter-1 0.8B：cold RTT 40.97 ms、paired-cache 24.83 ms，VRAM peak **3,082 MiB**（RTX 4090）；VLX-Decide-2B：**403.71 ms p50**，12/12 verdicts，VRAM peak **5,700 MiB**。
- Gemini Live：setup 1,622.71 ms，first audio 2,426.12 ms（text prompt）；audio prompt setup 1,281.46 ms，first audio 2,983.55 ms。说明实时语音 WebSocket 也不是“毫秒级即得”。
- **结论**：DeskDive 是优秀的低延迟本地桌面采集/执行/MCP 运行时，但不是自带持续视觉理解的 Agent；DeepSeek 走 turn-based Chat Completions，且 512/low 压缩对 UNO 细牌面识别是明显风险。其 1080p 捕获性能也不能直接外推到本机 GNOME Wayland + Waydroid 窗口。

## 5. 其他开源替代方案（简评）

- **OpenSkydive**（<https://github.com/Anil-matcha/open-skydive>，MIT）：与 Freefall 同源思路的 Python brain + Swift/Rust 客户端；change-gated 截图流、逐行命令、本地 instant 命令、DeepSeek/Gemini/Ollama/OpenAI-compatible；有 Gemini Live 预览；**没有公开延迟基准**；在 Linux 上的采集/输入/DeepSeek 视觉路径与 Freefall 类似，未发现比 Freefall 更适合 UNO 的独有机制 [源码/官方]。
- **OpenAI Skydive 社区仿制**（如 `StreamRUA`、`DeskDive`、`Freefall`）[源码/官方]：均不是 OpenAI 官方实现；不要把其中任何一个的“支持 DeepSeek”表述为“具备 Skydive 的持续视频能力”。
- **MiniCPM Live / Qwen Omni Realtime**：第三方分析指出 MiniCPM Live 本地全双工输出是字幕文本、不能执行桌面操作；Qwen Omni Realtime adapter 未验证，不建议作为生产基础 [公开数据/源码分析]。

## 6. 对 UNO 项目的适配结论

### 6.1 与现有项目结构的衔接

- 当前项目已有 `data/screenshots/game/uno_duo_g01..g43.png`（1706×960，Waydroid 内部 `screencap`，无窗口边框）、43 条人工标注、`phase1/protocol.py`（严格 v1.50 正则/围栏/坐标映射）、`phase1/imageops.py`、`phase1/report.py`、`phase1/benchmark.py`。**没有自动化桌面包/输入执行模块**，现有采集方式为 `echo 'screencap -p ...' | sudo -n waydroid shell sh`（只读截屏，历史上仅用户手动操作游戏）。
- 若复用 Freefall/DeskDive：必须新增“采集/执行适配层”，不能直接拿其固定桌面命令替代 v1.50 协议；且当前桌面为 GNOME Wayland，DeskDive 原生 Wayland 不支持 GNOME；Freefall 的 Wayland portal 支持更现实，但 Waydroid 窗口、Drive 模式同意流程、坐标映射、Waydroid 内部 vs 桌面合成截图的一致性均需要本机验证 [待实测]。

### 6.2 结论

1. **Freefall 更适合 UNO 原型/参考**，原因是 Linux X11+Wayland portal 覆盖、真实的 DeepSeek 流式 Chat Completions 图片路径、独立 Decision 接口、逐行流式执行与较清晰的 context 行为；推荐先参考其 provider/loop 设计，而不是直接启用其桌面执行器。
2. **DeskDive 作为低延迟本地执行/MCP 备选**更合适（尤其未来确认在 X11 下运行时），但当前 GNOME Wayland 环境与 DeepSeek 512/low 压缩使其不适合作为第一选择；不要因为其“<25 ms/step”宣传就认为可解决 UNO 视觉。
3. **Skydive 官方仅作架构参照**：它证明“持续视觉 + 流式动作”可显著降低交互延迟，但闭源、无 API、仅 macOS，本项目不能直接使用；UNO 是回合制，不需要 30 FPS 视频流，核心仍是视觉理解正确率与动作合法性。
4. **两者都不是 UNO 持续视觉 Agent 的现成交付物**；下一步最小验证应先评估 DeepSeek Flash 直接看单帧 UNO 截图的能力，再决定是否搭建 Freefall/DeskDive 式捕获/执行外壳。

## 7. 尚未验证的假设与待实测清单

- Freefall Linux 客户端在当前 GNOME Wayland 上能稳定捕获 Waydroid 窗口/全屏与 portal 授权流；`private` 窗口源是否列出 Waydroid 窗口 [待实测]。
- Freefall Drive 模式在本机 Wayland 的 RemoteDesktop portal 是否可用、headless 同意流程如何完成、坐标映射到 Waydroid 窗口是否正确 [待实测]。
- DeepSeek Flash 对 Freefall 1280px JPEG q70 与 Direct API 原图（API 自动缩放到约 1300×1300 像素预算、每图 ≤1024 tokens）在 UNO 小牌面文字上的实际识别差异 [待实测；需用户批准外发截图/付费]。
- Freefall `Decision Model` 用本地视觉模型（Ollama/vLLM 作为 `structured:` provider）是否严格遵循 JSON schema、延迟是否可接受；默认 local heuristic 不能用于视觉判定 [源码已证实/性能待实测]。
- 桌面合成捕获 vs Waydroid 内部 `screencap` 的尺寸、帧率、延迟与裁剪坐标对齐 [待实测]。
- DeskDive 在 X11/XWayland 下是否能捕获 GNOME 的 Waydroid 窗口；其 Wayland 输入分支在 v0.4.0 前不可假设可用 [源码已证实/待实测]。

## 8. 链接与证据来源

- OpenAI Skydive: <https://openai.com/index/meet-skydive/>；<https://learn.chatgpt.com/docs/features/skydive>；<https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac>；<https://techcrunch.com/2026/12/14/openais-skydive-offers-high-speed-voice-controlled-computer-use/>。
- Freefall: <https://github.com/walidboulanouar/freefall>；源码文件见上；<https://github.com/walidboulanouar/freefall/blob/main/BENCHMARKS.md>；<https://github.com/walidboulanouar/freefall/blob/main/docs/what-leaves-your-computer/index.html>。
- DeskDive: <https://github.com/lymvista/DeskDive>；<https://github.com/lymvista/DeskDive/blob/main/docs/wayland.md>；源码 `src/desktop/x11.rs`、`src/desktop/wayland.rs`、`src/models/brain/chat.rs`、`media.rs`、`deepseek.rs`。
- OpenSkydive: <https://github.com/Anil-matcha/open-skydive>。
- 社区分析（第三方，仅作交叉参考）：<https://github.com/shajuye/skydive-opensource>（含 `ANALYSIS.md`）。
- 本机事实：`docs/ENVIRONMENT.md`（RTX 5060 Laptop 8151 MiB、GNOME Shell 50.1 Wayland、XWayland DISPLAY=:0、Waydroid 1706×960）；本轮 `nvidia-smi` 显示已有 llama-server 进程占用约 4508 MiB，临时可用显存约 3.4 GiB。
