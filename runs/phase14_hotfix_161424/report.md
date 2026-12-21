# Phase 14 定向修复报告（真机 3 局验收问题）

- 基线日志：`runs/agent_auto_20261220_161424/`（2 胜 1 负；真机已验收的 `wild4_illegal_bluff_penalty`、`UPC/G`、`PENALTY_COUNT_GUARD`、`30s–45s` 平滑权重与 `WIN -> 回房 -> 重开` 闭环均未回退）
- 本轮红线自查：未修改冻结 `data/annotations/annotations.jsonl`、原始 43 张截图、协议 v1.50、历史 `runs/` 与既有报告；未启动游戏、未发送真机 `adb input tap`、未调用外部付费 API；未新增重型全图检测。
- 冻结标注 SHA256（前后一致）：`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`

## 0. 结果速览

| 项目 | 结果 |
|---|---|
| 全仓 `pytest tests -q` | **362 passed in 82.27s**（含新增 6 项 Phase14 测试） |
| 新增回归测试 | `tests/test_phase14_hotfix_161424.py` |
| 离线评测 | `runs/phase14_hotfix_161424/eval_track_a_v31_phase14/` |
| Gold-43 | top `0.6944` / excl `0.6765` / action `0.9722` / key `0.775` / color `1.0` |
| r02 | count `0.9907` / ge7 `0.9756` / aligned_key `0.92` / top `0.747` |
| 语义回归 | 与 Phase13 eval 的 Gold-43 43 行、r02 107 行、summary 逐字段 **0 差异**；相对 Phase9 仅新增诊断字段（`challenge_call` flag / `plus2_penalty_window` / `challenge_evaluation`），无决策/识别语义变化 |
| compute 延迟 | P50/P95/P99 = **68.2 / 82.7 / 91.1 ms**（P95 < 100 ms） |
| with-decode 延迟 | P50/P95/P99 = 105.7 / 120.2 / 129.0 ms |
| VRAM | reserved = **98.0 MB**，max_reserved = 98.0 MB（< 200 MB） |

---

## 1. [P0] 两处 ~11s 静默超时：取证、根因与修复

### 1.1 G2（match_002，16:19:10–16:19:27）`黄禁止` 静默超时

#### 逐帧审计（`runs/agent_auto_20261220_161424/agent_audit.jsonl`）

| frame | 时间 | scene | gate_operable | active_seat | top / eff | floated_count | hand_count | action / reason | 备注 |
|---|---|---|---|---|---|---|---|---|---|
| 663 | 16:19:08 | animation | False | right | unknown / R | 0 | 2 | N / not_self_turn | 动画过渡 |
| 668–670 | 16:19:10–11 | normal | False | right | 万能 / Y | 0 | 2 | N / not_self_turn | 顶牌 `万能(黄)`，未轮到己方 |
| 671 | 16:19:11 | normal | True | right | 万能 / Y | 1 | 2 | **N / hand_card_unparsed_partial_floated** | 己方已可操作，手牌 `[红0, 黄禁止]`，仅 `黄禁止` 上浮 |
| 672–692 | 16:19:11–19 | normal | True | **self** | 万能 / Y | 1 | 2 | **N / hand_card_unparsed_partial_floated** | 持续静默（`plus2_penalty_window=None`、`plus4_penalty_window=False`、`challenge_evaluation=None`、无 pending/blocked） |
| 693–699 | 16:19:20–22 | normal | True/False 抖动 | self | 万能 / Y | 1 | 2 | **N / hand_card_unparsed_partial_floated** 或 not_self_turn | 仍未出牌，直至 ~11s 超时 |
| 700–702 | 16:19:23 | animation | False | self | unknown→黄禁止 / Y | 0 | 1 | N | 游戏代出 `黄禁止`（手牌 2→1） |
| 703–709 | 16:19:24–26 | normal | False | self/top | 黄禁止 / Y | 0 | 1 | N | 超时后已由游戏代出 |

> 审计中 `hand_cards` 未单独落盘，但 `reason=hand_card_unparsed_partial_floated` 来自引擎：partial-unknown 且 `any_raw_floated=True` 且无合法牌。录屏逐帧回放（`/tmp/phase14_frames/g2hi`，30fps）确认 count 3→2 后首帧 raw 预测为过渡重复 `[红0(0.89), 红0(0.69)]`，随后真实 `黄禁止` 置信度仅 **0.38–0.52**。

