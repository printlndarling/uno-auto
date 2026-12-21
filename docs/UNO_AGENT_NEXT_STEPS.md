# UNO Agent 下一步行动、最小实验与审批清单（2026-12-18）

> 本轮到此为止：只新建五份 `docs/UNO_AGENT_*.md`，未修改现有代码/协议 v1.50/人工标注/历史实验/runs，未下载模型或安装软件，未启动/操作游戏，未调用付费 API，未外发任何截图或项目数据。以下所有“执行”步骤都是**待用户明确批准后的计划**。  
> 证据标签：**[源码/官方]** 已由公开源码或官方文档证实；**[公开数据]** 公开测试/论文/报道；**[历史本机]** 本项目既往实测；**[推断]** 合理推论；**[待实测]** 必须本机/经授权实测。

## 1. 最终 10 问明确回答

### Q1. Freefall 和 DeskDive 哪个更适合 UNO？依据是什么？

**选 Freefall 作为参考/候选集成框架，DeskDive 作为低延迟本地执行/MCP 备选；但两者都不能直接用，优先借用设计而不是先集成完整框架。** 依据 [源码/官方/待实测]：

- Freefall 的 Linux 客户端源码支持 X11 与 **Wayland ScreenCast portal + PipeWire**，适合本机 GNOME Shell 50.1 Wayland（Waydroid 窗口能否被捕获仍需实测）；DeskDive 原生 Wayland 只支持 wlroots(`grim`)/KDE，**无 GNOME/portal 实现且无 Wayland 输入注入**，本机原生 Wayland 基本不可用 [源码]。
- Freefall 的 DeepSeek planner 路径是真实 `image_url` data URL（默认 1280px/JPEG q70，API 侧自动缩放）且 `thinking disabled`；DeskDive 的 DeepSeek 图像处理器强制 **512px + `detail:low` + JPEG q85**，对 1706×960 UNO 小牌面文字风险更高；DeskDive 配置示例仍使用官方当前未列出的 `deepseek-chat` [源码/官方]。
- Freefall 有逐行动作流式解析/执行、独立 Decision Model 接口和更贴合 SkyDive “边生成边执行”的机制；DeskDive 是串行单 Update 的 turn-based 循环，优势在极低 X11 采集延迟和 MCP/本地 workers，而不是持续 VLM [源码/公开数据]。
- 但 Freefall 原生命令是桌面 `click/move/...`，无 UNO `P/D/N`；接入需自己写协议适配/执行器，且当前不能自动操作游戏。Waydroid 内部 `screencap` 是更贴近现有 GT 的候选采集通道。

### Q2. 它们是否真正是 SkyDive 式“持续视觉交互”，还是桌面控制 + 普通多轮 LLM？

**两者都是“桌面控制 + 多轮（或流式单次请求）LLM”，不是 OpenAI Skydive 那种持续视频+音频进单次会话的实时模型。** [源码/官方]

- Freefall：后台 4 FPS 轮询 + ChangeGate 维持 8 帧 ring 是**本地持续采集**，但默认 Planner 每轮只送最新 1 帧（`frames_per_turn=1`），历史截图不进入普通多轮上下文；其**输出**是逐行流式并在模型继续生成时执行命令（这部分是真流式动作）。只有 Gemini Live/OpenAI Realtime preview 路径才是持续双向流，DeepSeek 不是。
- DeskDive：云端模型是 turn-based 请求（每次一张最新截图；新图到达时裁剪旧图只留文本历史），执行是串行 Update；只有 Gemini Live 是持续 WebSocket（周期性音频+截图），路径不是 DeepSeek。
- 官方 Skydive（闭源）是单次持续整屏 live video+麦克风音频流、边听边说边执行、针对实时推理栈优化（具体协议/FPS 未公开）；开源替代只近似其中部分特性，不能把“支持 DeepSeek”说成 Skydive 同款实时视觉。

### Q3. DeepSeek 能否当 Planner？需要什么接口？

