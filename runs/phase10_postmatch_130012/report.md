# Phase 10 定向修复报告（2026-12-20，真机验收 run `130012`，1 胜 2 负）

## 0. 范围、基线与红线

- 真机验收基线：`runs/agent_auto_20261220_130012/`（`--auto-queue --max-games 3`，G1 LOSS / G2 LOSS / G3 WIN `+44`），录屏 `~/视频/Kooha/Kooha-2026-12-20-13-00-05.webm`。
- 本轮只做离线复盘、代码/测试/报告收口：**未启动游戏、未发送任何真机 `adb input tap`、未调用外部付费 API**。
- 未修改冻结 Gold-43 `data/annotations/annotations.jsonl`（SHA256 前后保持 `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`）、原始 43 张截图、协议 v1.50、历史 `runs/` 与既有评测报告。
- 未回退已验证稳定项：`G3 f661` 3D 立方体选色、已结算 `万能+4` 出牌/摸牌、LOSS 模板 2/2 命中、动态 `下家(左/右)` 与 `方向:待确认`、`G3 f843 蓝+2` 缺色阻击、残局高分甩牌与 `UP 蓝1`。
- 新生成物仅写入 `runs/phase10_postmatch_130012/`（`frames/` 真实录屏抽帧证据、`eval_track_a_v31_phase10/`、本报告）、新增模板 `data/templates/result_ready_green_btn_1706x960.png` / `result_ready_yellow_btn_1706x960.png`，以及新增测试 `tests/test_phase10_postmatch_130012.py`。

---

## 1. [P0] 多阶段结算状态机重构（G1 `f313` / G2 `f571` 点早无闭环；G3 `m003` 停在 `恭喜！` 不退出）

### 1.1 现场审计结论：`m001 f313` 与 `m002 f571` 的点击落在哪一阶段

**G1 (`match_001`)**

- `agent_audit.jsonl`：`f310` `13:02:18` 进入 `POST_MATCH_RESULT`；`f311`/`f312` 仍为 `POST_MATCH_RESULT`；`f313` `13:02:20` 点击后立即变为 `WAITING_IN_LOBBY`。
- `matches/match_001/taps.jsonl`：`f313` `ts=13:02:20 mono=603252.0044`，`role=leaderboard_continue_btn x_px=549 y_px=883`。
- `matches/match_001/frame_result.png` 与 `frame_leaderboard.png` 均为 **4 人结算卡片页**（灰底 `再试一次吧!` + 4 张玩家卡片 + 底部 `点击跳过`），不是底部带绿色 `再来一局` 的排行榜就绪页。
- 录屏抽帧（写入 `runs/phase10_postmatch_130012/frames/`）：约 `t124` 牌桌扣分页 → `t125–130` 4 人卡片页 → `t131–133` `点击跳过...` 加载态（无按钮）→ `t133.5–155.5` 就绪页（底部绿色 `再来一局` + 黄色 `和队友再来一局`）。`f313` 的 `(549,883)` 点击实际打在 **4 人卡片页底部**（加速跳到加载态），随后状态机立刻自切 `WAITING_IN_LOBBY`，此后既不再点就绪态 `再来一局`，也未确认是否回房；游戏约 `t156` 才自动回大厅，`f378 13:02:47` 才再次点 `lobby_start_btn`（间隔约 27 秒）。

**G2 (`match_002`)**

- `agent_audit.jsonl`：`f568` `13:04:03` 进入 `POST_MATCH_RESULT`；`f569`/`f570` 仍为 `POST_MATCH_RESULT`；`f571` `13:04:05` 点击后立即变为 `WAITING_IN_LOBBY`。
- `matches/match_002/taps.jsonl`：`f571` `ts=13:04:05 mono=603356.9416`，`role=leaderboard_continue_btn x_px=549 y_px=883`。
- `matches/match_002/frame_result.png` 与 `frame_leaderboard.png` 同样都是 **4 人结算卡片页**（非就绪页）。录屏抽帧：`t235.0–235.5` 4 人卡片页（`loss_m002_t235_0.png`、`loss_m002_t235_5.png`）→ `t236.5–238` `点击跳过...` 加载态（`loss_m002_f237_loading.png`）→ `t239–249` 就绪页（`loss_m002_f239_ready.png`）。`f571` 同样点在卡片页，之后游戏自动回大厅，`f610 13:04:21` 才再次点 `lobby_start_btn`（间隔约 16 秒）。