#### 根因

`TrackAV3Predictor._stabilize_hand_preds`：
1. hand_count 从 3→2 变化时清空稳定器状态；变化后的**第一帧**直接被写入 `stable`。该帧是打牌/飞牌动画过渡帧（重复 `红0`，或 `unknown`），于是 slot1 被永久锁为 `红0` / `unknown`。
2. 之后真实 `黄禁止` 的分类置信度只有 **0.38–0.52 < `hand_label_switch_min_conf=0.55`**。旧逻辑对低置信候选直接 `continue` 丢弃、不累计 streak，因此永远无法切回 `黄禁止`。
3. 若 stable 锁为 `unknown`，引擎得到 `[红0, unknown]`（顶 `万能` 有效色 Y，`红0` 非法、`黄禁止` 因 unknown 被跳过）→ 无合法牌 → 一直返回 `N hand_card_unparsed_partial_floated` 直到 11s 超时由游戏代出。

#### 修复

- 文件：`track_a_v3/pipeline_v3.py::_stabilize_hand_preds`
- 低置信候选不再直接丢弃，而是照常累计连续 streak；低置信切换要求 `hand_label_switch_streak + 1`（默认 4 帧）连续一致才替换 stable。单帧低置信抖动仍会因未达 streak 被拦截（既有 `test_hand_label_stabilizer_blocks_single_frame_raised_card_jitter` 保持通过）；`unknown` 首帧也不会永久锁死后续持续出现的真实标签。

#### 离线回放验证

- 30fps 过渡序列（`g2hi h_0035–h_0042`）：count 3→2 首帧 `[红0,红0]` 后，连续低置信 `黄禁止` 候选在第 4 帧成功替换，slot1 由锁死 `红0` 恢复为 `黄禁止`。
- 真机整段回放（录屏 286–306s @2fps，覆盖 G2 16:19:08–16:19:27）：`t_005` normal / top `万能` / eff `Y`，手牌 `红0(0.79,未上浮)+黄禁止(0.37–0.45,上浮)`；`t_008` 起立即输出 **`UP 黄禁止`**（打出后剩 1 张，协议为 `UP`，即 P + UNO 前缀），不再 `hand_card_unparsed_partial_floated`、不再超时。`t_031` 后手牌 2→1、顶牌变 `黄禁止`，对应超时时间点旧逻辑才由游戏代出。

### 1.2 G3（match_003，16:21:28–16:21:55）`绿5` 静默超时

#### 逐帧审计

| frame | 时间 | scene | gate_operable | active_seat | top / eff | floated_count | hand_count | action / reason | 备注 |
|---|---|---|---|---|---|---|---|---|---|
| 1008–1011 | 16:21:32 | normal | False | right/top | 绿5 / G | 0 | 10 | N / not_self_turn | 对手出绿5 后动画/回合切换 |
| 1012 | 16:21:32 | normal | True | right | 绿3 / G | 6 | 10 | P / tactical_midgame_number | 仍是正常手牌帧，多张浮牌 |
| **1013** | 16:21:32 | **color_select** | True | **self** | **绿5 / G** | **6** | **10** | **C `C R` / color_select_dialog** | `execution=None`（runner 零 tap，因 `color_owned=False`） |
| 1020 | 16:21:35 | color_select | True | self | 绿5 / G | 6 | 10 | C `C R` / color_select_dialog | 与 1013 同状态 |
| 1039 | 16:21:42 | color_select | True | self | 绿5 / G | 6 | 10 | C `C R` / color_select_dialog | 持续 27 帧（~12–15s）零 tap |
| 1040 | 16:21:43 | other | False | self | 绿3 / G | 0 | **9** | N / not_self_turn | 超时后游戏代出 `蓝5`，手牌 10→9 |
| 1041–1042 | 16:21:43 | normal | False | left | 绿5→蓝5 / B | 0 | 9 | N / not_self_turn | 顶牌变成超时代出的 `蓝5` |

#### 根因

