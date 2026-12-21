# UNO Agent 模型候选评估：游戏模型、DeepSeek 与本地实时视觉/决策模型（2026-12-18）

> 仅调研与规划；未下载任何模型、未调用任何付费 API、未修改现有代码/标注/协议/历史实验。  
> 证据标签：**[源码]** 阅读模型卡/仓库源码；**[官方]** 官方文档/论文/项目页；**[公开数据]** 第三方或项目方公开基准；**[历史本机数据]** 本项目既往已完成的离线实验；**[推断]** 基于架构的合理推断；**[待实测]** 必须本机/获授权后实测。

## 0. 先看基线：为什么不再继续调 Qwen3-VL-4B

来自本项目已完成且冻结的结果（`runs/game_duo_screening_20261218_v2/`、`runs/game_duo_prompt_tuned_20261218_v3/`、`docs/EXPERIMENT_LOG.md` E-20261218-04；43 张 1706×960 Waydroid UNO 截图，43 条 `annotated_by="human"` 标注，动作样本 n=36 complete，7 partial；GT：P=6、D=3、N=27，全预测 N 多数类基线 **75.0%**）[历史本机数据]：

- 基线 v2 1024_mt32：动作准确率 **16.7%（6/36）**，坐标 50%（3/6），协议 100%，P50/P95 模型请求延迟 731.5/737.8 ms。
- tuned Prompt 1024_mt32：动作准确率 **72.2%（26/36）**，但仍低于 N 多数类 75.0%；预测 N=38/P=5/D=0，P recall 2/6、D recall 0/3；坐标 **16.7%（1/6）**；严格口径探针 Top card 19.4%、有效颜色 31.7%、倒计时 53.7%、UI 状态 62.8%、手牌张数 48.8%、关键手牌 exact 2.5%；P50/P95 660.9/775.9 ms（仅模型请求，不含截图/执行/端到端）。
- **结论**：本地 4B 路线的瓶颈是细粒度视觉状态识别与策略/合法性联合推理，不是 Prompt 措辞；已停止继续 Prompt 调优。新模型必须至少在严格口径的牌面/手牌识别上有可验证提升，否则不能进入实时系统。

## 1. 候选模型按角色分类

UNO Agent 需要的能力不是单一“玩游戏”模型，而是四个不同角色，不能混为一个：

| 角色 | 需要输出 | 典型候选 | 说明 |
| :--- | :--- | :--- | :--- |
| R1 视觉状态提取 | 结构化 JSON：顶牌、颜色、手牌列表、张数、回合归属、弹窗/动画、倒计时 | DeepSeek `deepseek-flash`；本地 Qwen3-VL-2B（弱于已失败 4B）等 | 决定能否看懂局面；当前最大瓶颈 |
| R2 策略/规划 | 在给定（或视觉直接得到）状态下选 `P/UP/PC/UPC/C/D/N` | DeepSeek `deepseek-flash`（多模态或纯文本）；DeepSeek `deepseek-v4-pro`（纯文本 Planner） | 若状态已由本地视觉给出，文本 Planner 足够且更便宜 |
| R3 快速二元/分类 Decision | predicate/choice/score：是否己方回合、是否稳定、是否要弹出选色、是否可出牌 | VLX-Decide-1.0-2B；Qwen3-VL-2B；Freefall 远程 Decisions/Gemini | 只能回答受约束问题，不能替代完整牌面 OCR |
| R4 低层指针/动作 | 点击坐标/鼠标位移/手势 | Dexter-1-0.8B、Holo-3.1-0.8B、GameScaling 0.8B/2B（动作块） | 解决“点到牌”，不解决“出哪张牌/是否合法” |

> **重要事实**：GameScaling、GameDojo、NitroGen、Gamer 都是**动作策略模型**（低层键鼠/手柄控制或 VLA action chunk），不是 UNO 规则/状态识别器；DeepSeek 与 Qwen3-VL 是通用 VLM，不是专门游戏模型。没有任何候选被公开证明能直接玩 UNO 2v2 手游。

## 2. GameScaling（最知名的开源游戏基础模型之一）

### 2.1 事实与来源