**结论**：G1/G2 的 `leaderboard_continue_btn` 都点在 **4 人卡片页（`再试一次吧!`，非就绪页）**。旧检测器把卡片页、加载页、就绪页一律视为 `is_leaderboard=True`，旧状态机只要连续 3 帧 `is_leaderboard` 就立即点击并直接切 `WAITING_IN_LOBBY`，没有“就绪按钮出现”门槛，也没有点击后“确实离页并进入合法 2v2 房间”的确认/重试闭环。

**真实 LOSS 四阶段（录屏核对）与旧/新检测对照**

| 阶段 | 样张（新抽帧） | 旧检测问题 | 新检测结果 |
|---|---|---|---|
| 牌桌扣分 | `loss_m001_f124_score_skip.png` | UNKNOWN（正常，非结果页） | UNKNOWN，`continue_button_ready=False` |
| 4 人卡片页 | `loss_m001_f129_cards.png` / `loss_m002_t235_0.png` | LOSS，但被当成可点排行榜 | `outcome=LOSS`, `phase=cards`, `continue_button_ready=False` |
| `点击跳过...` 加载态 | `loss_m001_f132_loading.png` / `loss_m002_f237_loading.png` | LOSS，且旧 `loss_candidate` 在就绪页失配 | `outcome=LOSS`, `phase=loading`, `is_leaderboard_loading=True`, `continue_button_ready=False` |
| 就绪页（绿 `再来一局` + 黄 `和队友再来一局`） | `loss_m001_f135_ready.png` / `loss_m002_f239_ready.png` | 旧检测因 `green_all<0.03` 门槛在 LOSS 就绪页返回 UNKNOWN | `outcome=LOSS`, `phase=ready`, `continue_button_ready=True`（绿/黄按钮模板 1.0/1.0） |

### 1.2 现场审计结论：G3 (`m003`) 赢局停在 `恭喜！` 不识别 WIN、不触发 `max_games=3`

- `agent_audit.jsonl`（`m003`）：
  - `f1091` `13:07:35` 仍 `scene=normal gate_operable=True action=D reason=no_legal_floated_draw recommend=True`，实际发出 1 次 `D` 点击（`match_003/taps.jsonl`: `mono=603566.8273 x_px=401 y_px=220`）；`f1092–1095` gate 仍 true 但 `recommend=False`（动作被状态变化锁拦住）。
  - `f1106–f1114`：仅 **9 帧** `scene=round_end`，不足旧 `end_frames_needed=10`。
  - `f1115` `13:07:45`：`scene=animation`，同时 `match_events` 报出 1 条假 `UNO_ALERT seat=top`（`hand_counts self=0, right=0, top=0, left=1`）；`f1115–f1174` 全程 `scene=animation`，`lifecycle_state` 始终 `IN_MATCH`。
  - 全程无 `OUTCOME_DETECTED` / `MATCH_ENDED`；`matches/match_003/match_record.json` 为 `outcome=UNKNOWN, extraction_source=unavailable`；无 `frame_result.png` / `frame_leaderboard.png`；`agent_summary.json` 最终 `lifecycle_state=IN_MATCH, games_completed=2, max_games=3`。
- 录屏/抽帧真实 WIN 三阶段：
  - 牌桌扣分 `win_m003_f446_score.png`（UNKNOWN，非结果页）；
  - 绿底 `胜利 23→44` 爆金币 splash `win_m003_f452_splash.png` / `win_m003_f454_splash44.png`（WIN splash 模板分 0.8639 / 0.9020，金币/数字遮挡不破坏）；
  - `恭喜！` 排行榜加载态 `win_m003_f456_loading.png`（`点击跳过...`、无按钮；旧检测因 `green_button` 门槛返回 UNKNOWN，新检测 WIN 模板分 **0.9748**）；
  - `恭喜！` 排行榜就绪态 `win_m003_f462_ready.png` / `win_m003_f475_ready.png`（底部绿/黄按钮 + 右下 `2/3` 任务气泡；新检测 WIN 模板分 **0.9758/0.9757**，就绪按钮局部模板分 **0.9997/0.998**）。