**能，且是目前最值得先验证的云端视觉/文本 Planner；需要 OpenAI-compatible Chat Completions（或官方 Responses/Anthropic 接口）、API Key、明确授权，并设置 `thinking: {"type":"disabled"}` 以降低延迟。** [官方/源码/待实测]

- 视觉 Planner 用 **`deepseek-flash`**（DeepSeek-V4.1-Flash-1214，官方文档 2026-12-18 支持 vision），请求 `content` 中 `image_url` 可为 base64 data URL（JPEG/PNG/WebP/GIF）或公网 URL；图像支持 `detail` `low/high/original/auto`，每图最多 1024 tokens、自动缩放到约 1300×1300 预算 [官方]。
- 纯文本 Planner 可用 `deepseek-flash`（关 thinking）或 `deepseek-v4-pro`；**`deepseek-v4-pro` 不支持图像**，不能直接看截图；`deepseek-chat` 已不在当前官方模型表，不要使用旧配置 [官方]。
- **不是** Skydive 式持续音视频实时 API；没有公开的 Realtime 视频接口。DeepSeek 作为文本兼容接口并不自动具备多模态，必须选 `deepseek-flash` 并实际发送图像内容。
- 接入前提：用户提供 API Key（不要由我申请账号/Key）、批准付费上限、批准上传 43 张截图/后续多轮测试数据到 DeepSeek；当前禁止调用，批准后才用独立评测脚本。

### Q4. 是否需要单独的视觉模型？

**若先用 DeepSeek Flash 直接看 UNO 截图（模式 A/B1），不需要单独的本地视觉模型；若走隐私本地化、低延迟混合或 DeepSeek 视觉识别不够时，才需要单独的本地视觉/Decision 模型，而目前没有已被证明可靠的本地视觉模型。** [官方/推断/待实测]

- DeepSeek Flash 直接多模态可先验证“强云端 VLM 能否跨过本地 4B 的 OCR 瓶颈”，且不占本机 8GB 显存。
- 已有 Qwen3-VL-4B 失败（动作 tuned 72.2% < 75% 基线；Top card 19.4%、关键手牌 2.5%）；Qwen3-VL-2B 预计更弱，不适合做主状态提取；VLX-Decide-2B 只适合受约束二元/选择 gate，不是完整牌面 OCR；Dexter/Holo 仅指针/grounding（R4），不能替代 R1 视觉状态识别 [历史本机/源码/推断]。
- 纯文本 Planner（B2）必须有可靠的视觉状态来源（本地 VLM/专用 OCR/规则），否则无法落地；当前 4B 证明视觉是瓶颈。

### Q5. GameScaling 是否值得实际部署测试？

**当前不值得优先实际部署测试；建议暂缓。** 仅在未来主要路线失败且用户明确愿意投入适配/微调时，才考虑 0.8B-S3 的离线可行性探针 [官网/源码/推断/待实测]：

- 8GB：0.8B bf16 权重约 2.2GB 理论可试但 vLLM 运行时/视觉+8 图输入需停掉现有 llama-server 并实测；2B 5.4GB 权重非常紧/高风险；9B/27B 无官方量化，完全不可行。
- 适配：输出是 200ms 鼠标相对位移+键盘 token，不是 UNO `P/D/N` 语义动作或绝对坐标；无牌面 OCR/规则理解；官方无训练代码与完整训练数据（80 游戏 1600h 未发布），在自定义 UNO 上成功概率低；不能从 Minecraft 结果推断 UNO [源码/官方]。
- 延迟宣称（0.13–0.69 s/step）缺硬件/口径细节，不能直接外推到本机 8GB UNO 端到端 [公开数据/待实测]。

### Q6. 8GB 显存是否足够？

**分路线：当前 Qwen3-VL-4B Q4 可跑但识别不达标；DeepSeek 云端不依赖本地显存；本地候选里 Q4 2B / 0.8B 级可能够，2B BF16/VLX/GameScaling-2B 很紧需实测，9B/27B/35B MoE 不可行。** [本机检查/源码/推断/待实测]

