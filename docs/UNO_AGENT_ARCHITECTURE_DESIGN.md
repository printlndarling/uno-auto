# UNO Agent 可落地架构设计（离线优先，2026-12-18）

> 本文件仅设计，不实现自动化操作、不修改任何现有代码/协议/标注/历史实验。动作协议冻结为 **PROJECT_SPEC v1.50**（`P/UP/PC/UPC/C/D/N`，坐标 0..1000，硬围栏 y≥0.55，非法一律降级 N；见 `phase1/protocol.py`）。所有“执行器”“点击”设计在当前阶段只作为未来需用户明确批准的接口，不得据此启动游戏或注入输入。  
> 证据标签：**[源码]** 现有项目/框架源码；**[官方]** 官方文档；**[推断]** 合理设计推论；**[待实测]** 必须本机验证。

## 0. 设计前提与不可变约束

1. **准确率口径**：动作/状态准确率只与 43 条 `annotated_by="human"` 标注比较；模型输出/预读/自生成标签不作真值；43 张 `data/screenshots/game/uno_duo_g01..g43.png`（1706×960）和 GT 保持不变；动作分母 n=36 complete，partial 7 不用于动作计分；N 多数类基线 75.0%。
2. **当前环境**：GNOME Shell 50.1 Wayland + XWayland `:0`；Waydroid 目标 App `com.netease.yqyn`，内部 `wm size` 1706×960，density 213；RTX 5060 Laptop 8GB，当前 llama-server 占 4.5GB；现有项目没有 GUI/桌面输入代码；历史截图路径为被动 `echo 'screencap -p /data/local/tmp/uno_shot.png' | sudo -n waydroid shell sh` + `sudo -n waydroid shell cat`。**本轮及下一最小实验不操作真实游戏。**
3. **UNO 真实回合倒计时尚未从数据测得**：现有 `countdown_s` 是截图左上角总剩余时间（mm:ss，数据中可见 262 s 等），不是每个玩家头像计时圈剩余秒数；不能编造固定回合时限。沿用 Phase 1 冻结 P95 ≤ 2,500 ms 作为模型服务工程 SLA 候选，并把“实测计时圈时长/颜色状态”列为下一步实测项 [源码/待实测]。
4. **架构目标不是 30 FPS 视频生成动作**：UNO 是回合制离散决策；关键是 (a) 看懂静态局面，(b) 在状态变化/弹窗/选色时快速正确响应，(c) 动作与当前画面版本一致，(d) 合法性与可验证性。Skydive 式连续观察可借鉴为**持续采集 + 稳定帧触发事件循环 + 快速门控**，无需复刻闭源音视频实时模型。

## 1. 公共接口与数据契约

所有架构共享以下逻辑接口（仅设计，未写入代码；尽量与现有 `phase1/protocol.py`、`phase1/annotations.py` 字段兼容）：

### 1.1 Observation（帧事件）

```json
{
  "schema": "uno.observation.v1",
  "observation_id": "mono-seq-integer",
  "captured_at_unix_ms": 1766000000000,
  "ready_at_unix_ms": 1766000000123,
  "source": "waydroid_screencap | desktop_portal | replay_file",
  "width": 1706, "height": 960,
  "jpeg_sha256": "...",
  "changed_pixels_ratio": 0.0,
  "stable_ms": 300,
  "frame_path_or_ref": "in-memory/ring-or-image-ref"
}
```

- 采集器产出的帧进入有界 ring（建议 8–30 帧、仅保留元数据+最近关键帧；不要把每帧都发给云端）。`changed_pixels_ratio` 用于变化门控；`stable_ms` 用于判断动画结束/画面稳定。

### 1.2 GameState（与人工标注字段对齐）

