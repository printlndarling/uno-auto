# Phase 16 定向根治报告（队友 `+2` 后 5/5 超时/延迟 4s 卡死）

- 真机验收日志：`runs/agent_auto_20261220_203428/`（5 局 4 胜 1 负、胜率 80%、UNKNOWN=0）；对照上一轮 `runs/agent_auto_20261220_195833/`（3 胜 2 负）。
- 严格红线：未修改冻结 `data/annotations/annotations.jsonl`、原始 43 张截图、协议 v1.50、历史 `runs/` 与既有报告；未改识牌模型/权重、选色、贝叶斯质疑与主生命周期；未启动游戏、未发送任何真机 `adb input tap`、未调用外部付费 API。
- 冻结标注 SHA256（前后一致）：`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`
- 说明：用户给出的 `matches/match_00X/agent_audit.jsonl` 路径在本轮 run 中不存在；实际逐帧审计在顶层 `runs/agent_auto_20261220_203428/agent_audit.jsonl`，通过 `frame_idx`/`ts` 与 `matches/match_00X/decision_trace.jsonl`、`match_events.jsonl` 关联。`agent_summary.json` 的 `timeouts=0` 指执行层 `popup_timeout`，并非游戏倒计时超时；本报告中的 4 次超时均来自逐帧 `plus2_auto_penalty_wait` 静默等待至游戏倒计时结束。

## 0. 结果速览

| 项目 | 结果 |
|---|---|
| 全仓 `pytest tests -q` | **387 passed in 81.24s**（Phase17 基线 381 + 新增 6 项 Phase16 测试） |
| 新增回归测试 | `tests/test_phase16_plus2_timeout_203428.py`（6 项） |
| 修改代码 | `track_a_v3/pipeline_v3.py`（仅运行时 `resolve_plus2_by_float_truth` / `resolve_plus2_penalty_window` 及调用点；未改 `uno_engine/engine.py`） |
| 离线评测 | `runs/phase16_plus2_timeout_203428/eval_track_a_v31_phase16_203428/` |
| Gold-43 | top `0.6944` / excl `0.6765` / action `0.9722` / key `0.775` / color `1.0` |
| r02 | count `0.9907` / ge7 `0.9756` / aligned_key `0.92` / top `0.747` |
| 语义回归 | 相对 Phase17 eval：Gold-43 43 行、r02 107 行、`gold_summary.json` / `r02_summary.json` 排除耗时字段后 **0 差异** |
| compute 延迟 | P50/P95/P99 = **65.5 / 78.6 / 81.2 ms**（P95 < 100 ms） |
| with_decode 延迟 | P50/P95/P99 = 101.1 / 114.0 / 117.0 ms |
| VRAM | reserved = **98.0 MB**，max_reserved = 98.0 MB（< 200 MB） |

## 1. [P0] 5 段超时/延迟逐帧审计

`agent_audit.jsonl` 不记录逐帧 `floated_cards` 列表，仅记录 `floated_count`；下表的浮牌标签由 `decision_trace.jsonl` 的 `hand_slots/floated_legal_cards`、前后 `match_events.jsonl` 手牌序列与用户现场描述重建。