- `vision_gate.classify_scene` 的 `color_select` 条件为 wheel ROI `(450,340,800,380)` 四色像素 ≥6000 + `wheel_red_shape_ok` + 非 popup；但 `_COLOR_SELECT_SHAPE_BOX=(580,320,540,400)` 会把**多张上浮手牌的顶部区域**包进来。G3 此时手牌 10 张中 6 张多色上浮，误判 scene=`color_select`。
- 真实 `color_select` 帧（本局 f664/711/712/858/909/910）均为 `top unknown`、`fl=0`、`active_seat` 为其他家；误判帧 1013–1039 则是 **top 绿5/绿3（已知彩色非 wild）、fl=6、hc=10、active_seat=self**、`gate_flags.ring_self=True`。
- 误判后 pipeline 输出 `C R color_select_dialog`；runner `color_action_allowed = (kind != "C") or color_owned`，本轮没有己方 PC/UPC/DRAW_PLAY wild，`color_owned=False`，因此 **零 tap**，一直等到 11s 超时游戏代出 `蓝5`。

#### 修复

- 文件：`track_a_v3/pipeline_v3.py::predict_rgb`
- 将顶牌检测/分类提前到手牌检测判定之前；仅在 runtime modal-cache 模式（`enable_modal_hand_cache=True`，离线评测默认 False，Gold-43/r02 不受影响）下，若 `gate_scene=="color_select"` 且顶牌分类为**已知彩色非 wild**（`top_color in R/Y/G/B` 且 `top_symbol` 已知且非 wild），回退 `gate_scene="normal"`、`modal_scene=False`，`gate_operable=bool(gate_flags["ring_self"])`，并记录 `runtime_flags.false_color_select_reclassified=True`；同时该帧不再因 modal 跳过手牌检测，可正常识别浮牌并出牌。
- 真实 `color_select`（顶牌 unknown/wild）不走该分支；新增测试用伪造 gate + 顶牌 UNKNOWN 确认仍输出 `action_kind="C"`。

#### 离线回放验证

- 单帧 `runs/phase14_hotfix_161424/replay/g3_436_canvas.png`（录屏 `g3_436` 缩放到 1706×960）：修复后 `scene=normal`、`top=绿5`、`eff=G`、`false_color_select_reclassified=True`；10 张手牌正常识别，floated legal `[红5, 黄5, 绿2, 绿4, 蓝5]`，输出 **`P 绿2`**（合法绿/红/黄浮牌），不再输出 `C`。
- 真机整段回放（录屏 433–448s @2fps，对应 16:21:33–16:21:48）：`t_001–t_016` 全部由误判 `color_select` 重分类为 `normal`，稳定输出 **`P 绿2`**（`t_012/013/016` 因 active_seat OCR 抖动为 `N`，非 `C`）；`t_017` 起手牌 10→9、顶牌 `蓝5`，与真机 f1040 游戏超时代出 `蓝5` 完全吻合，证明修复前确实会拖到超时。

---

## 2. [P0] `CHALLENGE_CALL` 质疑后结算冷却（封堵 f869 / f981 抢动作）

- 现场：G3 `f866`（16:20:32）点击 `质疑!`，1s 后 `f869`（16:20:33）在 `质疑!` 绿勾/锤子结算动画期抢发 `P 绿9`；`f979`（16:21:18）点击 `质疑!` 失败后 1s，`f981`（16:21:19）在 `失败!/+6` 动画期抢发 `D 抽牌`。`agent_guard.jsonl` 中 f979 → f981 两次动作间隔仅 ~1.05s。
- 实现：
  - `runtime/waydroid_executor.py`：新增 `ExecutorConfig.post_challenge_guard_ms = 2200.0`；`WaydroidExecutor` 增加 `_post_challenge_until` / `_post_challenge_armed_at` / `_last_observed_scene`。
  - 任何真实 `CHALLENGE_CALL` tap 发出后 arm guard；随后对 `P/UP/PC/UPC/D/DRAW_PLAY` 检查：若 `remaining_ms > 0` **或** 当前场景仍在 `challenge_prompt`/`animation`/空场景，返回 `status="blocked"`, `blocked_reason="post_challenge_guard"`（附 `post_challenge_guard_remaining_ms`），写 `agent_guard.jsonl` blocked 事件；时间窗已到且场景离开后清除 guard 并放行。若质疑成功轮到己方，冷却结束且场景为 normal 即可立刻正常出牌，不会拖成超时。
  - `tools/run_uno_agent_waydroid.py`：`TRANSIENT_REASONS` 增加 `"post_challenge_guard"`（保持 pending、后续帧重试，不把 transient blocked 记为终止/清理 pending）；audit 行新增 `post_challenge_guard` 诊断字段（armed/remaining_ms/scene）。