- **根因**：
  1. 主因在 `runtime/match_lifecycle.py::is_end_frame`：只认 `scene in round_end/lobby/settlement`、大 panel、或 `normal + hand0 + top unknown`，**没有把已校准的结果页/排行榜/splash 检测结果当作结束帧**。`m003` 只有 9 帧 `round_end`，`f1115` 起视觉场景变为 `animation`，`end_streak` 永远到不了 10，故从未进入 `POST_MATCH_RESULT`，也就没有 `OUTCOME_DETECTED`/`MATCH_ENDED`/`max_games=3` 退出。
  2. 次因在旧 `runtime/ui_detectors.py`：`WIN` 判定与底部绿色按钮特征绑定（`is_lb` 要求 `green_button>=0.45`），导致 `f1115` 的 `恭喜！` 加载态（无按钮）无法单独判 WIN；同时 LOSS 也把结果判定与 `green_all<0.03` 耦合。
  3. `f1091` 的 `D` 不是阻止状态机进入结算的直接原因（状态机当时仍在 `IN_MATCH`，且没有结果页结束入口），但属于终局边界误触，并伴随 `f1115` 由 `top<=1` 推断出的假 `队友 UNO警报`，本轮一并加固。

### 1.3 修复内容

**A. 严格分离「结算结果（WIN/LOSS）」与「`再来一局` 可点击」(`runtime/ui_detectors.py`)**

- 新增就绪按钮局部模板 `data/templates/result_ready_green_btn_1706x960.png`（绿 `再来一局`）与 `result_ready_yellow_btn_1706x960.png`（黄 `和队友再来一局`），从真实就绪页 `loss_m001_f135_ready.png` 裁剪。
- 结果判定解耦：
  - WIN：绿底 splash 模板（≥0.72）**或** 红底 `恭喜！` 缎带模板（`win_ribbon`，暗底 + 红顶区 + 非灰缎带预筛，模板分 ≥0.80）。加载态/就绪态均能判 WIN，与绿色按钮无关。
  - LOSS：灰底 `再试一次吧!` 缎带模板（暗底 + 灰顶区预筛，模板分 ≥0.80），不再要求 `green_all<0.03`，因此卡片页/加载页/就绪页均稳定判 LOSS。
  - 未见 `DRAW` 仍 `UNKNOWN`，不猜测；数值分/名次/金币仍显式 `null`。
- 就绪按钮判定独立为 `continue_button_ready`（并保留兼容键 `leaderboard_ready`/`is_leaderboard_ready`）：必须同时满足底部 ROI 内绿按钮模板 ≥0.80 且黄按钮模板 ≥0.80，排除 4 人卡片页（`is_loss_cards`，`green_all<0.03`），并要求绿色按钮/黄色按钮区域颜色特征在范围内。
- 新增阶段字段：`leaderboard_phase`（`cards`/`loading`/`ready`/`splash`/`unknown`）、`is_leaderboard_loading`、`is_loss_cards`、`ready_green_btn_score`、`ready_yellow_btn_score`。

**B. 多阶段结算状态机与点击后确认/重试 (`runtime/match_lifecycle.py`)**

- `is_end_frame` 增加结果页入口：任意帧若 `leaderboard/result_leaderboard/ui_leaderboard` 的 `is_result_page` / `is_leaderboard` / `is_victory_splash` 为真，或顶层同名字段为真，即视为结束帧。这使 `m003` 在 `9 帧 round_end + f1115 恭喜！加载态 WIN` 时 `end_streak=10` 进入 `POST_MATCH_RESULT`，并在入状态时立即记录当前帧结果 `WIN`，`max_games=3` 走 `auto_exit_after_capture -> MATCH_ENDED`。
- `POST_MATCH_RESULT`：
  - 任意结果页/卡片页/加载页/就绪页都调用 `_record_result_outcome`（只在 `WIN/LOSS` 等有效值覆盖，不被 `UNKNOWN` 覆盖），但只有 `continue_button_ready` 才累计 `leaderboard_streak`；卡片页与 `点击跳过...` 加载页 `leaderboard_streak` 保持 0，绝不点 `leaderboard_continue_btn`。
  - 就绪态连续 3 帧（默认 `leaderboard_confirm_frames=3`）且按钮验证通过后，才发出 `click_leaderboard_continue`；点击后进入新状态 **`LEAVING_LEADERBOARD`**，不再直接切 `WAITING_IN_LOBBY`。
  - 兼容旧测试/旧合成 dict：仅含 `is_leaderboard=True` 且无任何就绪键时按就绪处理（旧行为保持）。