| 段 | 时间 / 帧 | scene | gate_operable | active_seat | top_card | floated_cards (count) | plus2_stack_active | plus2_penalty_window | action_kind | reason | blocked / 结果 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 195833 m001 G1（对照） | `19:59:32–19:59:39` f141–f159（19 帧 stable self） | normal | true | self | 红+2 (R) | `万能` (1) | true | null | N | `plus2_auto_penalty_wait` | 无执行；f160–f161 超时后非 operable 两帧才由 `Plus2StateTracker` 清 `plus2_stack_active=false`，f162 才出 `PC 万能` 已晚 |
| 203428 m001 G1 | `20:35:31–20:35:40` f153–f175（f154–f175 22 帧 stable self） | normal | true | f153 top → self | 绿+2 (G) | `万能+4`, `绿Reverse` (2) | true | null | N | `plus2_auto_penalty_wait` | 无执行；f176 `gate_operable=false`，f177 `plus2_stack_active=false` 时已超时；`match_events` f188 记录系统代出 `self 绿Reverse` |
| 203428 m001 G2 | `20:36:57–20:37:00` f358–f367（f360–f367 8 帧 stable self） | normal | true | f359 top → self | 蓝+2 (B) | `蓝0`, `蓝3`, `蓝3` (3) | true | null | N | `plus2_auto_penalty_wait` | 无执行约 4s；f368–f369 超时后才 `plus2_stack_active=false`；f371 `20:37:02` 才执行 `P 504 810 蓝3`，游戏已弹超时横幅 |
| 203428 m004 | `20:42:48–20:42:57` f1213–f1235（f1214–f1235 22 帧 stable self） | normal | true | f1213 top → self | 红+2 (R) | `红8` (1) | true | null | N | `plus2_auto_penalty_wait` | 无执行；f1236–f1237 超时后 `plus2_stack_active=false`；f1238/f1240 输出 `UP 红8` 但 `stable=false` 未点击，f1242 画面已转 `红8`（系统代出） |
| 203428 m005 | `20:45:00–20:45:09` f1540–f1562（f1542–f1562 21 帧 stable self） | normal | true | f1540 top → self | 绿+2 (G) | `绿禁止` (1) | true | null | N | `plus2_auto_penalty_wait` | 无执行；f1563–f1564 超时后 `plus2_stack_active=false`；f1565/f1567 `P 绿禁止` 均 `stable=false` 未点击；`match_events` f1575 记录系统代出 `self 绿禁止` |
| 对照：m002 | `20:38:44` f617–f619 | normal | true | top → self | 红+2 (R) | `万能+4`, `红5`, `蓝+2` (3) | **false** | null | P | `tactical_midgame_number` | f619 正常执行 `P 红5`；因 tracker 在该时刻已判 settled |
| 对照：m004 | `20:42:32` f1172–f1173 | normal | true | top → self | 绿+2 (G) | `绿2`, `绿4`, `绿5` (3) | **false** | null | P | `tactical_midgame_number` | f1173 正常执行 `P 绿4`；同样因 tracker 已判 settled |

### 共同根因

5/5 全部命中同一模式：**队友（top）打出 `+2` → 旁家吃 `⊘+2` 跳过 → 桌面顶牌仍为 `+2` → 轮到己方且己方无 `+2`、但 UI 已按普通回合上浮非 `+2` 牌**。运行时存在两个叠加缺陷：

1. **`resolve_plus2_by_float_truth` 证据门槛过窄**（`track_a_v3/pipeline_v3.py`）：
   - 旧逻辑要求 `len(slots) >= 4`，因此 2 张手（m004 `红8`）、3 张手（m001 G2 `蓝0/蓝3/蓝3`、m005 `绿禁止`）全部被拒绝；
   - 旧逻辑要求浮牌“全非万能”或“全万能/万能+4”，因此 m001 G1 5 张手的**混合浮牌**（`万能+4 + 绿Reverse`）被拒绝（该限制原本用于保护 Gold g19 的 3 张小手牌布局误浮）。
   - 结果 `plus2_stack_active` 保持 `true`，`_legal_candidates` 在 `top.kind=="draw2" and not plus2_settled` 时只允许手牌 `draw2`；己方无 `+2` → `legal` 为空 → `decide()` 输出 `N / plus2_auto_penalty_wait`。
2. **`plus2_penalty_window` 在浮牌场景永不切 `False`**：
   - 旧 `resolve_plus2_penalty_window` 只在 `floated_count == 0` 且连续 2 个 operable/self/normal 稳定帧时才从 `None → False`；本场景 `floated_count >= 1`，因此整个等待期一直为 `null`。
   - 于是只能等游戏倒计时超时后出现 `gate_operable=false` 的非己方帧，`Plus2StateTracker` 的 `other_turn_frames >= 2` 才把 `plus2_stack_active` 翻成 `false`；这就是 m001 G2 空耗约 4s、其余 3 段拖到彻底超时的直接原因。

### 修复（最小运行时改动）

修改 `track_a_v3/pipeline_v3.py`：