- 仓库：<https://github.com/THUSI-Lab/GameScaling>（Apache-2.0，仓库/权重声明；论文 CC BY-NC-SA 4.0）；项目页：<https://gamescaling.github.io>；论文：arXiv **2610.28698**（2026-10-20，仓库称 ICLR 2027 投稿）；HF：<https://huggingface.co/THUSI-Lab/GameScaling> [官方/源码]。
- 骨干：Qwen3.5 系列，四档规模 **0.8B / 2B / 9B / 27B**；每档有 **S1（仅 Minecraft）** 与 **S3（27% Minecraft + 其他游戏混合）** 共 8 个 checkpoint；公开 1,600 小时游戏交互数据来自 80 个游戏，但**训练数据与训练代码未发布**，仓库只有推理/评测脚本 [源码/官方]。
- 权重：bf16 safetensors，约 **2.2 GB / 5.4 GB / 18.8 GB / 54.7 GB**；**官方没有 GGUF / AWQ / GPTQ / 4-bit 量化**，仅提供 vLLM 0.17.0 OpenAI-compatible 本地服务脚本（`/v1`，模型名 `gamescaling`，`max-model-len 32768`，`--limit-mm-per-prompt '{"image": 8}'`，GPU_MEM_UTIL 0.85；0.8–9B 单 GPU，27B TP2）[源码]。
- 输入：模板化 system prompt（`{GAME_NAME}`, `{GAME_RULES}`, `{KEY_BINDINGS}`，可选 mouse_aim 说明）+ **当前帧 + 默认 5 张历史帧**（JPEG q90，可 resize；游戏例子 480p/854×480）；支持 thinking 可选（需显式 prefill `<think>`/关闭标签）[源码]。
- 输出：严格格式 `<|action_start|>X Y Z ; g1 ; g2 ; g3 ; g4 ; g5 ; g6<|action_end|>`，每条 reply 覆盖 **200 ms 时间块 = 6×33 ms**；X/Y 是**鼠标相对位移千分比**（约 [-1000,1000]），Z 为滚轮，keys 编码 74 个键盘 token。**不是** `P/D/N` 语义动作，也不是屏幕绝对坐标/卡牌识别文本 [源码]。
- 论文/页面评测：Minecraft、ViZDoom、OmniGameArena、GameWorld；0.8B-S1 MCU 42.3%（600 steps）/59.3%；9B-S1 50.9/69.3；Qwen3.5 基线 4.0/0；project page 宣称 0.13–0.69 s/step vs 前沿模型 4–24 s（**未给出硬件/延迟口径详细条件，不可直接与本机 8GB 比较**）；ViZDoom corrected：9B-S3 11.5、27B-S3 8.5；论文结论指出持续预训练仍有 persistent gaps，跨游戏迁移差 [官方/公开数据]。

### 2.2 与 UNO 的适配判断

- **缺少的能力**：卡牌文字识别（点值/颜色/图标）、手牌实体列表、2v2 队伍/回合归属、UNO 弹窗与计时圈、合法出牌判断、`P/UP/PC/UPC/C/D/N` 语义动作输出；UNO 是回合制精确点击，不是 200ms 连续 FPS 鼠标位移控制 [推断]。
- **适配工作量（若强行做）**：需要（a）自建 UNO 动作层/规则状态机；（b）把相对鼠标位移 chunk 转成稳定的绝对点击/选牌动作（累计误差/无效移动风险）；（c）给 0.8B/2B 做 UNO 微调或外接视觉状态提取器——但**官方未发布训练代码/数据**，自建训练成本高且无成功证据；（d）在自定义游戏上部署需改 system prompt/动作格式/分辨率，而官方评测只在这些 3D/射击游戏上，不能从 Minecraft 表现推断 UNO [源码/推断]。
- **8GB 显存可行性**：[推断 + 待实测] 0.8B bf16 约 2.2 GB 权重，理论可放入 8 GB，但 vLLM 的 CUDA 图、视觉编码器、KV cache、多图输入（最多 8 张）和 CUDA/系统占用需实测，且本机现有 llama-server 已占 4.5 GB，必须停掉（需批准）才能腾出空间；2B 约 5.4 GB 权重，加 vLLM 运行时非常紧、8 GB 高风险；9B/27B 无官方量化，不可行；无官方 GGUF 意味着不能直接换 llama.cpp Q4。
- **延迟**：没有 0.8B/2B 在 RTX 5060 Laptop 8GB 上的 vLLM 实测；项目页 0.13–0.69 s/step 条件不明，不能当作 UNO 端到端延迟 [待实测]。
- **结论**：**当前不值得优先部署测试**，尤其 2B/9B/27B；若未来必须探索本地游戏动作模型，仅建议在主要路线失败后，经批准用 0.8B-S3 做离线适配可行性实验，成功概率低，不作为 Phase 下一主路线。