```json
{
  "schema": "uno.state.v1",
  "state_id": "obs-id + revision",
  "observation_id": "...",
  "scene": "normal | animation | draw_result | challenge_prompt | round_end | uno_two_cards | plus2_stack | other | partial",
  "turn_owner": "self | teammate | opponent | unknown",
  "top_card": {"value": "7", "color": "red", "type": "number|skip|reverse|+2|wild|+4"},
  "effective_color": "red|yellow|green|blue|null",
  "hand_count": 5,
  "hand_cards": [{"value":"7","color":"red","playable":true,"slot":0,"bbox":[x,y,w,h]}],
  "key_cards": [{"value":"wild","color":null,"playable":true,"slot":6}],
  "popups": [],
  "countdown_ui": {"total_remaining_s": 262, "turn_ring_color": "yellow|orange|red|unknown", "turn_remaining_s": null},
  "stable": true,
  "confidence": 0.0,
  "evidence_crops": []
}
```

> 仅有 `confidence` 不当作真值；字段准确率按严格口径统计（Top card、有效颜色、倒计时、UI、手牌张数、关键手牌 exact 等沿用已有 `phase1/report.py` 口径）。`turn_remaining_s` 目前无 GT，先记录不用于评分 [待实测]。

### 1.3 ActionProposal（冻结协议动作 + 内部追踪字段）

```json
{
  "schema": "uno.action-proposal.v1",
  "proposal_id": "...",
  "state_id": "...",
  "observation_id": "...",
  "action_line": "P 512 700",
  "source": "local_rules | deepseek_vision | deepseek_planner | game_model_adapter",
  "model": "deepseek-flash-1214 | qwen3-vl-4b | ...",
  "latency_ms": {"ttft": null, "first_valid": null, "complete": null},
  "usage": {"prompt_tokens": null, "completion_tokens": null, "cost_usd": null},
  "reason": "short trace for audit",
  "raw_response_ref": "log-id"
}
```

### 1.4 ValidationResult / ExecutionResult

```json
{
  "schema": "uno.validation.v1",
  "valid_protocol": true,
  "valid_state_binding": true,
  "valid_legality": true,
  "normalized_action": "P 512 700",
  "reasons": [],
  "fallback_action": "N"
}
```

```json
{
  "schema": "uno.execution-result.v1",
  "executed": false,
  "dry_run": true,
  "action_id": "...",
  "screen_changed_expected": true,
  "observed_after_obs_id": null,
  "error": null
}
```

- **状态绑定**：执行前必须核对 `observation_id/state_id` 仍是最新且画面稳定；若帧已更新超过阈值（建议 300–500ms 或新观察事件到达），拒绝或重新规划，绝不盲执行旧动作。动作信封（观测版本绑定）借鉴 DeskDive 的 Observation ID 防旧坐标机制与 Freefall 的安全 gate。
- **合法性两层**：(1) 协议语法/坐标/围栏/硬约束由既有 `phase1/protocol.py::parse_action` 严格校验；(2) 本地规则引擎基于结构化 GameState 校验是否可出、是否轮到己方/队友、弹窗状态（如动画/结算→N，抽牌结果→D 等；规则细节来自 memory 的 UNO Duo UI 规则与人工标注，不新增未确认规则）。
- 动作协议解析必须保持 **非法 → N + parse_note，绝不转 D** 的现有行为 [源码]。

## 2. 方案 A：游戏专用模型直控（GameScaling 类 VLA）

### 2.1 组件与数据流

```
Screen Capture -> Frame -> GameScaling (0.8B/2B, vLLM) -> 200ms Action Chunk (X/Y relative mouse + keys)
 -> Action Adapter -> (需外部状态/合法性校验) -> Execution
```

- 输入：当前帧 + 默认 5 张历史帧（854×480 示例）、system prompt `{GAME_NAME}/{GAME_RULES}/{KEY_BINDINGS}`；输出 `<|action_start|>X Y Z ; g1..g6<|action_end|>`；每块 200ms [源码]。
- 适配 UNO 所需新增组件：
  1. 动作翻译器：将相对鼠标位移千分比映射成 Waydroid 绝对坐标点击/选牌（需要维护指针位置状态；失步会点错）；游戏没有连续移动光标需求时仍是高噪声控制。
  2. 语义层：模型不会输出 `P/D/N`，也没有“抽牌/喊 UNO/选色”语义；需另写分类器或规则包裹，等待/不操作/回合归属都无法从 action chunk 直接得知。
  3. 状态识别器（独立于动作模型）：仍需识别顶牌/颜色/手牌/弹窗，否则无法验证动作合法性，也无法评分。
  4. 微调：若要在 UNO 上可靠输出，需要 UNO 数据+训练代码/流程；官方**未发布训练代码/数据** [源码]。
