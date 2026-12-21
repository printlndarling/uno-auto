# Phase 8 精准收口报告（2026-12-20，真机验收 run `114618`）

## 0. 范围、基线与红线

- 基线真机验收：`runs/agent_auto_20261220_114618/`，`--auto-queue --max-games 2` 全闭环 **2 胜 0 负**（自动开局/回房重开/两局 WIN 判胜/方向追踪/对手选色盘零误抢/假 UNO 抑制均已通过）。录屏：`/home/darling/视频/Kooha/Kooha-2026-12-20-11-46-07.webm`。
- 本轮为离线复盘 + 代码/测试/报告收口：**未启动游戏、未发送任何真机 `adb input tap`、未调用外部付费 API**。
- 未修改冻结 Gold-43 `data/annotations/annotations.jsonl`（SHA256 保持 `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`）、原始截图、协议 v1.50、历史 `runs/` 与既有评测报告。
- 未改动已稳固的生命周期、防抢色盘（独立 C 冷却/归属）与战术主逻辑；改动集中在下述 P0/P1/P2 最小范围。
- 本轮所有新生成物仅写入 `runs/phase8_hotfix_114618/`（含 `keyframes/`、`eval_track_a_v31_phase8/` 与本报告）。

---

## 1. [P0] `frame=581` `DRAW_PLAY 万能+4` 立方体选色超时根因与修复

### 1.1 `taps.jsonl` 精确时序证据

来源：`runs/agent_auto_20261220_114618/matches/match_001/taps.jsonl`。

| 帧 | 动作 | 像素坐标 `(x,y)` | `mono` | `ts` | 说明 |
|---|---|---|---|---|---|
| 576 | 手牌 D 点击 | `(401,220)` | `598883.3555` | `11:49:32` | 选牌 |
| 581 | `draw_result_play_btn` 打出 | `(972,623)` | `598885.1918` | `11:49:33` | 抽牌结果弹窗点“打出” |
| 581 | `color_G` 选色 | `(852,420)` | `598885.8797` | `11:49:34` | 旧平面色盘点，y=420 偏低 |

- 打出 → 选色两次点击间隔：`598885.8797 - 598885.1918 = 0.6879 s = 687.9 ms`。
- `decision_trace.jsonl` frame581 规划：`tap(972,623) -> wait(color_select, <=3200ms) -> tap(852,420)`；执行结果 `ok taps=2 retry=False`（旧逻辑无落稳等待、无闭环校验、无补点）。
- `agent_audit.jsonl`：frame580–581 `draw_result`，`DRAW_PLAY` 顶牌 `万能+4` 有效色 `B`；点击后 cube 弹窗未关闭，直到超时自动选红。后续 frame601 `/c`：`CARD_PLAYED self 万能+4 effective_color R`（超时托管自动选红）。
- `agent_guard.jsonl`：当时无选色盘归属/冷却拦截，属于点击时机与落点问题而非防抢逻辑问题。

### 1.2 录屏抽帧时间线（`runs/phase8_hotfix_114618/keyframes/`、`keyframes_sheet_0317_0322.png`）

- `03:17`：抽牌结果弹窗（保存/打出）。
- `03:18`：点击“打出”后立方体开始展开（小方块旋转飞入）。
- `03:18.5`：旋转展开动画中（此时点击无效/易误触）。
- `03:19–03:21.5`：3D 立方体完全展开，四色面清晰可见。
- `03:21.5–03:22`：未命中颜色，出现超时红色高亮与提示“你已经超时1次 连续超时2次将进入托管状态”。
- 对照 `213018` 超时截图（`frame_000144_timeout.png`）：3D 立方体展开态与本次一致；旧 `color_G (852,420)` 位于立方体绿色面下缘接缝附近，留白仅约 36px，容易点偏/点到接缝。

结论：**687.9ms 间隔落在立方体展开动画早期，且旧平面 `color_G (852,420)` 偏低贴近接缝**，两者叠加导致选绿无效，立方体直到超时自动变红。

### 1.3 3D 立方体 `G/R/B/Y` 像素坐标核验

配色文件 `config/waydroid_buttons_1706x960.json`：保留原平面色盘 `color_R/color_G/color_B/color_Y` 完全不变（不影响平面轮盘与已有逻辑），新增立方体展开态专用坐标（`verified: true`）：