- 测试：模拟 f869（t+1.05s P 绿9）与 f981（t+1.05s D）均被 `post_challenge_guard` 拦截，剩余 >1000ms，零额外 tap；t+2.21s 仍在 animation 继续拦截；t+2.25s scene normal 后 P 立即执行成功（select+confirm = 3 taps 总计），D 在 t+2.3s 放行。

---

## 3. [P1] `runtime/challenge_policy.py` 贝叶斯质疑策略升级

### 实现

1. **扣除可见牌**：`evaluate_plus4_challenge` 新增 `self_hand_cards`、`teammate_cards`、`visible_cards` 参数（也支持从 belief/snapshot 自动读取），解析已识别己方手牌与队友明牌（含 wild 计入可见总数、wild 不计所问色；`unknown`/不可解析忽略）。`pipeline_v3.py` 在 challenge_prompt 调用时传入 `slots_out` 的已识别 hand label 与 `table_ctx/match_snap.teammate_cards`。
   - 防御 clamp：played total/色数、visible total/色数、remaining_color 均 clamp 到 `[0, 25/108]`；`unseen_total = max(1, 108 - played_total_c - visible_total_c)`；`remaining_color <= unseen_total`；`f` clamp 到 `[0,1]`。即使 OCR 误读产生 120 张可见蓝牌或 total=300 也不会出现负分母或 f>1。
2. **贝叶斯虚张先验折扣**：新增 `DEFAULT_BLUFF_ODDS_RATIO = 0.35`，可配置 `bluff_odds_ratio`：
   - `p_raw = 1 - (1 - f)^n`
   - `p_post = (p_raw * r) / (p_raw * r + (1 - p_raw))`
   - EV 与门槛均使用 `p_post`：`ev_challenge = 6 * (1 - p_post) < 4`，且 `p_post >= CONSERVATIVE_P_MIN`（由 0.42 调整为 **0.38**）。
   - 输出字段同时保留 `p_raw`、`p_post`、`bluff_odds_ratio`、`visible_total`、`visible_queried_color`、`unseen_total`、`remaining_queried_color`、`ev_challenge`；旧字段 `p_success`/`p` 保持为 `p_raw` 以兼容既有接口/测试；`_safe_accept` 与 CHALLENGE_CALL 返回一致字段。
   - `explanation` 同时展示 `p_raw` 与 `p_post`（含可见牌扣除明细与 r）。

### 回放对比（r=0.35，p_min=0.38）

| 场景 | 可见牌（总/所问色） | unseen | f（remaining/unseen） | n | p_raw | p_post | EV_challenge | 新决策 |
|---|---|---|---|---|---|---|---|---|
| G3 f866（right 5 张，R 仅出 1 张） | 13 / 5（己方红1/红5/红Reverse + 队友红0/红8） | 93 | 19/93 = 0.2043 | 5 | **0.6811** | **0.4277** | 3.43 | **CHALLENGE_CALL**（质疑成功，符合现场） |
| G3 f979（right 4 张，G 已出 11 张） | 7 / 0（己方4 + 队友3 均无绿） | 86 | 14/86 = 0.1628 | 4 | **0.5087** | **0.2660** | 4.40 | **接受加牌**（`low_success_probability`，规避 -6） |
| f891 回归（left 4 张，B 已出 2 张） | 6 / 2（pipeline 实测） | 102 | 23/102 = 0.2255 | 4 | **0.6402** | **0.3837** | 3.70 | **CHALLENGE_CALL**（既有 Phase13 测试保持通过） |

> 说明：现场旧审计 f979 为 `f=14/93=0.1505, p_raw=0.4793`（旧版未扣可见牌、无先验折扣）；新版扣可见牌后 f 升至 14/86=0.1628、p_raw=0.5087，但贝叶斯折扣后 p_post=0.2660 < 0.38，正确转为接受加牌。f866 旧审计 `f=0.2264, p_raw=0.723`；新版扣可见牌后 `f=19/93, p_raw=0.6811, p_post=0.4277` 仍高于门槛与 EV 条件，继续质疑。

---

## 4. [P2] G1 `黄0` 误识 `绿0` 与 `wild4_illegal_bluff_penalty` 防误伤

### 4.1 `黄0 -> 绿0` 取证