- 本机实测 RTX 5060 Laptop 8151 MiB；当前 `llama-server` 已占 4508 MiB，空闲约 3.4GB；若测试其他本地模型必须停现有服务（需用户批准），且一次只跑一个模型；系统内存 14GiB（可用约 7.1GiB）也偏紧。
- DeepSeek Flash 是网络 API，本机不占模型显存（但 Freefall/DeskDive 可执行器/采集客户端占用很低；VLX/Dexter workers 占显存）。
- 本地：Qwen3-VL-2B Q4/量化版、Holo-0.8B、Dexter-0.8B、GameScaling-0.8B 理论上 8GB 可容纳（各自运行时/上下文需实测）；VLX-Decide 2.21B BF16 约4.4GB、DeskDive 4090 实测 peak 5.7GB，在 8GB 上高风险；GameScaling-2B 5.4GB BF16 很紧；无官方量化的 9B+ 不行 [公开数据/源码/推断]。
- 若同时要跑本地视觉模型+本地 planner（如 2B VLX + 文本 LLM），8GB 几乎肯定不够，应采用“一个本地模型 + 云端 Planner/或本地规则”的分时/分工方式。

### Q7. 哪种架构最有希望满足 UNO 回合倒计时？

**方案 C：混合事件驱动实时 Agent（持续采集/变化门控 + 本地快速 gate/状态 + 规则引擎优先 + 按需调用 DeepSeek + 协议/状态版本校验）最有希望；不应走 30FPS 视频推理或纯云逐步慢循环。** [设计推断/待实测]

- 真实回合倒计时秒数尚未从数据测得（现有 `countdown_s` 是总剩余时间），因此“满足”以冻结 P95 ≤ 2,500 ms 作为候选 SLA，并需后续实测真实计时圈后才能下最终结论。
- 方案 C 将常见清晰回合交给本地规则/轻量 gate，只有模糊/策略/复杂事件按需调用 DeepSeek Flash，减少网络往返与状态过期；首有效动作可流式解析提前，版本绑定防止旧动作误点；同时能降级 N/等待，避免盲点。
- 方案 B1（DeepSeek 直接多模态）是第一步必须测的**能力验证前置**：如果 B1 视觉都看不对，混合架构无可靠视觉输入；若 B1 方案够准，可先用较简单的 B1 做 43 图与回放验证，再引入本地 gate/规则演进为 C。方案 A 不作为主路线。

### Q8. 下一步最小可行实验是什么？

**第一步（最小、可判定）：在获得用户明确批准后，用 DeepSeek `deepseek-flash`（vision，thinking disabled）对 43 张原始 UNO 截图做一次只读离线配对评测**（不改 GT/协议/历史；独立新 run；复用严格 `protocol.py`/`report.py` 口径；记录 TTFT/首有效动作/完整响应/成本/usage/错误；先固定 Prompt 不调参，必要时小范围消融 `detail`/图像尺寸）[设计/待批准]。

- 具体工作：新写独立评测脚本（不修改现有业务代码/历史脚本），输入 43 张原 PNG 或实验性 JPEG（记录与原图差异）、人工规则与 v1.50 协议 Prompt（可包含状态探针请求，单次或两次请求分开统计）；调用官方 API 流式 `chat/completions`（`model=deepseek-flash`, `thinking={"type":"disabled"}`, `detail` 按配置）；输出预测+GT 对比+延迟/费用+错误样本。**不上传任何非项目文件；不外发到除 DeepSeek 官方 API 之外的服务；不改任何现有文件。**
- 成功判据（预先固定，探索性）：①动作准确率显著高于 75.0% N 多数类基线，且 D recall>0、P recall 有实质提升；②Top card/有效颜色/手牌张数/关键手牌探针相对 4B tuned 有显著提升（具体是否达到冻结规范门槛按 PROJECT_SPEC 不放松）；③协议合规 100% 或报告解析失败；④离线首有效动作 P95 与完整响应延迟可接受（对照 2500ms 候选 SLA，记录真实数字）；⑤成本在批准预算内。若失败，分析错误类别，不继续盲目大量 Prompt 调参；若成功，进入多轮回放测试并考虑轻量 B1/C 原型。
- 时间/费用估算：脚本准备+审批后单次运行约 0.5–1 个工作日；43 图×1–3 次约 43–129 次调用，按官方价（非 thinking Flash，2.5k input+30 output 约 $0.000786/次 peak）约 **$0.03–$0.11（估算，以实际 usage 为准）**；加上多轮回放几百次也通常在数美元以内。**必须由用户先批准 API Key、付费预算、截图外发。**

