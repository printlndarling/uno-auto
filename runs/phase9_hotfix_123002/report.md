# Phase 9 定向热修报告（2026-12-20，真机验收 run `123002`，1 胜 1 负）

## 0. 范围、基线与红线

- 真机验收基线：`runs/agent_auto_20261220_123002/`（`--auto-queue --max-games 2`，G1 WIN、G2 LOSS），录屏 `/home/darling/视频/Kooha/Kooha-2026-12-20-12-29-52.webm`。
- 本轮仅做离线复盘、代码/测试/报告收口：**未启动游戏、未发送任何真机 `adb input tap`、未调用外部付费 API**。
- 未修改冻结 Gold-43 `data/annotations/annotations.jsonl`（SHA256 前后保持 `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`）、原始 43 张截图、协议 v1.50、历史 `runs/` 与既有评测报告。
- 未回退已稳固生命周期（房间自动点「开始」→ G1 WIN → 自动「再来一局」→ G2 开局 → 达上限退局）、3 次对手/队友 `万能+4` 零误抢色盘/零假选绿、开局初始牌事件、方向翻转、`UP 蓝4`、`蓝禁止` 等既有逻辑。
- 新生成物仅写入 `runs/phase9_hotfix_123002/`（`keyframes/`、`eval_track_a_v31_phase9/`、本报告）及新增模板 `data/templates/result_loss_ribbon_1706x960.png`。

---

## 1. [P0] 已结算 `万能+4` 顶牌 + 0 张上浮误等 N 导致拿牌超时

### 1.1 现场时间线与证据

- `matches/match_002/match_events.jsonl`：
  - `12:33:16` frame581 `CARD_PLAYED seat=top(队友 minz) card=万能+4 effective_color=R`（event 12）。
  - 左家 `带个鸡` 吃 +4 并结算后轮到我方；`12:33:21` frame598 起 `gate_operable=True`、`scene=normal`、顶牌 `万能+4(R)`、`floated_count=0`、hand_count=4。
- 录屏抽帧（新写入 `runs/phase9_hotfix_123002/keyframes/`）：
  - `03:25 → 12:33:17` 倒计时 `02:00`；`03:28 → 12:33:20` 倒计时 `01:57`（`kf_0328_canvas.png`，1706×960）：己方 `繁星_逐梦` 头像为橙色行动计时圈（`active_seat=self`），手牌 `[黄3,黄6,黄8,绿4]` 全部未上浮（0 floated），己方头像无 `+4` 红徽章，顶牌 `万能+4` 选红，无 challenge_prompt / 动画遮罩。
  - `03:31 → 12:33:23` 倒计时 `01:53/54`（`kf_0331_canvas.png`）：系统弹“无牌可出，我们帮你摸了一张”，手牌由 4 变 5。
- `agent_audit.jsonl`：frame598–617 共 **20 帧（约 7 秒）** 被判为 `N / plus4_effect_zero_floated_wait`，`stable=True`、`recommend=False`；直到 frame620 系统自动摸牌（hand 4→5），并非真实己方受罚窗口。
- 离线回放 `kf_0328_canvas.png`（新代码前）：`scene=normal`、`gate_operable=True`、顶牌 `万能+4`、`floated_count=0`、`active_seat=self`、`flags.self_plus4_effect=False`、`decision=N / plus4_effect_zero_floated_wait`，与现场日志一致。

### 1.2 `m002` 超时帧段审计表（倒计时由录屏 `12:33:17 = 02:00` 标定；`≈` 为秒级近似）

说明：历史 `agent_audit.jsonl` 未落盘 `active_seat` 字段；表中 frame598–617 的 `self` 由 `kf_0328_canvas.png` 己方圆环 + 离线回放确认。本轮已在 runner 新 audit 行中补充 `active_seat` / `plus4_penalty_window` 字段便于后续审计。