| 颜色 | 旧平面 norm / px | 新立方体 norm / px | 213018 体素采样 RGB | 114618 replay `kf_0319` 采样 RGB | 最小面内留白（213018 / replay） |
|---|---|---|---|---|---|
| R | (500,628) `(852,602)` | `color_cube_R` (500,600) `(852,575)` | [231,49,25] | [213,31,25] | 均居中（≥78px） |
| B | (442,526) `(754,504)` | `color_cube_B` (431,474) `(735,455)` | [42,132,207] | [48,134,199] | 均居中（≥78px） |
| G | (500,438) `(852,420)` | `color_cube_G` (494,370) `(842,355)` | [36,234,44] | [48,255,46] | 旧平面 G 仅 ~36px；立方体 G ~81–102px |
| Y | (558,527) `(951,505)` | `color_cube_Y` (572,450) `(975,432)` | [248,240,9] | [243,254,16] | 均居中（≥78px） |

- 坐标换算：`round(norm/1000*(dim-1))`，画布 1706×960；replay 关键帧 1722×958 按同比例映射核验。
- `color_cube_G` 从 y_norm 438 上移到 370（px y420→355），落在立方体绿色面中心，远离下缘接缝。

### 1.4 执行器修复（`runtime/waydroid_executor.py`）

仅针对弹窗选色点击（`PC` / `UPC` / `DRAW_PLAY 万能` / `DRAW_PLAY 万能+4`，被动等待 `wait_for_popup=="color_select"` 的内联颜色步骤），独立 `C` 快速路径未改：

1. **展开落稳等待**：`ExecutorConfig.color_select_settle_ms = 160.0`；点击颜色前 sleep，并尊重 `stop_fn`。
2. **立方体布局识别**：`_probe_popup_state()` 在 `color_select` 场景结合 `cube_color_select_candidate` / probe 的 `cube`/`is_cube` 标记判断 3D 立方体展开态，颜色步骤经 `_color_step_for_layout()` 切换为 `color_cube_R/G/B/Y` 坐标；非立方体仍用原平面坐标。
3. **闭环校验 + 最多一次补点**：点击颜色后等待 `color_select_verify_ms = 550.0`，再次探测仍是 `color_select`/cube 且未收到停止信号时，按立方体布局补点一次；记录 `color_select_settle` / `color_select_verify` / `color_select_retry` 到 guard 日志，`ExecutionResult.color_select_retry_count` 返回重试次数。补点同样经过 `_send_tap` 的 stop/融合/最短间隔/冷却保护。
4. 平面轮盘行为不变（默认坐标不变，单位测试确认旧 flat 坐标保持原值）。

---

## 2. [P1] 对手出万能时误报 `[事件] 选色 -> 绿(G)` 修复

### 2.1 现场证据

| 来源 | 时刻/帧 | 误报事件 | 实际画面 |
|---|---|---|---|
| match_001 | frame155 `11:47:11` | `COLOR_SELECTED right G` | audit f154–156 `color_select` 但 `top=unknown`；f160 normal `top=万能 eff=B`；f166 `CARD_PLAYED right 万能 B`（实际蓝） |
| match_002 | frame826 `11:50:55` | `COLOR_SELECTED left G` | audit f824–826 `color_select` `top=unknown eff=G`；f830 normal `top=万能 eff=Y`；f836 `CARD_PLAYED left 万能 Y`（实际黄） |
| `100707` | frame? `10:08:03` | `COLOR_SELECTED left G` | 对手实际出万能选黄 |

根因：`MatchTracker` 在 `scene=="color_select"` 时仅凭当前 `previous_effective==G` 连续帧计数就直接发出 `COLOR_SELECTED`，没有要求处于稳定的万能/万能+4 上下文；绿色桌面背景/万能飞入动画被误分类为选色画面即产生“提前约 3 秒的假选绿”。

### 2.2 修复（`runtime/match_tracker.py`）

- 新增 `_is_wild_label()`（含“万能”或 `wild`）。
- 仅当 `color_select` **且** 当前/上一稳定顶牌为 `万能`/`万能+4`（wild 上下文）**且**连续达到 `confirm_frames` 时，才发出 `COLOR_SELECTED`；否则重置 pending/streak，非 `color_select` 帧清空 `_emitted_color`。
- 保留稳定万能后真实选色事件能力（单测：`top=万能` + 稳定 `color_select` 仍发一次 `COLOR_SELECTED B seat=right`，不重复）。

---

## 3. [P1] 开局初始牌事件与首发超时风险加固

### 3.1 现场与风险

- 历史两局均为后手：match_001 frame68 `11:46:42` 进入 IN_MATCH 顶牌 `红0`，但无任何开局初始牌事件，首事件直到 frame86 `right 红9`；match_002 frame712 `11:50:18` 顶牌先误读 `蓝8` 后 frame742 修正为 `蓝6`，旧逻辑把修正后的 `蓝6` 作为 `CARD_PLAYED seat=top` 归给队友（G2 `f747` 类污染）。
- 若开局系统翻牌后立即轮到我方先手（此前未录制场景），终端没有初始牌日志、方向 pending 时决策/防污染可能卡住，直到超时自动出牌。