- 8GB 可行性：仅 0.8B-S3/2B 理论可考虑；无官方量化；vLLM 运行时+视觉编码器+8 图输入在 8GB 上 2B 很紧 [推断/待实测]；17.0+ 其余档位不可行。
- **结论**：不推荐作为第一阶段；只有在 DeepSeek 与本地视觉路线均失败且用户愿意投入微调/适配时才值得 0.8B 级离线探针。若设计成架构，必须包含独立状态源与合法性门，否则不可用于真实游戏。

## 3. 方案 B：Freefall / DeskDive + DeepSeek

两种子形态，共用“桌面/容器采集 → 流式/单帧视觉模型 → 协议适配 → 校验 → 执行”的思想；差别是 DeepSeek 是看图 Planner 还是纯文本 Planner。

### 3.1 方案 B1：DeepSeek 直接多模态（Freefall 式流式单帧）

```
Capture (Waydroid screencap 或 Freefall/DeskDive 屏幕采集)
 -> Frame + UNO prompt/rules/context
 -> DeepSeek deepseek-flash Chat Completions (stream=true, thinking disabled, image_url base64)
 -> Response text (UNO protocol line)
 -> parse_action()/protocol validator + state-binding + optional second-pass consistency check
 -> Action executor (future; 当前仅 dry-run/离线评测)
 -> Next capture/feedback -> context update
```

- **Freefall 集成方式（推荐参考方式，而非直接改命令语法）** [源码/推断]：
  - 用 Freefall 的 provider/loop 模式：SSE 流式请求、逐行解析、首行通过协议校验后即可视为 first valid action；`max_tokens`/timeout/turn 上限；决策门可调远程 Decisions 或本地小模型。
  - **不能直接使用 Freefall 原生桌面命令执行器**：其命令为 `click/move/type/...`，没有 UNO `P/D/N`；需要 fork 或外置 adapter 把输出重映射，且执行层安全 gate 面向桌面动作。更好的最小实现是单独的 Python/GUI 适配层，保留现有 `protocol.py`，把 Freefall 当实现参考/对照（相同 prompt/图像尺寸/流式设置）。
  - 采集层优选 **Waydroid 内部 `screencap`**（与训练/标注一致的 1706×960 无边框图，坐标映射直接到 v1.50 画布）；Freefall/DeskDive 桌面捕获可作为备选，但需验证窗口边框/缩放/坐标与 GT 一致性 [待实测]。Freefall Linux Wayland portal 对 GNOME 更有希望；DeskDive 原生 Wayland 在 GNOME 不可用 [源码]。
- 传输给 DeepSeek 的真实内容：JPEG/PNG base64（`detail` 建议 `original`/`high`，待实测 token 上限），文本包含 UNO Duo 规则、v1.50 输出格式、当前回合/历史摘要、需要输出的状态探针（可用 tuned 探针拆分或者单次输出 JSON+动作，需评测一致性）。**每轮只发当前图 + 少量文本历史**；不把旧图无限重传；无持续视频。
- 优点：实现最快，复用现有协议/评测/43 图；云端视觉能力可能跨过本地 4B 的 OCR 瓶颈；首 token 与首有效动作可直接测量；无需本地 GPU。
- 缺点/风险：图片外发+付费需批准；1024 tokens/图 可能限制小牌 OCR；DeepSeek 完整响应/延迟网络依赖；无状态 grounding 时 Planner 可能“嘴上说对状态、动作选错”，必须同时测动作准确率与状态一致性；thinking 默认开启需显式禁用；不能假定 `deepseek-chat` 可用。
- 评估：与现有 43 图评测完全同口径（动作 n=36，严格探针），并新增 TTFT/first valid/complete/end-to-end（离线只含请求到首有效响应，不含真执行）/状态不一致概率。