| 帧 | 时刻 | 倒计时(录屏标定) | scene | gate_operable | 顶牌 | 色 | floated | hand | action | reason | active_seat | stable | recommend |
|---:|---|---|---|---|---|---|---:|---:|---|---|---|---|---|
| 586 | 12:33:17 | ≈02:00 | normal | False | 万能+4 | R | 0 | 4 | N | not_self_turn:unknown | — | True | False |
| 587 | 12:33:17 | ≈02:00 | animation | False | unknown | R | 0 | 4 | N | not_self_turn:unknown | — | False | False |
| 588 | 12:33:18 | ≈01:59 | animation | False | unknown | R | 0 | 4 | N | not_self_turn:unknown | — | True | False |
| 589 | 12:33:18 | ≈01:59 | animation | False | unknown | R | 0 | 4 | N | not_self_turn:unknown | — | True | False |
| 590 | 12:33:18 | ≈01:59 | animation | False | unknown | R | 0 | 4 | N | not_self_turn:unknown | — | True | False |
| 591 | 12:33:19 | ≈01:58 | normal | False | 万能+4 | R | 0 | 4 | N | not_self_turn:unknown | — | False | False |
| 592 | 12:33:19 | ≈01:58 | normal | False | 万能+4 | R | 0 | 4 | N | not_self_turn:unknown | — | True | False |
| 593 | 12:33:19 | ≈01:58 | normal | False | 万能+4 | R | 0 | 4 | N | not_self_turn:unknown | — | True | False |
| 594 | 12:33:20 | ≈01:57 | normal | False | 万能+4 | R | 0 | 4 | N | not_self_turn:unknown | — | True | False |
| 595 | 12:33:20 | ≈01:57 | normal | False | 万能+4 | R | 0 | 4 | N | not_self_turn:unknown | — | True | False |
| 596 | 12:33:20 | ≈01:57 | normal | False | 万能+4 | R | 0 | 4 | N | not_self_turn:unknown | — | True | False |
| 597 | 12:33:20 | ≈01:57 | normal | False | 万能+4 | R | 0 | 4 | N | not_self_turn:unknown | — | True | False |
| 598 | 12:33:21 | ≈01:56 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | False | False |
| 599 | 12:33:21 | ≈01:56 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 600 | 12:33:21 | ≈01:56 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 601 | 12:33:22 | ≈01:55 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 602 | 12:33:22 | ≈01:55 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 603 | 12:33:22 | ≈01:55 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 604 | 12:33:23 | ≈01:54 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 605 | 12:33:23 | ≈01:54 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 606 | 12:33:23 | ≈01:54 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 607 | 12:33:24 | ≈01:53 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 608 | 12:33:24 | ≈01:53 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 609 | 12:33:24 | ≈01:53 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 610 | 12:33:24 | ≈01:53 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 611 | 12:33:25 | ≈01:52 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 612 | 12:33:25 | ≈01:52 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 613 | 12:33:25 | ≈01:52 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 614 | 12:33:26 | ≈01:51 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 615 | 12:33:26 | ≈01:51 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 616 | 12:33:26 | ≈01:51 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 617 | 12:33:27 | ≈01:50 | normal | True | 万能+4 | R | 0 | 4 | N | plus4_effect_zero_floated_wait | self | True | False |
| 618 | 12:33:27 | ≈01:50 | normal | False | 万能+4 | R | 0 | 4 | N | not_self_turn:unknown | — | False | False |
| 619 | 12:33:27 | ≈01:50 | normal | False | 红8 | R | 0 | 4 | N | not_self_turn:unknown | — | True | False |
| 620 | 12:33:28 | ≈01:49 | normal | False | 万能+4 | R | 0 | 5 | N | not_self_turn:unknown | — | False | False |

关键判读：
- frame598–617：`active_seat=self`、无己方 `+4` 红徽章、非 `challenge_prompt`、非动画期、`floated_count=0` → 应直接 `D`。
- frame618–619：`gate_operable=False` / 顶牌变 `红8`，系统接管并自动摸牌；frame620 hand_count 由 4→5，随后 frame624 右家出 `红7`。
- 后续 frame637（`12:33:33`）我方在顶牌 `红禁止`、0 上浮时正常给出 `D / no_legal_floated_draw` 并点击摸牌堆 `(401,220)`，证明正常摸牌路径未受影响。

### 1.3 根因与修复