### 3.2 修复

1. **开局初始牌事件**（`runtime/match_tracker.py`）：进入开局阶段后，在首个有效稳定顶牌帧记录一次 `OPENING_CARD`（`card/top_card/effective_color/color`），仅发一次；终端格式化（`tools/run_uno_agent_waydroid.py`）输出 `[事件] 开局 初始牌 <card>`。
2. **G2 式初始牌修正防误归属**（`match_tracker._commit_seat`）：开局阶段 `played_counts.total == 0` 时，若 `top` 顶牌由初始牌修正为另一张、且当前 seat 不是 `top` 的合法后继方向，则视为顶牌识别修正，不生成 `CARD_PLAYED`（也不生成假 `PLAYER_DREW`/`COLOR_SELECTED`）。
3. **pending 方向不再阻塞自方先手**（`track_a_v3/pipeline_v3.py`）：tracker 快照仍保留 `play_direction="unknown"` / `direction_pending=True` 供诊断，但构造 `table_ctx` 时对未知方向做安全归一化 `ccw`，保证 `active_seat==self`、手牌已浮出合法牌时引擎可正常给出 P/UP 决策。
4. **跨局事件游标修复**（`pipeline_v3.py`）：匹配重置后 `last_event_id` 回落（新局从 1 开始）时重置本地已读游标，避免新局开局事件被上一局高 ID 吞掉。
5. **自方先手开局超时根因**（`tools/run_uno_agent_waydroid.py`）：开局前（尚未进入 IN_MATCH）的普通帧可能已让 `StabilityDebouncer` 锁定，进入 IN_MATCH 后同一动作被判定 `recommend=False` 而一直不执行直到超时；现于 `lc_info["entered_match"]` 时 `debouncer.unlock("entered_match")`，下一帧即可重新推荐并正常出牌（单测验证自动循环实际执行且 0 超时）。

---

## 4. [P2] 决策快照顶牌保真与对手手牌计数偏差汇总

### 4.1 DRAW_PLAY / DRAW_KEEP 弹窗不覆盖 `[战局] 顶:`

- 现场：f193/f238/f581/f894 等弹窗帧 `draw_result` 中，刚抽到的弹窗牌被打印成桌面顶牌（如 f193 弹窗蓝2 覆盖先前 normal 蓝8；f238 蓝1 覆盖 蓝+2；f581 万能+4；f894 绿禁止），容易让复盘误读桌面顶牌/有效色。
- 修复（`tools/run_uno_agent_waydroid.py`）：`run_agent` 每帧在 normal/uno_two_cards/plus2_stack 场景且顶牌有效时缓存 `last_desktop_top` / `last_desktop_eff`；`_turn_block_lines(..., desktop_top, desktop_eff)` 在 `scene=="draw_result"` 且已有桌面顶牌缓存时，用缓存的桌面顶牌/有效色打印 `[战局]`，不让弹窗牌覆盖。仅影响终端快照展示，不影响决策与引擎输入。

### 4.2 对手手牌计数偏差汇总（只汇报，不改检测模型）

从 `matches/match_001|match_002/match_events.jsonl` 的 `hand_counts` 轨迹可观察到对手手牌数存在 ±1–2 抖动：

- **G1 / match_001**：`left` 在 4–7 间波动，多个出牌事件出现反向或不回落的计数（如 f97 `left 6→7` 且 `self 7→6`、f113 `left 7→6`、f133 `left 5→6`、f391 `self 3→5` 受罚+2、f263 `top 5→7` 蓝+2）；与用户抽帧目视“G1 `左:8→7` 实际约 5 张”一致，追踪值系统性偏高并伴随往复跳动。`self` 与 `top` 也在惩罚/摸牌帧出现 1–2 张级跳变。
- **G2 / match_002**：开局 f742 `top 7→6`（实际事件 `right 红2`）、f747 类顶牌修正；中盘 `self 6→8`（绿+2 惩罚）、`self 8→9`（f806）以及 `right/top/left` 在 3–6 间 ±1 波动（如 f759 `self 7→6/right 4→5`、f774 `top 6→5`、f815 `right 4→3`）。
- 原因：背牌重叠/遮挡、出牌与摸牌/加牌惩罚动画的过渡帧、初始 7 张牌检测边界噪声叠加。计数仅用于信息展示/辅助信念，不影响本轮已验证的出牌/防误抢/选色闭环；**本轮不做高风险检测模型/阈值改动**，留待后续单独评估。

---

## 5. 修改文件与测试

### 5.1 修改/新增