### 3.2 方案 B2：本地视觉 → 结构化状态 → DeepSeek 文本 Planner（含 Freefall Decision 思路）

```
Capture -> Frame -> Local Vision/State Extractor (VLM/OCR/小模型) -> GameState JSON
 -> Local legality/rules engine (确定性)
 -> [if needed] DeepSeek text Planner (deepseek-v4-pro or deepseek-flash thinking disabled,
      input=GameState + history summary + legal candidates, NO image, output=Action line)
 -> parse_action()/legality validator -> Executor -> feedback
```

- 对应 Freefall/DeskDive 的 Planner-Decision 分层：本地视觉做受约束抽取，文本 Planner 只做策略选择；Freefall `Decision Model` 可承担快速 predicate/choice（例如是否己方回合/是否稳定），但需扩展 UNO 问题集且本地默认 heuristic 不看图 [源码]。
- 本地视觉候选：当前无已证实达标模型；Qwen3-VL-4B 失败，Qwen3-VL-2B 预期更弱；VLX-Decide-2B 只适合受约束二元/选择，不适合整局 OCR；若没有可靠本地视觉，本方案暂不可落地 [推断/待实测]。
- 隐私/成本：可不上传图片，只上传结构化状态文本（仍需用户确认外发范围）；Planner token 少，几乎无图像费用/延迟低；受本地视觉准确率与显存限制。
- 优点：Planner 可替换（DeepSeek/本地 Qwen3 文本模型）；确定性规则引擎可承担大量常规回合；状态/动作可审计。
- 缺点：本地视觉是硬瓶颈；模型间错误传播；需要从零建立结构化状态 schema 与严格探针。

## 4. 方案 C：混合式实时 Agent（推荐目标架构，事件驱动 + 按需云端）

借鉴 Skydive 的“持续观察 + 流式动作 + 快速反馈”思想，但不做昂贵连续视频推理：

```
[持续采集器] --frames(ring, 4-10fps, change-gated)--> [快速门控/稳定性]
   |                                                     |
   | (stable keyframe)                                   v
   +--------------> [本地快速 Decision/State Loader]  (可选: VLX-Decide-2B / Qwen3-VL-2B / CV diff
                                                       + 规则/弹窗检测; 仅回答 gate/状态问题)
                                                         |
                                                         v
                                              [状态器 GameState + revision]
                                                         |
                                      +------------------+------------------+
                                      | 本地确定性规则引擎（优先）          |
                                      | 场景/弹窗/合法动作/唯一最佳动作      |
                                      +------------------+------------------+
                                                         | 不确定/策略分支才调用
                                                         v
                                      [按需视觉/Planner：DeepSeek Flash 图像或文本]
                                                         |
                                                         v
                                      [协议校验 + 合法性校验 + 状态版本绑定]
                                                         |
                                                         v
                                      [执行器（未来获批后）] -> [前后帧变化确认]
                                                         |
                                                         +--> 反馈/重试/超时兜底 N
```

- **关键机制**：
  1. **持续采集环但非持续模型输入**：后台采集/变化门控（可参考 Freefall 4 FPS/ChangeGate，按需调整），只在画面稳定或事件（回合切换、弹窗出现、手牌变化、计时圈颜色进入橙/红）时生成新 `observation_id`。
  2. **快速门控（不产生操作）**：本地小模型/规则判断 `scene/turn_owner/popup/stable`；若图像不清或正在动画，直接本地输出 `N`（或安全等待），避免每帧调用云端/浪费预算；仅在预算内调用。
  3. **规则引擎优先**：当状态结构化且唯一合法动作明确时直接生成 v1.50 动作（零云端额外延迟）；选牌坐标由状态中 bbox/槽位映射到协议坐标并校验围栏。
  4. **按需调用 DeepSeek**：仅当（a）状态抽取需云端视觉且本地不可靠，或（b）存在多个合法动作需策略选择/复杂弹窗（+4 质疑、UNO 等），才调用 `deepseek-flash`（图文）或文本 Planner；限制 `max_tokens`、关 thinking、带超时；失败退化为安全 `N`/等待，不盲点。
  5. **异步规划版本绑定**：Planner 请求携带 `state_id/observation_id`；返回时若画面已变/新事件产生，丢弃过期方案并重评估（参考 DeskDive stale observation 防旧坐标）；
  6. **反馈闭环**：执行后短间隔重拍，对比预期画面变化；不一致概率记录为状态不一致事件；必要时重新识别，不连续重复同一无效动作（防循环）。
  7. **上下文管理**：固定容量帧环 + 结构化状态版本日志；只保留最近 K 个事件/状态（如 5–10）和短摘要，过期截图不反复上传；长局压缩为关键事件（回合、抽牌、弹窗、结果）+ 当前手牌/顶牌。避免多轮历史无限增长（Freefall/DeskDive 均存在历史截断但文本累积限制 [源码]）。