- 根因：`uno_engine/engine.py` 中 `top.kind == "wild4" and float_info_present and not any_floated` 的等待守卫无条件先于通用“0 张上浮立即 D”逻辑触发，没有区分**真实己方 +4 受罚窗口**与**已结算后的普通己方回合**。
- 修复（最小范围）：
  1. `uno_engine/state.py`：`GameState` 新增三态字段 `plus4_penalty_window: Optional[bool]`：
     - `True`：真实己方 +4 受罚窗口（己方头像 `+4` 红徽章 `self_plus4_effect`、`challenge_prompt`、或刚接受加牌后的短罚牌动画保持窗口）→ 保持 `N / plus4_effect_zero_floated_wait`；
     - `False`：运行时已确认稳定己方普通回合（`active_seat == self`、无徽章/挑战/动画）→ 即使顶牌是 `万能+4`，也落入 0 上浮判定立即输出 `D`；
     - `None`：离线/遗留调用未提供明确窗口 → 保持历史保守 `N`（兼容 Gold-43/r02 与 `213018 f174–184` 真实罚牌等待语义）。
  2. `track_a_v3/pipeline_v3.py`：运行时基于 gate 的 `self_plus4_effect`、`challenge_prompt` 及接受后 6 秒短保持窗口（`PLUS4_PENALTY_HOLD_S`，仅由真实己方受罚证据触发）计算 `plus4_penalty_window`；仅在 table_context 运行时写入 state/decision flags，离线路径不新增字段，保证语义零变化。
  3. `uno_engine/engine.py`：`wild4 + zero floated` 仅在 `plus4_penalty_window is True` 或无法确认“显式 False + `active_seat == self`”时等待 `N`；确认稳定己方普通回合则继续进入 0 上浮规则并输出 `D`。另保留 `active_seat != self`（如 184805 f418）时保守等待 `N`。
- 历史 `213018 f174–184`：历史审计日志未改动；`tests/test_phase5_diag_213018.py` 对真实罚牌等待帧（`N / plus4_effect_zero_floated_wait`）的断言继续通过；直接引擎在无显式窗口时仍返回 `N`。
- 离线回放验证：`kf_0328_canvas.png` 现在输出 `D / no_legal_play_draw`（`plus4_penalty_window=False`、`plus4_settled_ordinary_turn=True`）；`184805/frame_000257_rec.png` 徽章动画仍为 `animation + N` 且 `plus4_penalty_window=True`；`184805/frame_000102_rec.png` 稳定己方普通回合现为 `D`（实时原 run 当时也是 D），`f418` 非 self 回合仍保守 `N`。

---

## 2. [P1] `[战局]` 方向标签硬编码与开局 pending 方向显示

### 2.1 现场证据

- `shadow_events.jsonl` / `table_context`：
  - G1 `12:30:28` 开局 `match_tracker` 快照 `play_direction="unknown"`、`direction_pending=True`，但 `[战局]` 打印 `方向:逆时针`（实际首回合顺时针）。
  - G1 `12:31:29` frame258、G2 `12:33:46` frame676、`12:34:15` frame764 等 `play_direction=cw`、`next_opponent=left`、`prev_opponent=right`，引擎理由已写 `下家(左)`，旧 `[战局]` 仍硬编码 `下家(右) | 上家(左)`。

### 2.2 修复

- `track_a_v3/pipeline_v3.py`：`table_ctx` 保留 `MatchBelief` 原始方向字段 `play_direction_raw` / `direction_status` / `direction_pending`（引擎继续用安全归一化方向，避免阻塞开局）。
- `tools/run_uno_agent_waydroid.py`：`_turn_block_lines` 严格按 `next_opponent` / `prev_opponent` 生成 `下家(左/右)`、`上家(左/右)`；当 `direction_pending` / `direction_status=="pending"` / 原始方向为 `unknown|pending` 时打印 `方向:待确认 | 左:X张 | 右:Y张`，不再误印逆时针。
- `table_context/extractor.py`：`format_battlefield_line` 同步支持 pending 与动态标注（既有非 pending 文案不变）。
- 验证：顺时针上下文输出 `方向:顺时针 ... 下家(左):4张 ... 上家(右):2张`；pending 输出 `方向:待确认 ... 左:5张 | 右:5张`；逆时针沿用 `下家(右) | 上家(左)`。

---

## 3. [P1] 用 `m002` 真实失败截图补齐 `LOSS` 识别模板