### Q9. 可复用现有项目的哪些部分？

- **数据与 GT**：43 张 `data/screenshots/game/uno_duo_g01..g43.png` 与 43 条人工标注（严格只读；不得改 GT/不得用模型输出当真值）。
- **代码模块**：`phase1/protocol.py`（v1.50 严格解析/硬围栏/降级 N）、`phase1/imageops.py`、`phase1/annotations.py`、`phase1/report.py`（严格指标/探针/报告）、`phase1/benchmark.py`、`phase1/client.py`、`phase1/analysis.py`、`phase1/prompt.py`、`phase1/tuned_prompts.py`（仅作历史对照，停止继续调 4B）、`config/phase1.toml`、`scripts/` 现有审计/报告脚本、现有测试用例和 `runs/` 历史（只读）。
- **采集/环境知识**：`docs/ENVIRONMENT.md` 与历史 Waydroid `screencap` 命令；现有评测/审计经验（严格口径、partial 排除、N 75% 基线、协议 100%）。
- **不能直接复用现有不存在的部分**：当前项目无可复用的自动桌面输入/执行器（也不得在授权前新增真实输入）；Freefall/DeskDive 是外部候选参考，不是项目现有模块。

### Q10. 哪些路线暂缓？

1. **官方 OpenAI Skydive 部署/接入**：闭源 macOS 26+、无开发者 API/SDK/第三方模型接入、需订阅；仅作架构参考，无法离线评测或用于 Linux/Waydroid [官方]。
2. **本地 Qwen3-VL-4B 继续 Prompt 迭代**：已按 E-20261218-04 停止；tuned 仍低于 N 基线、探针/坐标差。
3. **GameScaling 2B/9B/27B 及 GameDojo-4B**：8GB 不够/很紧、无量化、无 UNO 语义/适配成本高；0.8B 也暂缓，只在主路线失败且另获批准时做离线探针 [源码/推断]。
4. **NitroGen / Gamer / Holo-3.1 / Dexter / VLX 全面部署**：NitroGen 手柄/Windows/非商用；Gamer Streaming-vLLM 未发布且 35B MoE 不适用；Holo/Dexter 仅 R4 pointer/grounding，VLX 仅 R3 Decision；均待主路线明确后按需申请下载/实测，不先铺开 [源码/官方]。
5. **完整 Freefall/DeskDive 集成 + 桌面自动执行**：先验证 DeepSeek 视觉精度与回放；若 B1 不足，完整框架不会修复视觉；且当前禁止自动点击/出牌/现实游戏操作。DeskDive 的 GNOME Wayland 不兼容/512 low 使其暂缓；Freefall 只在需要时做薄适配/采集验证 [源码/推断]。
6. **任何真实游戏输入闭环（Phase 2/3 自动点击/出牌/UNO/挂机）**：当前明确禁止，须用户另行授权且规范门槛/安全审计通过；本轮不启动游戏、不自动操作。

## 2. 推荐执行顺序（最小实验路线图）

> 以下每一步都是**待批准**的提案，不是已执行。