- **DeepSeek 角色**：按需视觉/状态核验与策略规划；非持续视频流；若走文本 Planner 模式则只接收结构化状态（隐私/成本更可控）。
- **8GB 可行性**：采集/规则/解析纯 CPU；本地快速模型可选（VLX-Decide 2B 实测峰值 5.7GB@4090，需停现有服务并实测本机 8GB，或 Qwen3-VL-2B Q4 更轻）；DeepSeek 云端不占显存；若本地模型始终不可靠，可先只用“采集+规则+DeepSeek 按需”轻混合版（无需本地 GPU 新模型）。
- **延迟预算（目标，非已测）**：帧采集/门控 本地；本地稳定门控 50–300ms（待实测）；DeepSeek TTFT 约 1–2s 量级（公开 n=5 仅参考）+ 生成 10–50 token；首有效动作目标 P95 ≤2.5s（沿用 Phase 1 SLA，是否满足真实 UNO 计时圈需实测）；规则路径可 <100ms（一旦状态得出）。**真实回合倒计时未测量，不能声称已满足。**
- **优点**：最有可能平衡实时性/准确率/成本；避免 30FPS 视频推理；可审计/可降级；尊重现有协议与人工 GT；可先不依赖完整 Freefall/DeskDive。
- **缺点**：组件最多，需要维护状态机/版本一致性；本地快速模型的 UNO 能力尚未验证；DeepSeek 视觉模式仍受 1024 tokens/图与网络延迟影响。

## 5. 四个方案对比

| 维度 | A 游戏模型直控 | B1 DeepSeek 直接视觉（Freefall 模式参考） | B2 本地视觉 + DeepSeek 文本 | C 混合实时 Agent（推荐） |
| :--- | :--- | :--- | :--- | :--- |
| UNO 语义动作 | 需大量适配/微调；不原生支持 | 提示词+协议解析可直接测 | Planner 输出协议，需状态器 | 规则/Planner 输出协议 |
| 视觉识别 | 非职责；需外接 | 依赖 DeepSeek Flash 实测 | 依赖本地视觉（当前无可靠候选） | 本地快速 gate + DeepSeek 按需，可渐进 |
| 延迟 | 模型快但需端到端/显存实测，动作转换不确定 | 云端 TTFT ~1-3s 量级待测；流式首行可提前 | 本地 VLM 延迟 + 文本 LLM 低延迟 | 最快路径本地规则；复杂路径云端 |
| 8GB 显存 | 仅 0.8B/2B 理论，2B 紧 | 不占本地显存 | 需本地视觉模型，当前 4B 已失败 | 可零新增本地模型起步，后续可选小模型 |
| 数据外发/费用 | 无 API 费用，下载权重需批准 | 上传 43 图+付费，需批准 | 若文本状态外发需确认；本地无图外发 | 同 B1 但调用更少 |
| 实现工作量 | 很高（适配+微调） | 低-中（新评测脚本+协议 prompt） | 中-高（状态器/本地模型） | 中-高（采集/门控/状态机/Planner/校验） |
| 风险 | 不能玩 UNO 的概率高 | 1024 token 图瓶颈/网络/状态一致性 | 本地视觉错误传播 | 组件复杂/版本并发；需分阶段 |
| 推荐 | 暂缓 | **第一步验证** | 条件性备选 | **目标架构** |

