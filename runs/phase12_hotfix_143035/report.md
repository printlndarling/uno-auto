# Phase 12 精准热修报告（live `agent_auto_20261220_143035`，2 胜 1 负）

本轮仅处理 1 个漏喊 UNO 硬 Bug、2 个小漏洞与 1 项保守的 3 分钟限时赛残局压表策略；不改识牌模型、3D 立方体选色、主状态机架构。全程未启动游戏、未发送任何真机 `adb input tap`、未调用外部付费 API。

## 1. [P0] `m003 f902`：2 张 `万能+4` 误计为 3 张 → 漏喊 UNO

### 1.1 现场与检测框审计

`runs/agent_auto_20261220_143035/matches/match_003` 对应 `f902`（`14:36:42`，倒计时 `02:24`）现场：

- `shadow_events.jsonl` 记录 `hand_count=3`、`hand_cards=['万能+4','万能+4','万能+4']`，`floated=3`，因此 engine 以 `PC 480 811 B` 出牌（未带 UNO 前缀）；
- 随后 `06:12` 被对手 `抓到你了！` 罚摸 2 张。

`f902` 三帧手牌框原始明细（绝对坐标 `1706×960`）：

| slot | visible_box `[x,y,w,h]` | clickable_box `[x,y,w,h]` | label | confidence | color_conf | symbol_conf | det_score |
|---|---|---|---|---|---|---|---|
| 0 | `[777,606,84,345]` | `[785,606,68,345]` | 万能+4 | 0.6277 | 0.6922 | 0.9068 | 0.9535 |
| 1 | `[860,600,215,357]` | `[882,600,171,352]` | 万能+4 | 0.3208 | 0.4968 | 0.6458 | 0.6614 |
| 2 | `[861,601,76,356]` | `[869,601,60,351]` | 万能+4 | 0.5621 | 0.5981 | 0.9399 | 0.8055 |

几何重叠 / IoU 审计：

| 框对 | 交集面积(px²) | IoU | inter/小框面积 | inter/大框面积 | 结论 |
|---|---|---|---|---|---|
| slot0 vs slot1 | 345 | 0.0033 | 0.0119 | 0.0045 | 仅 1px 边缘相邻，是两个真实卡面 |
| slot0 vs slot2 | 0 | 0.0000 | 0.0000 | 0.0000 | 不相交 |
| slot1 vs slot2 | 27,056 | 0.3525 | 0.3525 | **1.0000** | **slot2 完全包含在 slot1 内**；同 `x≈860/861`、同 `y≈600/601`、同高 `356≈357`，宽度仅 `76/215=0.3535` |

结论：真实手牌只有左、右 2 张 `万能+4`，slot2 是右侧真实卡内部的窄重复框。

### 1.2 根因

`track_a_v3/pipeline_v3.py::filter_duplicate_hand_boxes` 在分类前做去重，按框高排序后仅当 `gap <= 12` 且 `h <= 0.8 * kh` 才删除重复框。`f902` 中 slot2 与 slot1 高度几乎相同：`356 <= 0.8 * 357 = 285.6` 为假，因此分类前的纯几何过滤无法抑制该嵌套重复框；分类后又没有同类去重，最终手牌数被放大为 3。

### 1.3 修复

在 `track_a_v3/pipeline_v3.py` 新增分类后同类嵌套去重 `dedupe_same_label_nested_hand_slots`，在 `slots_out` / `hand_cards` 构建后、浮起标注前调用：

- 仅处理 **相同且已知 label** 的框；`万能+4` 完全包含/高 IoU 时无条件去重（直击 P0）；
- 其他 label 要求两框置信度均 `>= 0.25`（保护 Gold-43 `g39` 的低置信 `万能` 误标对 `0.123/0.132`）；
- 几何条件：`IoU >= 0.75`，或 `水平重叠 >= 0.75*min(w)`、`垂直重叠 >= 0.70*min(h)`、交集 `>= 0.80*min(area)` 且窄框宽度 `<= 0.75*宽框`；
- 去掉窄框/低置信框，保留完整宽框，重新连续编号 `slot` 并重建 `hand_cards`；命中时记录 `runtime_flags.hand_nested_duplicate_dropped`。

`f902` 原始三框经该函数后稳定保留 slot0（左卡）与 slot1（右卡），删除 slot2。

### 1.4 离线回放验证

`build_predictor("yolo", enable_table_context=True)` 对 `frame_000902_rec.png` 连续 3 次 `reset_stream_state` 回放，结果一致：