| 顺序 | 步骤/运行内容 | 下载/安装/运行 | 数据外发/费用 | 预计时间 | 成功判据/后续分支 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 0（已完成） | 只读源码/官方文档/环境/基线审阅 | 无；仅只读命令/网页查阅 | 无 | 已完成 | 五份报告 + 证据等级 + 10 问 |
| 1（待批准） | **M1 DeepSeek Flash 43 图离线最小评测**：新独立脚本；固定 Prompt；流式时间戳/usage/探针/严格评分；可选 `detail`/原图 vs JPEG 小消融，先不做大调参 | 需要 `DEEPSEEK_API_KEY`（用户提供；不代注册）；Python 仅用已有环境/标准库+已有 `requests`/httpx（如缺需批准）；不上传代码，仅上传 43 张图到官方 API | **需要用户批准**：图片外发到 DeepSeek 官方 API、付费上限（约 <$1 估）；无其他第三方 | 0.5–1 工作日 | 动作 >75% 基线且 D recall>0、探针改善、协议 100%、延迟/成本记录；若失败→错误审计/停止或转向条件实验；若成功→步骤 2 |
| 2（条件性） | **M1b 状态探针/多轮回放（仍离线）**：在独立回放序列上测 first valid/first complete/e2e-sim、上下文增长、无效动作/超时/状态不一致/100–300 步长跑；必要时 DeepSeek 文本 Planner + 规则引擎或本地候选 | 需新评测代码（经批准）；可能需更多 API 调用 | 需批准外发回放帧/文本状态与预算（仍数十美元内估算）；图片若只传 DeepSeek 官方 | 1–2 工作日 | 回放稳定性/一致性达标 → 进入步骤 4 采集/轻量原型；否则修正状态/架构选择 |
| 3（条件性/可选） | **本地视觉/Decision 候选实测**：先停现有 llama-server（需批准），一次测一个：Qwen3-VL-2B GGUF（若下载源确认）、VLX-Decide-2B、Dexter-0.8B 仅 R4；测显存/延迟/UNO 探针 | **需审批下载权重**（Qwen3-VL-2B Q4 约 GB 级；VLX BF16 约 4.4GB；Dexter/推理栈）与安装依赖；不调用付费 API | 无 API 外发；需磁盘/显存/停机批准 | 1–3 工作日/模型 | 8GB 内稳定 + 作为 gate/R4 有增益才保留；不能替代 R1 则放弃 |
| 4（条件性） | **Freefall Linux 采集薄验证**（若 B1/回放成功且需要实时采集）：下载 release AppImage（体积需先查，未下载）；优先干跑/只读窗口捕获，不启用 Drive 自动点击；测 GNOME Wayland portal 能否捕获 Waydroid 窗口、帧率/延迟/坐标对齐 | **需批准下载** Freefall AppImage 与运行本机客户端；可能需要 PipeWire/portal 权限（系统权限需另确认）；不写入现有代码 | 无外发；若接 DeepSeek 需沿用已批准的 API/数据授权 | 0.5–1 工作日 | 能稳定捕获正确画面且延迟可接受才考虑薄集成；否则继续用 Waydroid `screencap` |
| 5（低优先/暂缓） | **GameScaling 0.8B-S3 离线探针**（非主路线）：下载 2.2GB 权重 + vLLM 0.17.0 环境（依赖/磁盘大，需批准）；仅离线格式/适配探针 | 大额下载/安装、停现有服务/显存占用；需专项批准 | 无 API 外发；磁盘/时间成本高 | 1–3 工作日，成功概率低 | 仅当 1–4 均不满足且用户同意时才做；不期望直接玩 UNO |
| 6（暂不） | 真实游戏执行闭环 / 自动点击 / 出牌 / UNO / 挂机 | 当前禁止；另行授权与规范门槛 | — | — | 必须单独审批与安全设计 |

## 3. 审批清单（需要用户明确回答后才可动）