- 源截图：`runs/agent_auto_20261220_123002/matches/match_002/frame_result.png`（1706×960，实为第 2 名失败页，顶部灰底缎带 **`再试一次吧!`**，底部“点击跳过”）。该历史 match 目录仅有 `frame_result.png`，没有 `frame_leaderboard.png`（旧检测器当时判 UNKNOWN 未保存），故本轮从真实 `frame_result.png` 提取灰底缎带区域 `[x=495:1215, y=28:132]`（104×720）保存为新模板 `data/templates/result_loss_ribbon_1706x960.png`，未改动历史 run 目录。
- `runtime/ui_detectors.py` 修复：
  - 新增 `LOSS_RIBBON_TEMPLATE`；新增 `grey_top_center` 特征及低成本预筛（dark≥0.35、grey≥0.15、green_all<0.03、green_button<0.10，仅候选帧才做模板匹配，避免正常帧额外开销）。
  - 模板匹配 ≥0.80 判 `outcome=LOSS`、`is_result_page=True`、`is_leaderboard=True`、`settlement.outcome=LOSS`（数值字段仍全部 null，不猜测 OCR）。
  - 保留旧字段 `loss_draw_template_available=False`（DRAW 与 LOSS 未同时齐备，兼容既有测试），新增 `loss_template_available=True`、`draw_template_available=False`、`loss_template_score`、`win_template_score`。

### `LOSS` 模板验证结论（真实样本）

| 样本 | 判定 outcome | is_leaderboard | is_result_page | 模板分 / splash 分 / loss 分 |
|---|---|---|---:|---:|---|
| `123002/m002/frame_result.png`（真实 LOSS） | **LOSS** | True | True | 1.0000 / 0.0 / **1.0000** |
| `123002/m001/frame_result.png`（WIN splash） | WIN | False | True | 0.8509 / 0.8509 / 0.0 |
| `123002/m001/frame_leaderboard.png`（WIN LB） | WIN | True | True | 0.9262 / 0.0 / 0.0 |
| `114618/m001/frame_result.png`（WIN splash） | WIN | False | True | 0.9408 / 0.9408 / 0.0 |
| `114618/m002/frame_result.png`（WIN splash） | WIN | False | True | 0.9407 / 0.9407 / 0.0 |
| `u08_result_duo.png`（WIN LB） | WIN | True | True | 0.9896 / 0.0 / 0.0 |
| `u09_result_duo_stable.png`（WIN LB） | WIN | True | True | 1.0000 / 0.0 / 0.0 |
| `100707/frame_result.png`（WIN splash） | WIN | False | True | 1.0000 / 1.0000 / 0.0 |

- 全部既有 WIN 样本保持 `WIN` 且 `loss_template_score == 0`，无误判；`灰底 prefilter` 在 WIN 样本上也完全不触发。
- 未见过 `DRAW` 不猜测：遮盖 m002 顶部缎带后的图、全黑图、大厅样张均返回 `UNKNOWN` 且 `is_result_page=False`；`DRAW` 无模板仍走 `UNKNOWN`。
- 注：按红线不修改历史 `m002/match_record.json`；该文件仍为当时记录的 UNKNOWN，但重放同一 `frame_result.png` 现已正确判 `LOSS`，后续新 run 的结算/归档会自动记为 LOSS。

---

## 4. [P1/P2] 队友 `万能/万能+4` 伪协同清理与 `f154` 尾帧重复 `[战局]`

### 4.1 队友明牌协同排除万能

- 现场 `shadow_events.jsonl` 在 `12:31:00 f169`、`12:32:51 f505`、`12:33:42 f663`、`12:33:47 f676`、`12:34:07 f740`、`12:34:16 f764` 出现 `队友可接万能+4`（以及 `万能+4/万能+4`）等理由。
- 根因：`uno_engine/engine.py::_teammate_playable_after` 将所有 `tc.is_wild`（万能/万能+4）无条件视为可接牌，导致队友明牌的“同色/同牌面跟牌”协同分与理由被无颜色万能牌抬高。
- 修复：`_teammate_playable_after` 跳过 `tc.is_wild`，仅保留同色、同数字、同功能（skip/reverse/draw2）的明牌作为协同证据；队友颜色列表原本已过滤为四色，不含 WILD。
- 验证：队友明牌仅 `万能+4` 时，候选 `teammate_synergy=0`，理由不再出现 `队友可接万能+4`；队友明牌 `红4` 时仍保留 `红6/红5` 的 `teammate_synergy=35` 与 `队友可接红4`，真实协同不被破坏。

### 4.2 `f154` 动作尾帧重复 `[战局]`