- `LEAVING_LEADERBOARD`：
  - 只有真正检测到合法 2v2 房间帧（`lobby_room.is_lobby_room` / `is_legal_room`）才切 `WAITING_IN_LOBBY`，并把首帧计入 `lobby_streak=1`，随后第 3 个合法大厅帧仍按原逻辑触发 `lobby_start_btn`。
  - 若仍在带绿色 `再来一局` 的就绪页：以 `continue_retry_interval_s=1.8s` 冷却保护重试，`continue_max_clicks=3`（含首次，最多补点 2 次）；超时 `continue_leave_timeout_s=12s` 安全退出。重试带 `continue_retry=True`、`continue_click_count`。
- 新增 summary 字段：`continue_click_count`、`continue_retry_count`、`last_outcome`。

**C. Runner 集成 (`tools/run_uno_agent_waydroid.py`)**

- 引入 `LEAVING_LEADERBOARD`：该状态下同样执行真实 `validate_lobby_room` 与 popup 检测、结果页检测；无动作推荐（`suppress_actions=True`）。
- `click_leaderboard_continue` 分支：首次点击才执行档案结算/保存并 `_finalize_current`/关闭当前 match；重试点击不重复 finalize、不重复保存，仅受冷却补点并在事件流记录 `retry=true`、`continue_click_count`。
- `post_match_result` 分支在进入结算帧即用当前帧 `result_det` 更新 settlement、保存 `frame_result`/`frame_leaderboard`、记录 `OUTCOME_DETECTED outcome=WIN`；`max_games_reached` 时打印“本局结束（达到最大局数） outcome=WIN，自动退出并汇总结果”并退出。
- 新增 `leaderboard_leave_timeout` 安全停止处理。

---

## 2. [P1] 终局倒计时边界防呆（G3 `f1091` + `f1115` 假 `队友 UNO警报`）

### 2.1 现场证据

- `shadow_events.jsonl` `f1091` 的 `table_context`：`countdown_s=None`、`countdown_text` 为 `??:??`/`--:--`（战局行 `余:??:??`）、`right_opponent_count=0`、`left_opponent_count=1`、`teammate_count=2`；`frame_001091_rec.png` 画面顶部为 `时间到`。
- `agent_audit.jsonl f1091`：`gate_operable=True`、`action_kind=D`、`recommend=True`，实际 1 次 `D` 点击；`f1115` 由 tracker 的 `top count <=1` 推断发出假 `UNO_ALERT seat=top`（此时 `hand_counts self=0,right=0,top=0,left=1`，属于结算过渡动画帧）。

### 2.2 修复与验证

- `track_a_v3/pipeline_v3.py`：运行时提取 `raw_ctx` 后计算 `endgame_timeup_guard = (countdown_s is None 且 countdown_text 为空/含 ? 或 -) 且 (left/right/teammate 任一 count == 0)`；写入 `table_ctx["endgame_timeup_guard"]`、`obs_tracker`、`runtime_flags`；随后将决策覆盖为 `N / reason=endgame_timeup_guard`、`gate_operable=False`、`float_gate_blocked=True`，并在决策 flags 标注（仅运行时 `table_ctx is not None` 时写入 `.flags`，离线 schema 不变）。
- `runtime/match_tracker.py`：当 `obs.endgame_timeup_guard=True`，或 `scene in round_end/lobby/settlement`，或 `countdown_s` 字段显式存在且为 None 且任一已确认座位计数为 0 时，抑制左右座位与 top 推断的 `UNO_ALERT`。
- `tools/run_uno_agent_waydroid.py`：对 `table_context.endgame_timeup_guard` 帧增加 runner 兜底，清空 `pending` 并阻止新动作入队；对 `tracker_events` 中的 `UNO_ALERT` 在 guard 为真时过滤，防止假事件进入终端/`match_events.jsonl`。
- 真机关键帧离线回放 `frame_001091_rec.png`：`endgame_timeup_guard=True`、`countdown_s=None`、`right_opponent_count=0`、`action_kind=N`、`decision.kind=N`、`decision.reason=endgame_timeup_guard`、`gate_operable=False`、`tracker_events` 无 `UNO_ALERT`。`MatchTracker` 单测在显式 guard 与“countdown=None + 0张座位”回退两种情况下均不再产生 `UNO_ALERT`。