## 6. 复用现有项目与新增组件清单

### 可复用（只读，不改动）
- `data/screenshots/game/uno_duo_g01..g43.png` 与 43 条人工标注（GT 冻结；sha256 `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`）。
- `phase1/protocol.py`：`Action`、`parse_action`、`clean_first_line`、`in_fence`、`map_to_crop`、`map_to_screen`；v1.50 严格解析与降级规则。
- `phase1/imageops.py`：缩放/补边/overlay（留给图像预处理与探针复核）。
- `phase1/annotations.py`、`phase1/report.py`：标注校验/状态/bucket、动作/探针指标/Markdown 报告。
- `phase1/benchmark.py`、`phase1/client.py`、`phase1/prompt.py`、`phase1/tuned_prompts.py`（历史 tuned Prompt 可作对照，不再调参）、`phase1/analysis.py`。
- `scripts/` 现有 audit/report/smoke/sample_resources；`tests/test_annotation_workflow.py`、`tests/test_prompt_experiment.py`。
- 历史采集命令与只读环境文档；**没有现成的自动截图/GUI 执行模块**，需新写（未来）。

### 未来需要新增/审批的组件
1. 新评测脚本（单独运行目录，不覆盖历史 runs）：支持 DeepSeek Flash 43 图静态评测、流式时间戳记录、严格探针、成本统计（需 API 审批）。
2. 视频/多轮回放测试器：用 43 张图组成受控回放帧序列/模拟状态转换，不启动真实游戏；测多轮状态一致性/延迟/超时/上下文增长。
3. 采集适配器：先复用 Waydroid `screencap` 被动截图接口（本轮不运行）；桌面 portal 捕获作为可选备选。
4. 本地规则/合法性状态机与版本绑定（基于已确认 UI 规则与人工标注；规则改动需审计）。
5. 执行器（仅在后续用户明确批准 + Phase 门槛通过后；“当前不做自动点击/出牌/UNO”）；Waydroid 内部输入 vs 桌面 XTest/RemoteDesktop 需另行验证与权限评估。
6. 本地小模型 Decision/grounder（若采用，下载权重/安装依赖/占用显存需先批准）。

## 7. 未验证假设与待本机实测

- DeepSeek Flash 对 1706×960 UNO 截图的牌面 OCR（Top card、手牌、关键牌）准确率是否跨过 4B 阈值；`original`/`auto`/高分辨率下实际 token 用量和有效信息 [待实测/需批准上传]。
- Freefall 的 Wayland portal 在 GNOME 50.1 能否抓 Waydroid 窗口；DeskDive XWayland 捕获是否覆盖 Waydroid 原生窗口；两者在本机采集延迟 [待实测]。
- Waydroid 内部 `screencap` 端到端延迟（触发→可读 PNG）、与桌面截图坐标对应 [待实测；需只读采集批准]。
- UNO 2v2 真正每回合倒计时圈秒数/颜色阈值；现有 `countdown_s` 是总时长不是回合圈 [待实测]。
- 本地 2B/0.8B 模型在 8GB 上的实际显存、延迟与 UNO 有效度；VLX-Decide 5.7GB@4090 不能直接推 8GB 可跑 [待实测]。
- 多轮长时稳定性/超时/无效动作/状态不一致率（43 静态图不能证明实时交互）[待实测]。
- 执行器安全性：坐标映射、Waydroid 输入注入权限、防连点/竞态、崩溃恢复；不得在未授权时实现真实游戏输入 [待批准]。

## 8. 与官方 Skydive 的关系

本设计借鉴 Skydive 公开确认的“持续观察、流式响应、快速动作、动作期间仍接收反馈”的**交互原则**，但在 UNO 项目落地为：持续采集 ring + 稳定/事件门控 + 单帧/按需 VLM + 逐行协议流式解析 + 版本绑定 + 确定性规则优先。这避免了：(1) OpenAI Skydive 仅 macOS 闭源、无 API；(2) 每轮都传视频/多帧导致带宽/成本/延迟爆炸；(3) 开源框架把“4FPS 本地抓屏”误当作“模型实时看视频”的宣传偏差。