1. **DeepSeek API**：是否批准我准备/运行 43 图只读评测？由用户提供 `DEEPSEEK_API_KEY`（我不申请账号/Key），确认模型 `deepseek-flash`、thinking disabled、官方端点；确认付费上限（建议先设 **$5 以内**总预算；43 图静态预计 <$1，但以实际为准）。
2. **数据外发**：是否批准将 43 张 UNO 截图上（以及后续多轮回放的截图/文本状态）发送到 DeepSeek 官方 API？是否有需要先脱敏/排除的内容（玩家名、设备信息等）？只允许官方 API，不允许第三方中转。
3. **本地模型下载/安装**（可选后置）：是否允许下载 Qwen3-VL-2B/VLX/Dexter 等权重与依赖？是否允许临时停止现有 `llama-server`（当前占 4508 MiB）以腾出 8GB 显存？
4. **Freefall/DeskDive**（可选后置）：是否允许下载 Linux 客户端并在本机只读干跑？本机 GNOME Wayland portal 权限弹窗需用户在场确认。
5. **权限边界重申**：即使批准 1–2，也仍只做离线/回放评测；**不自动点击、不出牌、不喊 UNO、不操作真实游戏**；真实执行闭环需要另一次明确授权并满足规范门槛。

## 4. 预计成本与资源汇总（均为估算，非账单）

| 项目 | 一次性下载/安装 | 运行费用/显存 | 预计时间 |
| :--- | :--- | :--- | :--- |
| DeepSeek Flash 43 图静态评测 | 无本地大下载（仅脚本，使用已有 Python 环境；若缺 HTTP 包需批准） | API 约 $0.03–$0.11 / 43–129 次（非 thinking 估算）；本机 0GB 显存 | 0.5–1 天（审批后） |
| DeepSeek 多轮回放（几百次） | 同上 | 估算 $1–5 以内，视历史长度/次数；本机无模型显存 | 1–2 天 |
| Qwen3-VL-2B Q4 | 社区 GGUF 约 1–2GB+mmproj（来源需核实，未下载） | 本地电/GPU；需停现有 llama-server；约 2–3GB 显存估 | 1–2 天 |
| VLX-Decide-2B | 权重约 4.4GB + Python/推理依赖（体积待核） | 本地；8GB 很紧（4090 实测 peak 5.7GB），需停现有服务 | 1–3 天 |
| Dexter-0.8B | 权重/代码体积待核 | 本地；4090 实测 3.1GB；仅 pointer | 1–2 天 |
| Freefall Linux 客户端 | AppImage 体积待查（未下载） | 本地 CPU/GPU 低；Wayland portal 权限 | 0.5–1 天 |
| DeskDive | 单二进制约 17.1 MiB Linux 版 | 本地极低；X11 可用性受限，原生 Wayland GNOME 不支持 | 0.5 天（若做 X11 捕获实验；非首选） |
| GameScaling-0.8B-S3 | 权重 2.2GB + vLLM/CUDA 依赖可能数 GB | 8GB 很紧/需停现有服务；无 API 费 | 1–3 天，低优先 |

## 5. 风险与停止条件

- 若 DeepSeek Flash 动作准确率仍低于 75% N 多数类基线，或关键手牌/顶牌识别仍差：**停止把其作为直接视觉 Agent**，先做错误归因（分辨率/图像 token 上限/状态拆分/OCR 辅助/更强模型评估需另议），不做无休止 Prompt 调参。
- 若回放中状态不一致/无效动作率/超时率持续高：不进入真实执行；回到版本绑定、状态机、规则引擎/降级策略。
- 若本地 8GB 模型（VLX/2B）显存溢出或降智：记录并停止该候选，不同时堆叠多个本地模型。
- 若 Freefall/DeskDive 在本机 GNOME Wayland 下无法可靠捕获/坐标不一致：改用现有 Waydroid `screencap` 通道或重新评估，不强行安装/改系统配置。
- 所有真实游戏输入/自动操作依旧禁止，除非用户明确授权且安全/门槛审计通过；本轮到此停止等待指示。