- 原因：`f154` (`12:30:54`，`P 绿5`) 执行后约 0.6 秒，`f155` (`12:30:55`) 顶牌变为 `红1` 并推荐另一动作 `P 385 825`；旧去抖仅对“相同动作 key”做 1.5s 抑制，动作 key 变化即立即打印第二份 `[战局] 顶:红1`。
- 修复：`tools/run_uno_agent_waydroid.py` 新增短间隔 `TURN_BLOCK_MIN_GAP_S = 1.0`：相同动作仍需间隔 `1.5s` 才刷新；不同动作也需距离上次 `[战局]` 打印至少 `1.0s`，拦截出牌后尾帧重复快照，超过 1s 的真实新动作正常打印。
- 单测模拟：frame0-1 首个动作（顶 `绿1`）打印；0.4s 后尾帧动作（顶 `红1`）被拦截；>1.0s 后新动作（顶 `蓝2`）正常打印；总计 2 次 `[战局]`，无 `顶:红1`。

---

## 5. 修改/新增文件

- 修改：
  - `uno_engine/state.py`：`plus4_penalty_window` 三态字段与 from_dict 兼容。
  - `uno_engine/engine.py`：wild4 等待收敛到真实惩罚窗口；队友明牌协同排除 wild/wild+4。
  - `track_a_v3/pipeline_v3.py`：运行时 penalty 窗口/短保持窗口；table_ctx pending 方向原始字段；runtime-only 审计字段（离线 schema 不变）。
  - `runtime/ui_detectors.py`：LOSS 灰底缎带模板与预筛/判定/字段；保持 WIN、UNKNOWN DRAW 语义。
  - `table_context/extractor.py`：`format_battlefield_line` pending 方向显示。
  - `tools/run_uno_agent_waydroid.py`：`[战局]` 动态方向标签、pending `待确认`、短间隔 `[战局]` 去抖；新 audit 行记录 `active_seat` / `plus4_penalty_window`。
  - `tests/test_phase4_closure.py`：最小更新 f102 旧预期（现为稳定己方普通回合 D），f418 保留保守 N。
- 新增：
  - `data/templates/result_loss_ribbon_1706x960.png`（从真实 m002 LOSS 截图裁剪模板，720×104）。
  - `tests/test_phase9_hotfix_123002.py`（5 项定向测试，覆盖 P0/P1/P2 全部要求）。
  - `runs/phase9_hotfix_123002/keyframes/`（录屏抽帧证据）、`runs/phase9_hotfix_123002/eval_track_a_v31_phase9/`、本报告。

---

## 6. 验证结果

- **新增 Phase 9 测试**：`venv/bin/python -m pytest -q tests/test_phase9_hotfix_123002.py` → **5 passed**。
- **全量测试**：`venv/bin/python -m pytest -q tests` → **332 passed in 57.67s**。
- **Gold-43 / r02 语义零退化**（`tools/eval_track_a_v31.py --out-dir runs/phase9_hotfix_123002/eval_track_a_v31_phase9 --n-runs 100`，对照 `runs/phase6_tactical_upgrade/eval_track_a_v31_phase6/`，忽略 timing 键）：
  - Gold-43：43/43 样本，语义 diff **0**；指标同上：top strict 69.44%、action 97.22%、key hand 77.5%、color 100%。
  - r02：107/107 样本，语义 diff **0**；count 99.07%、DS>=7 wide 97.56%、aligned key 92.0%、top fused 74.7%。
  - 离线预测 schema 未新增字段（penalty/pending 新字段仅运行时 table_context 分支输出），Gold/r02 输出与基线逐字段一致。
- **100 次预热压测**：
  - compute P50/P95/P99 = **63.9 / 76.4 / 78.7 ms**（mean 64.9，max 79.1）。
  - total_with_decode P50/P95/P99 = **99.1 / 109.6 / 111.7 ms**。
  - VRAM：allocated 48.86 MB，max_allocated 63.57 MB，reserved **98.0 MB**，max_reserved 98.0 MB。
  - `compute_p95_under_100ms=True`、`vram_under_200mb=True`。
- **冻结标注 SHA256**：`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`（前后一致，未修改）。
- **红线确认**：未启动游戏、未发送真机 `adb input tap`、未调用付费 API；未改动历史 `runs/`、既有评测报告、原始 43 张截图、协议 v1.50。