---

## 3. [P2] `DRAW_PLAY` `avoid_feed` 语义校准 + G3 `f661` 立方体选色核验

### 3.1 `DRAW_PLAY` `avoid_feed` 校准

- 原逻辑：`next_threat` 且抽到数字牌 `card.color == active` 时一律 `avoid_feed=-25`，即使桌面原本已是该色、`KEEP` 也无法改色，导致同色安全推进也被判成与“主动跨色喂牌”同等的重罚。
- 新语义（`uno_engine/engine.py::_draw_option_scores`，仅影响 `DRAW_PLAY` 候选评分，正常手牌 `_score_hand_candidate` 的 `绿2->黄2` 主动跨色阻击逻辑保持不动）：
  - 若打出该牌**会把桌面颜色切换**到危险颜色：`changes and resulting_color` 是危险色（`next_lacks` 为空或结果色不在 `next_lacks` 中）→ 保持完整 **`avoid_feed=-25`**；
  - 若桌面原本就已是 active 色、`changes=False` 且 active 为危险色（`KEEP` 无法改色）→ 仅施加轻微共享风险 **`avoid_feed=-5`**；
  - 若 active 色本身是下家缺色（安全色）→ `avoid_feed=0`。
- 校准样例：Phase 7 的 `蓝0`（active B、下家仅剩 2 张）同色场景由旧 `DRAW_KEEP / -25` 更新为 `DRAW_PLAY 蓝0 / total=18 / avoid_feed=-5`（同步更新 `tests/test_phase7_replay_fixes.py` 该项旧预期）；新增跨色同数字合法样例（`黄7` 对顶 `绿7`，active G，下家缺 B → 切到危险 Y）保持 `avoid_feed=-25`、`block_next=60`；安全同色（active B 为下家缺色）`avoid_feed=0`。正常手牌 `绿2->黄2` 阻击及既有 Phase 6 战术测试全部继续通过。

### 3.2 `G3 f661 PC 万能+4 -> B` 立方体选色时间戳核验

- `matches/match_003/decision_trace.jsonl` `f661`：`selected_card=万能+4`、`selected_color=B`、`action_kind=PC`、`strategy_reason=中期保留万能+4, 无普通数字可出时用万能+4(选蓝), 兼顾己方蓝色, 同时照顾队友蓝色`；执行 JSON 内 `execution.retry=false`、`retry_count=0`、`color_select_retry_count=0`，`status=ok`。
- `matches/match_003/taps.jsonl` / `agent_guard.jsonl` 实际时间戳（mono 秒）：
  1. `13:04:41 mono=603392.7341` `hand_card` 点 `(609,780)`；
  2. `13:04:41 mono=603392.9363` `hand_card` 二次确认点 `(609,780)`（间隔 `+202.2ms`）；
  3. `13:04:42 mono=603394.018597` `color_select_settle`：`cube=true, ms=160.0`；
  4. `13:04:42 mono=603394.0188` 唯一一次选色实际点击：`role=color_B`，但坐标是 3D 立方体蓝色位 `x_norm=431, y_norm=474, x_px=735, y_px=455`（`planned_text` 中保留的是基础 `color_B` 计划坐标 `(754,504)`，实际执行走的是立方体坐标）；
  5. `13:04:43 mono=603394.791081757` `color_select_verify`：`still_open=false, cube=true, verify_ms=550.0`；无 `color_select_retry` 事件。
- **结论**：`f661` 是 **首次直击立方体蓝色成功**（`step 4` 后 550ms 校验已确认选色面板关闭 `still_open=false`），**不是靠 550ms 补点重试成功**（`color_select_retry_count=0`、`retry=false`、无 retry 事件）。

---

## 4. 修改/新增文件