- `hand_count == 2`，`hand_cards == ['万能+4', '万能+4']`，`hand_slots == 2`；
- `action_kind == 'UPC'`，`decision.selected_card == '万能+4'`，`color == 'B'`，`flags.uno_prefix == True`；
- `recommendation_display == 'UPC 万能+4 -> B'`，`action_line == 'UPC 481 808 B'`（先点 UNO，再出牌）。

Gold-43 43/43、r02 107/107 离线预测与 Phase 9 零语义差异（`g39` 预测保持原样）。

## 2. [P1] `m003 f947` 接受 `+4` 跳过期误记 `自己 出 绿禁止`

### 2.1 事件流与根因

`m003` 事件流：`f947`（`14:36:59`）左家出 `万能+4`（绿有效，左 2→1 张，记录正确）；己方在 `challenge_prompt` 自动点击 `接受加牌`（`P 374 719`）。随后 `f947–f957` 己方处于 `+4` 扣牌/跳过期，手牌 3→4→6→7，顶牌仍 `万能+4`；`f958` 顶牌变为 `绿禁止`；`f959` 实际是右家 `耳朵龙` 行动并出 `绿禁止`，但旧日志记录 `[事件] 自己 出 绿禁止 (己:8→7张)`。

根因在 `runtime/match_tracker.py::MatchTracker._commit_seat`：跳过期己方在罚摸动画中被提交为 active，`turn_start_count=3`、`end_count=7`；当 active 从 `self → right` 且 `top` 从 `万能+4 → 绿禁止` 变化时，tracker 把顶牌变化归因为上一座位 `self` 出牌；又因 `turn_start(3) < end_count(7)`，`from_count` 回退为 `end_count+1=8`，产生 `己:8→7张` 的假事件。

### 2.2 修复

`MatchTracker` 新增 `_accept_plus4_skip_active` 锁存：

- 观测 `scene == "challenge_prompt"`（接受 `+4` 提示）时置位；`plus4_penalty_window` 与 `_challenge_seen` 同时出现时保持；
- `_commit_seat` 中若 `prev == "self"`、锁存有效且 `top_changed`，抑制 `self` 的 `CARD_PLAYED` / `_record_play` 归因，且本帧方向推断使用跳过窗口前顶牌，不把对手牌当成己方 Reverse；
- 首次提交到非 `self` 座位后清除锁存；`reset()` 同步清理。

验证：合成 `f947` 序列（暖机 left → challenge_prompt 接受 +4 → self 罚摸 3→7 → right 出 `绿禁止`）中，`played_counts.total` 仅保留左家真实的 `万能+4` 一次，无任何 `CARD_PLAYED(seat=self)`，也无 `绿禁止` 误记事件。

## 3. [P1] `m001 f203`：0 张终局仍误发 `D 抽牌`

### 3.1 根因

`f203`（`14:31:57`）`[战局]` 已显示 `队友(上):0张`，游戏已进入结算收尾，但倒计时仍解析为 `116`（`01:56`，并非 `--:--`）。旧 `endgame_timeup_guard` 条件要求 `countdown_absent` 才检查零牌座位，因此该帧为 False，engine 输出 `D no_legal_floated_draw` 并实际点击摸牌。

### 3.2 修复

在 `track_a_v3/pipeline_v3.py` 的 tracker 更新后新增稳定零牌座位判定并扩展 `endgame_timeup_guard`：

- 不再要求倒计时缺失；对 `left/right/top`（普通对局场景还包含 `self`）同时校验 **原始当前计数 == 0** 与 **tracker 快照确认计数 == 0**，且不处于 `opening` 稳定窗口；
- `modal` 场景（`color_select` / `challenge_prompt` / `draw_result`）不把被遮挡的 bottom hand `self=0` 当作零牌；
- 命中即令 `endgame_timeup_guard=True`、`table_context.stable_zero_seat=True`、decision 覆盖为 `N / endgame_timeup_guard`，冻结 `D` 与常规出牌点击并置 `float_gate_blocked=True`；
- `MatchTracker` 的 UNO 抑制同时扩展为任意确认零牌座位（不再依赖 `--:--`）。

`f203` 离线回放：`countdown_s=116`、`teammate_count=0`、`stable_zero_seat=True`、`endgame_timeup_guard=True`，输出 `N / endgame_timeup_guard`（不再发 `D`），无假 `UNO_ALERT`。既有 `f475` 时间到横幅与 `f1091` 零牌终局路径保持通过。

## 4. [P1/策略升级] 3 分钟限时赛残局压表（Endgame Stall）

灵感来自 G2 `f708`：`余:00:04`、队友仅 1 张 `绿2`、己方 4 张手牌（`红9/黄2/黄6/蓝5`，估算负分 `22 <= 30`）、下家 4 张，秒出 `蓝5` 留给下家 3 秒反打 `万能+4`，仅靠卡点 `时间到` 才未被翻盘。