## 3. 其他游戏/GUI/动作模型

### 3.1 GameDojo-4B

- <https://huggingface.co/THUSI-Lab/GameDojo-4B>：Qwen3.5-4B 微调（约 5B BF16，safetensors），240h、120 bosses 的 GameDojo boss 战数据；输入 854×480 JPEG + system prompt，输出 200 ms action chunk（类似 GameScaling 格式）[源码/官方]。
- 无 UNO/通用游戏支持、无公开 VRAM/延迟/完整许可证说明、无官方量化；8GB 下 BF16 约 5 GB 权重已很紧，需停现有服务且实际余量小 [推断/待实测]。**不推荐**。

### 3.2 NitroGen（NVIDIA）

- <https://github.com/MineDojo/NitroGen>、<https://huggingface.co/nvidia/NitroGen>、arXiv **2601.02427**：493M 参数（SigLIP2 + DiT/流匹配风格），输入**单帧 256×256 RGB**，输出 **21×16 连续值**（21 个游戏手柄/轴）加 17 个按键；40,000 小时、1000+ 游戏；权重 `ng.pt`；仅 Windows 可执行游戏（可 Linux 推理服务）；**NVIDIA OneWay Noncommercial License** [官方/源码]。
- 强项为手柄动作游戏，弱于键鼠/RTS/MOBA；无卡牌 OCR、无鼠标点击坐标、无 UNO；即使 493M 能塞进 8GB，也不是 UNO 候选，且许可证非商用限制 [源码/推断]。**暂缓/不考虑**。

### 3.3 Gamer（VLA，流式推理）

- <https://github.com/RainBowLuoCS/Gamer>，arXiv **2611.18397**：Qwen3-VL/Qwen3.5 VLA，输入 screen/rules/controls/最近观察+动作/memory summaries，输出 200 ms 键盘鼠标 action chunk（类似 GameScaling）；Streaming-vLLM 在仓库中为 “Coming soon”，代码只有 readme/assets/流式 stub；benchmark 用 Qwen3.5-35B-A3B MoE，H200 TP4 **65.12 ms** vs TP1 **1306 ms**；权重/训练未明确发布 [源码/官方]。
- 35B MoE 不适合 8GB；推理代码未完整发布；不是 UNO。**暂缓**。

### 3.4 Holo-3.1-0.8B（GUI grounding）

- <https://huggingface.co/Hcompany/Holo-3.1-0.8B>：Qwen3.5-0.8B 系列，Apache-2.0，GUI/computer-use grounding 模型（0.8B–35B-A3B 系列，另有多个量化衍生）[源码/官方]。
- 适合做“在界面中定位目标元素/卡牌点击坐标”的低成本 grounder，不提供 UNO 规则/牌面值识别；0.8B 可在 8GB 内尝试（需实测量化版本/显存）；若未来要执行点击，可作为 R4 候选而非 R1/R2 [推断]。**待主要路线明确后再评估**。

### 3.5 Dexter-1-0.8B（指针控制）

- <https://huggingface.co/SteelmanLabs/Dexter-1-0.8B>、<https://github.com/Steelman-Labs/dexter>，Apache-2.0：0.8B VLA 指针模型；输入 instruction + 最新帧 + 200 ms 前一帧 + cursor crop + 最近 2 s 鼠标状态；输出目标位置、gesture（move/hold/click/double/right/scroll）和 status；论文称每步目标预测约 133 ms，Apple silicon 本地 ≥700 ms 退化，推荐 4090-class [源码/官方]。
- DeskDive 实测（RTX 4090 24GB）：cold RTT 40.97 ms、paired-cache 24.83 ms，VRAM peak 3,082 MiB [公开数据]。8GB 可能可用（需实测本机）；用途仅是“最后点哪里/怎么点”，不读牌面/不懂规则 [推断]。**R4 备选**。

### 3.6 VLX-Decide-1.0-2B（视觉决策验证）

- <https://huggingface.co/omlab/VLX-Decide-1.0-2B>：2.21B，BF16 约 4.4 GB，OmAI Model License v1.0；Predicate/Choice/Score 分类式决策，支持 text/JSON/images/video/candidates（bbox/point/polygon 等），一次 forward 输出分布，不自动回归；HTTP `POST /v1/systemone`；自报 Decision Index 64.5 / MADI6 80.4；model card 示例 68.4 ms 但无广泛延迟分布 [源码/官方]。
- DeskDive 在 RTX 4090 实测 p50 **403.71 ms**、VRAM peak **5,700 MiB** [公开数据]。5.7 GB + KV/运行时在 8GB（现有 llama-server 占 4.5GB）非常紧，需停止现有服务并实测；即使跑起来也只能做“是否稳定/是否己方回合/是否出现选色弹窗”等受约束 Decision，不能替代完整 UNO 牌面逐张识别，除非设计大量候选问题并验证准确率 [推断]。
- **R3 候选**：可作为混合架构的快速 gate/verification；优先级低于先验证 DeepSeek Flash 视觉。