- `resolve_plus2_by_float_truth`：在满足 `plus2_active is True`、顶牌为 `draw2`、`gate_operable`、`scene in normal/plus2_stack/uno_two_cards`、**无 `+2` 徽章**、`floated_count > 0`、所有浮牌标签可识别且**无浮牌 `+2`** 的前提下：
  - 浮牌**全部为非万能普通/功能牌** → 不再要求 `len(slots)>=4`，任意手牌张数均返回 `(False, True)`（覆盖 m004/m005/m001 G2 及原 212805）；
  - 浮牌**全部为万能/万能+4** → 保持原 `len(slots)>=4` 条件（覆盖 195833 G1）；
  - 浮牌为**万能 + 普通/功能混合** → 仅 `len(slots)>=5` 时允许（覆盖 m001 G1 5 张手）；3 张 Gold g19、4 张混合保护样本、未知标签浮牌、浮牌 `+2`、`badge_visible=True`、非 operable、动画、零浮牌继续保持 `(True, False)` 严格等待。
- `resolve_plus2_penalty_window`：新增可选参数 `float_truth_resolved: bool = False`；当顶牌为 `draw2`、无徽章、`gate_operable`、`active_seat=="self"`、场景合法且（`floated_count==0` 或 `float_truth_resolved=True`）时累计稳定帧，连续 2 帧返回 `False`。调用点传入 `float_truth_resolved=bool(plus2_resolved_by_float_truth)`。这样第 1 个稳定浮牌证明帧 `plus2_stack_active` 即为 `False`、引擎立即出牌，第 2 帧 `plus2_penalty_window` 也显式落 `False`，不再空耗 4s；真实待罚（徽章可见或非证明帧）保持 `True/None` 与 `N / plus2_auto_penalty_wait`。
- `uno_engine/engine.py` 无需修改：`_legal_candidates` / `decide()` 对 `plus2_stack_active is False` 或 `plus2_penalty_window is False` 的已结算回合原本就会走普通匹配并优先选择上浮合法牌。

### 修复前后离线回放

基于各段实际手牌标签与浮牌集合重建 `GameState`（浮牌索引按审计 `floated_count` 与附近 trace/事件还原），修复前/后结果如下：

| 样本 | 修复前 `float_truth` | 修复前 `decide()` | 修复后 `float_truth` | 修复后 `decide()` |
|---|---|---|---|---|
| 203428 m001 G1 f154 | `(True, False)` | `N / plus2_auto_penalty_wait` | `(False, True)` | `P 绿Reverse`（`tactical_midgame`；另可 `PC 万能+4`） |
| 203428 m001 G2 f360 | `(True, False)` | `N / plus2_auto_penalty_wait` | `(False, True)` | `P 蓝3`（`tactical_midgame_number`） |
| 203428 m004 f1215 | `(True, False)` | `N / plus2_auto_penalty_wait` | `(False, True)` | `UP 红8`（`tactical_midgame_number`，2 张手出后剩 1 张触发 UNO 前缀） |
| 203428 m005 f1542 | `(True, False)` | `N / plus2_auto_penalty_wait` | `(False, True)` | `P 绿禁止`（`tactical_midgame`） |
| 195833 m001 G1 f141 | `(False, True)`（Phase17 已修） | `PC 万能` | `(False, True)` | `PC 万能`（无回归） |
| Gold-43 g19（3 张 `万能/红4/黄1`，浮 2） | `(True, False)` | `N / plus2_auto_penalty_wait` | `(True, False)` | `N / plus2_auto_penalty_wait`（保持严格） |
| 4 张混合保护样本 | `(True, False)` | `N / plus2_auto_penalty_wait` | `(True, False)` | `N / plus2_auto_penalty_wait`（保持严格） |
| 203428 m001 `20:35:51` 类真实待罚（方片可见 `+2` 徽章） | `(True, False)`（badge guard） | `N / plus2_auto_penalty_wait` | `(True, False)`（badge guard） | `N / plus2_auto_penalty_wait`（不误点 P/D） |

`plus2_penalty_window` 回放：对 m001 G2 类浮牌 3 张、无徽章、稳定 self 帧，修复前首帧与后续均为 `None`；修复后第 1 帧 `(streak=1, window=None)`、第 2 帧 `(streak=2, window=False)`，且第 1 帧 `plus2_stack_active=False` 已让引擎直接出牌。

## 2. [P2] m003 `f975` `接受加牌` 前顶牌瞬时误记为 `黄Reverse`（仅记录）