- 修改：
  - `runtime/ui_detectors.py`：WIN/LOSS 结果判定与底部就绪按钮严格解耦；新增 WIN 红缎带加载/就绪轮询判定、LOSS 卡片/加载/就绪页判定、双按钮局部模板就绪判定；新增阶段与按钮分数。
  - `runtime/match_lifecycle.py`：`is_end_frame` 纳入结果页；结果记录与就绪点击分离；新增 `LEAVING_LEADERBOARD` 点击后确认、1.8s 冷却重试（最多 3 次）与合法大厅确认。
  - `tools/run_uno_agent_waydroid.py`：`LEAVING_LEADERBOARD` 集成、重试不重复归档、`lobby_confirmed` 日志、`endgame_timeup_guard` 动作/警报双重抑制。
  - `track_a_v3/pipeline_v3.py`：运行时终局倒计时边界 guard（`--:--`/`??:??` + 0 张座位）→ 决策 N 与 tracker/runner 联动；guard 标记仅运行时输出，离线 schema 不变。
  - `runtime/match_tracker.py`：结算过渡/终局边界抑制假 `UNO_ALERT`。
  - `uno_engine/engine.py`：`DRAW_PLAY` `avoid_feed` 同色轻罚/跨色全罚校准。
  - `tests/test_phase7_replay_fixes.py`：最小更新 `frame381` 同色 `avoid_feed` 旧预期（`DRAW_PLAY`, `total=18`, `avoid_feed=-5`）。
- 新增：
  - `data/templates/result_ready_green_btn_1706x960.png`、`data/templates/result_ready_yellow_btn_1706x960.png`（真实就绪页按钮局部模板）。
  - `tests/test_phase10_postmatch_130012.py`（5 项 Phase 10 定向测试）。
  - `runs/phase10_postmatch_130012/frames/`（从本轮录屏抽取的 LOSS/WIN 阶段证据帧）、`runs/phase10_postmatch_130012/eval_track_a_v31_phase10/`、本报告。

---

## 5. 验证结果

- **新增 Phase 10 测试**：`venv/bin/python -m pytest -q tests/test_phase10_postmatch_130012.py` → **5 passed in 14.93s**。
  - 覆盖：真实帧检测解耦（LOSS cards/loading/ready 与 WIN splash/loading/ready 均不误点）；LOSS 4 阶段回放（卡片/加载 0 点击、就绪连续 3 帧点击、+1.0s 不重试、+1.9/+3.8s 冷却补点至 3 次上限、合法大厅确认后进入 `WAITING_IN_LOBBY` 并第 3 大厅帧点开始）；`m003` 真实 WIN 3 阶段检测 + 完整 runner 3 局（LOSS/LOSS/WIN）`max_games=3` 自动退出，`match_003 outcome=WIN` 且有 `OUTCOME_DETECTED`/`MATCH_ENDED`；真实 `f1091` guard 抑制 D 与 tracker 假 `UNO_ALERT`；`DRAW_PLAY` 同色 -5 / 跨色 -25 / 安全色 0 单测。
- **全量测试**：`venv/bin/python -m pytest -q tests` → **337 passed in 68.50s**。
- **Gold-43 / r02 语义零退化**（`venv/bin/python tools/eval_track_a_v31.py --out-dir runs/phase10_postmatch_130012/eval_track_a_v31_phase10 --n-runs 100`，对照 Phase 9 基线 `runs/phase9_hotfix_123002/eval_track_a_v31_phase9/`，忽略 timing 键）：
  - Gold-43：43/43 样本，语义 diff **0**；top strict 69.44%、action 97.22%、key hand 77.5%、effective color 100%。
  - r02：107/107 样本，语义 diff **0**；hand count 99.07%、wide DS>=7 97.56%、aligned key 92.0%、top fused 74.7%。
  - 两份 `*_summary.json` 仅 `wall_ms/latency_wall_ms` 墙钟时延不同，指标完全一致。
- **100 次预热压测**（r02 真实帧）：
  - compute P50/P95/P99 = **66.2 / 85.6 / 106.4 ms**（mean 70.6，max 113.0）。
  - with decode P50/P95 = **101.8 / 135.0 ms**。
  - VRAM：allocated **48.86 MB**，max_allocated 63.57 MB，reserved **98.0 MB**，max_reserved 98.0 MB。
  - `compute_p95_under_100ms=True`、`vram_under_200mb=True`（compute P95 <100ms，VRAM <200MB 均满足）。
- **冻结标注 SHA256**：`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`（`sha256sum` 与离线评测 metadata 前后一致）。
- **红线确认**：未启动游戏、未发送真机 `adb input tap`、未调用付费 API；未修改冻结 Gold-43 标注、原始 43 张截图、协议 v1.50、历史 `runs/` 与既有评测报告；已稳定项未回退（全量 337 测试含 Phase 6/7/9 回归均通过）。