### 3.7 Qwen3-VL-2B-Instruct（本地轻量 VLM）

- <https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct>：Apache-2.0，2B BF16，官方无预量化，但 llama.cpp/Ollama/LM Studio/vLLM 支持，社区 GGUF 多；8GB 显存宽裕（Q4 约 1.5–2 GB + mmproj，具体需实测）[源码/官方]。
- 公开极小样本：OpenSkydive 作者在 M3 Max 用 Ollama `qwen3-vl:2b-instruct` 控制 7/7、中位 1.14 s（非 UNO、非八卡同条件；4B 2.33 s、8B 4.94 s），仅作参考 [公开数据]。
- 预期：牌面/小字识别应弱于已失败的 Qwen3-VL-4B（同系列更小容量），不适合作为主视觉状态提取器；可作为**低延迟二元 Decision/画面稳定性 gate** 或对照实验 [推断/待实测]。**非首选**。

## 4. DeepSeek（官方 API 现状，2026-12-18 抓取）

来源：<https://api-docs.deepseek.com/quick_start/pricing>、<https://api-docs.deepseek.com/guides/vision>、<https://api-docs.deepseek.com/api/create-chat-completion>、<https://api-docs.deepseek.com/>。

### 4.1 模型与视觉能力 [官方]

| 模型 | 当前名称/说明 | Vision | Context/Output | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| `deepseek-flash` | DeepSeek-V4.1-Flash-1214 | **支持** | 1M / 384K max | 支持 OpenAI Chat Completions、Responses API、Anthropic API；thinking 默认开启，需要显式 `thinking:{"type":"disabled"}` 或 `reasoning_effort:"none"` 才适合低延迟规划 [官方] |
| `deepseek-v4-pro` | V4-Pro-0813 | **不支持** | 1M / 384K max | 纯文本 Planner 可用；**不能直接看截图** [官方] |
| `deepseek-chat` | 当前官方模型/价格表**未列出**；Freefall 文档也提醒 `deepseek-v4-pro` 不能读图 | 不可假定 | — | DeskDive 配置示例仍写 `deepseek-chat`，接入前必须换成官方 `deepseek-flash` 并实测 [源码/官方] |
| 旧名 `deepseek-v4-flash` / `deepseek-v4-flash-vision-exp` | 已退役但可调用并路由到 Flash 计费 | 同 Flash | — | 不应在新代码使用 [官方] |

- 视觉输入：Chat Completions 的 `content` 数组里 `{"type":"text"}` + `{"type":"image_url","image_url":{"url":"data:image/jpeg;base64,..."}}`（也支持公网 http/https URL ≤8192 字符、Files API）；支持 JPEG/PNG/GIF/WebP；`detail` 可设 `low`（下采样到 512×512）/`high`/`original`/`auto`；**每张图最多 1024 tokens**，自动缩放到约 **1300×1300 像素预算**；单请求最多 600 张图，body ≤48 MiB，单图 ≤32 MiB（base64/URL）/64 MiB（file_id）；assistant 消息中放图会 400，图片可放 user/system/tool 消息 [官方]。
- 对 UNO 的关键影响 [推断 + 待实测]：
  - 1706×960 面积约 1.638M，恰好接近 1300×1300=1.69M；`original/auto` 可能保留接近原分辨率（尤其长边），但**每图 1024 tokens 上限**，小牌面文字/数字 OCR 仍有信息瓶颈，必须先实测。
  - `low`（512×288 左右）会把牌面数字/图标压得很小，**不应作为默认**；DeskDive 的 DeepSeek 固定 512/low 对 UNO 很可能不利。
  - thinking 默认开启会显著增加首 token 延迟和输出 token；低延迟 UNO 应显式关闭 thinking，并设置低 `temperature`、小 `max_tokens`。
- 官方不公布 DeepSeek 自身延迟 SLA；第三方 DeskDive 公开 TTFT（n=5）：**1,358.83 ms p50 fast / 1,489.22 ms p50 low reasoning**（完整响应、首个有效动作、执行端到端均未公布）[公开数据]；必须本机网络 + API 实测 [待实测，同步需授权]。