- `agent_audit.jsonl` / `decision_trace.jsonl`：f970–f973 `scene=normal`, `top_card_label=万能+4`（`effective_color=Y`，为刚才 `万能+4 -> Y` 的选择色）；f974–f975 `scene=challenge_prompt`, `top_card_label=黄Reverse`, `effective_color=Y`；f976 弹窗关闭后立即恢复 `top_card_label=万能+4`。
- `shadow_events.jsonl` f975：`top_det={"mode":"yolo","found":false,"score":null,"box_abs":null,"crop_box":[730,310,320,320]}`。即 `challenge_prompt` 弹窗面板遮挡顶部弃牌堆，YOLO top-card 定位器未检出（`found=false`），管线回退到固定中央 crop `TOP_V2_CROP_BOX`（512/320 方形区域）做顶牌分类；分类头在弹窗按钮/图标图形上瞬时误判为 `黄Reverse`，有效色仍沿用 `wild4 -> Y`。
- 影响：`challenge_prompt` 的决策只使用持久化的 `queried_color=B` 与质疑策略，不依赖瞬时 `top_card_label`；`update_plus4_challenge_history` 也明确在 `challenge_prompt` 帧冻结历史查询色。f975 正常执行 `CHALLENGE_DECLINE -> P 374 719 (接受加牌)`，f976 恢复 `万能+4`，无错误动作。属弹窗遮挡+定位 miss 的瞬时误读，本轮不改模型/检测。

## 3. [P2] 两个新弹窗样本留存位置与后续补模板建议（仅记录）

本轮原始逐帧 RGB 仅保存在内存用于推理，落盘截图 `frame_*_rec.png` 只在推荐/执行帧保存；两处弹窗期间均无推荐执行，因此**没有对应截图文件**，且 `detect_blocker_popup` 未将白色/蓝色对话面板判为 `unknown_popup`（表现为 `scene=round_end` / `animation` 安全等待，未误点击）。

| 样本 | 时间 / 帧（审计） | 生命周期 / scene / reason | 画面内容 | 抓图位置与建议 |
|---|---|---|---|---|
| 开局每日 50 场剩余提示 `消息 [确认]` | `20:34:40–20:34:44` f27–f37（11 帧） | `MATCHMAKING` / `round_end` / `endgame_timeup_guard`，gate=false, hand0, top unknown | 中央 `消息` 蓝色对话面板，底部单按钮 `确认` | 下次 run 在 `lifecycle_state in (MATCHMAKING, WAITING_IN_LOBBY)` 且 `scene=="round_end"` 连续 ≥2 帧时保存整帧 + `popup` ROI `[380,440,951,361]` 到 `matches/<match>/frame_popup_daily_limit.png`；模板候选 `[确认]` 按钮及标题区域，目标 `data/screenshots/ui/uno_duo_u10_daily_limit_popup.png` |
| G1 局后队友 `邀请 [忽略][接受]` | `20:37:35–20:37:55` f447–f496（50 帧） | `POST_MATCH_RESULT` / `round_end` / `endgame_timeup_guard`，gate=false, hand0 | 结算后队友邀请弹窗，底部双按钮 `忽略` / `接受` | 下次 run 在 `POST_MATCH_RESULT` 且 `scene=="round_end"` 持续 ≥3 帧时保存整帧 + 中央面板 ROI（当前 `popup=(380,440,951,361)` 可能偏上，建议扩展 `[350,380,1000,480]`）到 `matches/match_001/frame_popup_invite.png`；模板候选 `[忽略]`、`[接受]` 及邀请标题，目标 `data/screenshots/ui/uno_duo_u11_teammate_invite.png` |

建议后续补模板后仅在白名单按钮坐标可验证时点击（`确认` / `接受` / `忽略` 均先 OCR/模板双确认，未匹配继续安全等待），本轮不新增弹窗点击路径。

## 4. 变更文件

- `track_a_v3/pipeline_v3.py`：`resolve_plus2_by_float_truth` 放宽 2/3 张手非万能浮牌与 5+ 张手混合浮牌放行；`resolve_plus2_penalty_window` 增加 `float_truth_resolved` 输入并在连续 2 稳定己方帧切 `False`；调用点传入浮牌证明标志。
- `tests/test_phase16_plus2_timeout_203428.py`：6 项 Phase16 回归测试（5 段观测场景、g19/真实待罚/4 张混合/未知浮牌/带徽章保护、窗口 2 帧切 False、引擎输出、首帧无 4s 延迟）。
- `runs/phase16_plus2_timeout_203428/report.md`、`runs/phase16_plus2_timeout_203428/eval_track_a_v31_phase16_203428/`：本报告与离线评测结果。