- 现场 trace（`matches/match_001/decision_trace.jsonl`）：
  - `f123` slot7 label `绿0`，`confidence=0.242`（`color_conf=0.274`, `symbol_conf=0.886`），未上浮，顶 `红5` eff R；
  - `f299` slot3 label `绿0`，`confidence=0.296`（`color_conf=0.335`, `symbol_conf=0.884`），未上浮，顶 `绿7` eff G；`floated_legal_cards=['万能+4','万能+4']`，`红4`/`绿0` 均未上浮；
  - 后续 `f170/f194/f224` 同一张牌被识别为 `黄0`（confidence 0.248–0.315）。
- 裁剪图与 HSV / 分类得分（基于 `frame_000299_rec.png` / `frame_000123_rec.png` 的对应 slot 裁剪）：
  - `f299` slot3（真实黄0）：可见框 `[945,720,217,232]`（宽 217px 的宽/合并框，`hand_slot_crop_box` 取 97px），均值 BGR `[93.5,211.5,219.8]`，HSV H=**19.7**（OpenCV 0–179，约 39° 黄橙，明确不是绿色区间 ~35–60）；分类概率 `Y=0.371, G=0.301, R=0.157`（已在黄/绿边界附近），symbol `0=0.899`；live trace 因采集帧微小差异给出 `G=0.335` 主导。
  - `f123` slot7（真实黄0）：均值 HSV H=**24.8**；分类概率 `Y=0.438, G=0.234`，symbol `0=0.843`；live trace `G=0.274` 主导。
- 结论/建议：根因是**手牌底部未上浮、部分遮挡、宽合并框 + 颜色头在黄/绿边界低置信（Y/G 概率接近）**，不是简单阈值边界问题；若用 HSV 色调做硬边界或重训颜色头，需重新验证 Gold-43 与真机上浮/未上浮全场景（尤其当前 P95 已 82.7ms，避免新增重检测）。按红线要求本轮**未修改任何模型权重/分类逻辑**，仅在报告中记录根因与后续建议：可考虑采集更多底部未上浮黄0 样本做轻量重训，或在 runtime-only 且低置信时加入 HSV 黄/绿校验（需单独 A/B 与 Gold-43 零退化验证后再上线）。

### 4.2 `wild4_illegal_bluff_penalty` 防误伤修复

- 根因：旧实现 `same_color_nonwild` 统计全部同有效色非 wild 手牌，未过滤未上浮误识别。G1 `f299` 顶 `绿7` eff G，手牌 `[万能+4, 万能+4, 红4, 绿0(实为黄0)]`，`绿0` 未上浮却被计入同色牌，导致 `wild4_illegal_bluff_penalty=-350` 与“非法虚张风险”文案；即使本轮选择不受影响（只有万能+4上浮可出），未来 `PC/万能+4` 竞争场景会误伤。
- 修复：`uno_engine/engine.py`
  - `_score_hand_candidate` 的 `same_color_nonwild` 与 `avoid_wild4` 在存在 float 信息（`any(h.is_floated is not None)`）时，只统计 **同色且 `is_floated is True`** 的非 wild 牌；
  - 离线 trace/旧状态 `is_floated is None` 时保持旧统计，确保 Gold-43 / r02 语义零变化；
  - 既有 Phase13 f331 非法虚张罚分与 f765 合法万能+4 行为测试全部通过。
- 验证：新增测试用 f299 状态 + live float 标记（仅万能+4上浮、红4/绿0未上浮）断言 penalty=0、无 risk/rationale/strategy_reason 非法虚张文案；正对照（万能+4与真实绿5均上浮）仍产生负罚分与风险标记。

---

## 5. 变更文件

- `track_a_v3/pipeline_v3.py`：低置信持稳替换 + 误判 `color_select` 重分类 + challenge 传入己方/队友可见牌。
- `runtime/challenge_policy.py`：可见牌扣除、clamp、贝叶斯 `p_post`、EV/门槛、日志文案与字段。
- `runtime/waydroid_executor.py`：`post_challenge_guard_ms` 与执行前后守卫/状态查询/日志。
- `tools/run_uno_agent_waydroid.py`：`post_challenge_guard` 纳入 `TRANSIENT_REASONS` 与 audit 诊断字段。
- `uno_engine/engine.py`：`wild4_illegal_bluff_penalty` / `avoid_wild4` 仅计真正同色且上浮牌。
- `tests/test_phase14_hotfix_161424.py`：6 项 Phase14 回归测试。
- `runs/phase14_hotfix_161424/`：本报告、`eval_track_a_v31_phase14/`、`replay/g3_436_canvas.png`。