### 4.1 实现（`tools/run_uno_agent_waydroid.py`）

- 默认开启；新增 CLI `--no-endgame-stall`（`dest=endgame_stall`, default `True`）及 `run_agent(..., endgame_stall=True)`。
- 纯判定 `endgame_stall_eligibility(res)` 严格满足：
  1. 真实己方普通回合：`scene in {normal, uno_two_cards, plus2_stack}`，排除 `challenge_prompt / draw_result / color_select / animation`；`gate_operable` 为真；`active_seat` 为 `self/unknown`；无 modal/ghost/guard；
  2. 全局倒计时 `2 < countdown_s <= 8`（且非 0）；
  3. `hand_count > 1`；动作非 `UP`/`UPC`、非赢牌手；未选中 `万能+4`；不处于高额负分落后局；
  4. 安全优势：`teammate_count <= 2` **或**（`hand_count <= next_opponent_count` 且估算手牌负分 `<= 30`，按 `Card.cost` 累加：数字=点数，禁止/Reverse/+2=20，万能/万能+4=50）；
  5. 非最后 1 张、非大负分落后、非紧急甩 `万能+4` 等禁止条件全部不触发。
- 安全时钟保护：pending 动作记录 `turn_entered_ts`；进入等待后每帧仍正常抓图/感知/轮询 `stop` 与 `SIGINT`，不阻塞 sleep；当 **`elapsed >= 2.6s` 或当前帧 `countdown_s <= 2.0s`** 任一满足即刻执行原定 pending 动作，保证距约 5s 单回合超时仍留足 `>=1.5–2.0s` 缓冲。
- 日志：开始时打印
  `[压表] 残局余{cd}s 延迟{delay:.1f}s出牌 (防对手反打+4/逆转)`
  其中计划延迟 `delay = min(2.6, max(0, cd - 2.0))`；审计行记录 `endgame_stall.state=started/waiting/released`，summary 统计 `endgame_stall_enabled/count/released/skipped_frames/last`。
- 保证 `SIGINT/stop` 期间不执行任何残余点击；`--no-endgame-stall` 下完全走原即时出牌路径。

### 4.2 验证

- 真实 `f708` 回放：`countdown_s=4.0`、`teammate_count=1`、`hand_penalty=22`、`selected_card=蓝5`，`eligible=True`，计划 `delay=2.0s`。
- 合成恒定 `countdown=5`（每帧推进 1.3s）：frame1 开始压表并打印 `[压表] 残局余5s 延迟2.6s出牌 (防对手反打+4/逆转)`，frame2 等待，frame3 `elapsed=2.6s` 放行并执行原动作；
- 倒计时提前降到 2.0s：即使 `elapsed < 2.6s`，当帧立即放行；
- 最后 1 张 / `UP` / 大负分落后（手牌负分 106、队友 4 张、己方 6 张 > 下家 2 张）/ modal / 运行态 guard 均不触发压表；`--no-endgame-stall` 不打印日志、不延迟。

## 5. 验证与交付

- 新增测试：`tests/test_phase12_hotfix_143035.py`（5 tests），覆盖 `f902` 2×`万能+4` 去重与 `UPC`、接受 `+4` 跳过期不误记 `自己 出`、任意座位 `0张` 冻结 `D`、残局压表触发/禁止/2.6s 与 `countdown<=2.0s` 放行、CLI 开关。
- 全仓测试：`venv/bin/python -m pytest tests -q` → **347 passed in 78.40s**（基线 342 + 新增 5，全部通过）。
- 离线 Gold-43 / r02：输出目录 `runs/phase12_hotfix_143035/eval_track_a_v31_phase12/`
  - Gold-43：top=0.6944（excl g07/g09=0.6765），action=0.9722，key=0.775，color=1.0，hand_count=0.9756（40/41，唯一误差仍为 g39）；
  - r02：hand_count=0.9907（DS>=7 wide=0.9756），aligned_key=0.92，top=0.747；
  - 与 Phase 9 基线逐条语义对比：Gold-43 **43/43 零差异**，r02 **107/107 零差异**，`gold_summary.json` / `r02_summary.json` 完全一致。
- 100 次压测：compute P50/P95/P99 = **64.3 / 76.9 / 80.7 ms**（P95 `< 100ms`）；total_with_decode P95=111.3ms；VRAM allocated/max/reserved = **48.86 / 63.57 / 98.0 MB**（`< 200MB`）。
- 冻结 `data/annotations/annotations.jsonl` SHA256 前后一致：
  `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`；评测元数据 `gold_unchanged=true`。未修改原始 43 张截图、协议 v1.50、历史 `runs/` 与既有评测报告。