- `config/waydroid_buttons_1706x960.json`：新增 `color_cube_R/G/B/Y`（verified），旧 flat 坐标不变。
- `runtime/waydroid_executor.py`：立方体坐标选择、`settle 160ms`、`verify 550ms` 闭环校验 + 最多一次补点、结果计数 `color_select_retry_count`、guard 日志。
- `runtime/match_tracker.py`：`OPENING_CARD` 开局事件、wild 上下文约束的 `COLOR_SELECTED`、G2 式初始牌修正防误归属。
- `track_a_v3/pipeline_v3.py`：`table_ctx` 未知方向安全归一化、跨局 event_id 游标重置。
- `tools/run_uno_agent_waydroid.py`：`[事件] 开局 初始牌` 格式化、`entered_match` 解锁 debouncer、弹窗帧保留桌面顶牌展示。
- `tests/test_phase8_hotfix_114618.py`（新增 8 项测试）：P0 立方体坐标/平面不变/RGB 核验；settle+cube 坐标+一次补点；校验已关闭不补点；停止信号不补点；对手万能假绿抑制与稳定万能真实选色；开局初始牌事件+自方先手引擎决策；G2 式初始牌修正不归属队友；自方先手自动循环执行不超时；弹窗快照保留桌面顶牌。
- 为适配新闭环行为，最小更新既有测试中的旧静态 probe/旧平面坐标预期：`tests/test_phase6_belief_tactical.py`、`tests/test_phase7_replay_fixes.py`、`tests/test_phase4_closure.py`、`tests/test_phase4_hotfix_200804.py`、`tests/test_phase5_diag_213018.py`、`tests/test_agent_executor_real_rules.py`（状态化 probe 在颜色坐标点击后关闭，不削弱生产校验/补点逻辑）。

### 5.2 验证结果

- **新增 phase8 测试**：`venv/bin/python -m pytest -q tests/test_phase8_hotfix_114618.py` → **8 passed in 0.28s**。
- **全量测试**：`venv/bin/python -m pytest -q tests` → **327 passed in 50.71s**。
- **Gold-43 / r02 语义零退化**（离线 `tools/eval_track_a_v31.py --out-dir runs/phase8_hotfix_114618/eval_track_a_v31_phase8 --n-runs 100`，对照 `runs/phase6_tactical_upgrade/eval_track_a_v31_phase6/`，忽略 timing 键）：
  - Gold-43：43/43 样本，语义 diff **0**。
  - r02：107/107 样本，语义 diff **0**。
  - 指标与基线一致：Gold top strict 69.44%（除去 G07/G09 67.65%）、action 97.22%、key hand 77.5%、color 100%；r02 count 99.07%、ge7 97.56%、aligned key 92.0%、top fused 74.7%。
- **性能/显存**（`latency_vram_benchmark.json`，n=100）：
  - compute P50 / P95 / P99 = **63.9 / 77.7 / 79.1 ms**（mean 65.1，max 79.8）。
  - total_with_decode P50 / P95 / P99 = **99.7 / 111.9 / 112.5 ms**。
  - VRAM：allocated 48.86 MB，max_allocated 63.57 MB，reserved **98.0 MB**，max_reserved 98.0 MB。
  - flags：`compute_p95_under_100ms=True`、`total_with_decode_p95_under_150ms=True`、`vram_under_200mb=True`。
- **冻结标注 SHA256**：`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`（未变）。
- **红线确认**：未启动游戏、未发送真机 adb 点击、未调用付费 API、未修改冻结标注/原始截图/协议 v1.50/历史 runs 与既有评测报告。

---

## 6. 已知限制与后续建议

1. **开局首帧顶牌识别仍可能误读**：如 G2 现场 frame712 将初始牌误读为 `蓝8`、后续修正 `蓝6`。本轮修复保证初始牌事件存在、修正不误归属为队友出牌、不产生假 lack，且自方先手不再因 pending 方向/debouncer 卡死；但视觉识别本身的误读率未在本轮改动。若后续重录自方先手局，建议同时核对 `[事件] 开局 初始牌` 与首帧真实桌面牌。
2. **对手手牌计数偏差**（见 §4.2）仍在，来源为背牌遮挡与惩罚动画过渡帧；本轮按约定仅汇总、不做高风险检测改动。
3. **立方体选色补点**最多一次、校验等待 550ms；若未来真机出现展开动画明显慢于当前录屏或点选无响应，可观察 `agent_guard.jsonl` 中 `color_select_verify`/`color_select_retry` 日志后再微调时序，不建议盲目放大固定等待。
4. 本轮未做真机回归；P0/P1/P2 行为由离线回放帧坐标核验、状态化离线单测与既有真机 log 复核覆盖，建议下一轮真机验收重点确认 `frame=581` 类抽牌弹窗打出万能/万能+4 的选色闭环与自方先手开局日志。