### 4.2 价格与估算（估算必须标明假设）

官方价格（USD / 1M tokens，peak Mon–Fri 01:00–04:00 与 06:00–10:00 UTC，不含中国节假日；其余 off-peak 减半）[官方]：

| 模型/计费 | 输入 cache miss（peak） | 输入 cache hit（peak） | 输出（peak） | off-peak |
| :--- | ---: | ---: | ---: | ---: |
| `deepseek-flash` | $0.30 | $0.006 | $1.20 | miss $0.15 / hit $0.003 / out $0.60 |
| `deepseek-v4-pro` | $1.32 | $0.044 | $3.96 | miss $0.66 / hit $0.022 / out $1.98 |

- 单次 Flash 非 thinking 请求估算（假设输入 1.5k–4k tokens，含图像上限 1024 tokens；输出 10–50 tokens）：peak 约 **$0.00031–$0.00126/次**，即 **$0.31–$1.26 / 1000 次**；取中间 2.5k 输入 + 30 输出约 **$0.000786/次 ≈ $0.786/1000 次 peak**，off-peak 约 **$0.393/1000 次** [推算]。不含重试、长对话历史、缓存命中不确定、图像超过 1024 token 限制前实际 token 数、网络；以官方控制台 usage/账单为准。
- 43 张静态图单次评测远低于 $1；加 3 次重复 + 多轮模拟（几百次调用）通常也在个位数美元以内，但**任何付费/外发都需用户先明确批准**。
- 本地模型无 API 费用，只消耗电/硬件；但下载权重、运行环境与 GPU 占用需另行授权。

### 4.3 DeepSeek 在 UNO 的四种角色（模式 A/B/C）

| 模式 | 路径 | DeepSeek 看到什么 | 优点 | 风险/前提 |
| :--- | :--- | :--- | :--- | :--- |
| A：直接多模态 | 截图 → `deepseek-flash` → 动作/状态 → 校验 | 当前整帧 + 规则/协议 prompt（可选极少量历史+状态） | 架构最简单，先验证“看不懂图”是否被解决；无需本地视觉模型 | 外部上传截图须批准；1024 token/图 与 512 low 限制；延迟网络依赖；可能仍需结构化探针验证可信度 |
| B：本地视觉→结构化状态→DeepSeek Planner（文本） | 本地 VLM/OCR → JSON 状态 → `deepseek-flash`/`deepseek-v4-pro` 文本 → 动作 | **只看到结构化状态**（不含图）；可关闭 thinking 降延迟/成本 | 数据不外发图片（仍外发状态文本需确认）；Planner 可换模型；纯文本便宜快 | 本地视觉当前无可靠候选（4B 已失败）；状态错误会被 Planner 放大；仍需外部校验 |
| C：持续视觉→快速 Decision→DeepSeek 按需规划 | 本地/远程持续帧流 → 快速 Decision（gate/异常/关键时刻）→ 必要时调用 Planner | 通常只看按需帧或结构化状态；不是持续视频流 | 减少 API 调用、响应快、贴近 Skydive 分层思想 | 框架不现成；本地快速视觉模型仍待选/验证；长时状态同步复杂 |

> **核实结论**：DeepSeek 的“多模态”是实打实的 `image_url` 视觉输入（`deepseek-flash`），不是把图像转成文本描述伪装多模态；但**它不是 Skydive 式持续音视频实时交互模型**，没有公开的 Realtime 流式视频接口。不能把 OpenAI-compatible 的文本兼容误当成多模态，也不能把 `deepseek-v4-pro` 当视觉模型。

## 5. 8GB VRAM / 本机资源可行性总表

本机实测：RTX 5060 Laptop GPU，8151 MiB VRAM；当前 `llama-server` 进程占 **4508 MiB**（Qwen3-VL-4B Q4），另有 uuyc_server ~162 MiB，空闲约 3.4 GB；系统内存 `free -h` 显示 14 GiB（标称 16GB），可用约 7.1 GiB；20 CPU 线程 [本机只读检查]。以下均为**需停止现有 llama-server 后**的单模型估算 [推断/待实测]：

| 候选 | 权重大小/格式 | 8GB 结论 | 主要限制 |
| :--- | :--- | :--- | :--- |
| DeepSeek Flash（云端） | 无本地权重 | **不占本地 VRAM** | 需网络、Key、费用、图片外发批准；延迟与隐私 |
| Qwen3-VL-4B Q4（现有） | ~4.5 GB 含服务 | 已可运行 | 已证明识别不足；不建议继续 |
| Qwen3-VL-2B-Instruct | BF16 ~4GB / Q4 GGUF ~1.5-2GB | Q4 可；BF16 紧但可 | 能力弱于 4B；无 UNO 验证 |
| VLX-Decide-1.0-2B | BF16 ~4.4GB；DeskDive 实测 peak 5.7GB@4090 | 很紧，需实测 | 需 OmAI 许可；仅受约束 Decision |
| Dexter-1-0.8B | ~3.1GB peak@4090 | 可能可 | 仅指针/手势；需配套推理栈 |
| Holo-3.1-0.8B | 0.8B BF16/量化 | 可 | 仅 GUI grounding；待测 |
| GameScaling-0.8B | bf16 2.2GB | vLLM 下可能可，需实测 | 无 UNO/OCR/动作协议；无官方量化/训练代码 |
| GameScaling-2B | bf16 5.4GB | 很紧/高风险 | 同上 |
| GameScaling-9B/27B | 18.8/54.7GB | **不可** | 无量化，8GB 不可能 |
| GameDojo-4B | ~5GB BF16 | 紧/高风险 | 非通用、无 UNO |
| NitroGen | 493M（游戏手柄） | 可（若能用） | 手柄/Windows/非商用；非 UNO |

## 6. 推荐短名单与决策

1. **首选验证：DeepSeek `deepseek-flash`（vision，thinking disabled）模式 A**。理由：无需本地显存、当前官方视觉支持明确、OpenAI 兼容接入成本低、成本极低；可以直接检验核心假设“更强的云端 VLM 是否能解决 4B 的牌面 OCR/手牌/动作判断”，同时测 first token、first valid action、完整响应、状态不一致率。**前置条件：用户批准付费 API、Key、上传 43 张项目截图并确认预算。**
2. **若模式 A 视觉准确但仍需本地/隐私/降延迟：模式 B 的 DeepSeek 文本 Planner 容易做（`deepseek-v4-pro` 或 Flash 关 thinking 的纯文本）；但必须首先有可靠本地视觉状态来源。**
3. **本地模型暂不盲目下载**：Qwen3-VL-2B 只会比已失败的 4B 更弱，不作为主视觉提取；VLX-Decide-2B/Dexter-0.8B/Holo-0.8B 只作为后续混合架构的 R3/R4 候选，需在 DeepSeek 验证结果明确后申请下载；下载权重/运行环境需要用户同意。
4. **GameScaling 暂缓实际部署测试**：0.8B 虽能理论进 8GB，但其动作空间、缺少训练代码/数据、游戏域差异、无 UNO OCR 使其成功概率低；不应作为“高优先级开源实时游戏模型”投入。
5. **官方 Skydive 不可用**，仅作架构参考；Freefall/DeskDive 自带模型也不是 UNO 视觉方案，DeepSeek 只是它们可调用的 Planner 之一。

## 7. 证据与待验证清单

- [已证实] DeepSeek `deepseek-flash` vision 支持、`deepseek-v4-pro` 不支持、1024 tokens/图与 1300×1300 预算、thinking 默认开启、价格表（官方文档，2026-12-18）。
- [已证实] GameScaling 模型规模/权重/输入输出/无官方量化/无训练代码（GitHub/HF/论文）；8/9B 及以上不可能进 8GB。
- [已证实] VLX/Dexter 的公开模型卡与 DeskDive 公开测试条件（RTX 4090 等，不能直接当 5060 Laptop 8GB 数据）。
- [待实测/需批准] DeepSeek Flash 在 43 张 UNO（1706×960）截图上的 Top card/颜色/手牌/关键手牌/动作准确率与延迟；API 是否接受原图 `original`/`auto` 及实际 token 用量；关 thinking 后 TTFT/完整响应/首有效动作。
- [待实测] 本地候选（Qwen3-VL-2B/VLX/Dexter/Holo）在 RTX 5060 Laptop 8GB 上单模型显存、延迟和 UNO 任务有效度；模型下载/安装需另行审批。
- [待实测] 多轮长历史下 DeepSeek 上下文 token 增长、超时、速率限制和成本；是否启用 prompt caching 及命中率。
- [待实测] GameScaling 0.8B-S3 在自定义 UNO 截图的输出是否可解析，仅作可行性探针；不预期能直接使用。
