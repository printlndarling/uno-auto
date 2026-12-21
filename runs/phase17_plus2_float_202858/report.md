# Phase 17 定向排查与修复报告（G1 红+2 仅万能上浮卡死 + 2 项 P2 核对）

- 验收日志：`runs/agent_auto_20261220_195833/`（5 局 3 胜 2 负，UNKNOWN=0；Phase15 修复已真机验证，未回退）
- 严格红线：未修改冻结 `data/annotations/annotations.jsonl`、原始截图、协议 v1.50、历史 `runs/` 与既有报告；未改模型/权重；未启动游戏、未发送真机 `adb input tap`、未调用外部付费 API。
- 冻结标注 SHA256（前后一致）：`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`

## 0. 结果速览

| 项目 | 结果 |
|---|---|
| 全仓 `pytest tests -q` | **381 passed in 79.94s**（Phase16 基线 376 + 新增 5 项 Phase17 测试） |
| 新增回归测试 | `tests/test_phase17_plus2_wild_float_202858.py`（5 项） |
| 修改代码 | `track_a_v3/pipeline_v3.py`（仅运行时 `resolve_plus2_by_float_truth` / 调用点） |
| 离线评测 | `runs/phase17_plus2_float_202858/eval_track_a_v31_phase17/` |
| Gold-43 | top `0.6944` / excl `0.6765` / action `0.9722` / key `0.775` / color `1.0` |
| r02 | count `0.9907` / ge7 `0.9756` / aligned_key `0.92` / top `0.747` |
| 语义回归 | 相对 Phase16 eval：Gold-43 43 行、r02 107 行、各 summary 排除耗时字段后 **0 差异**（原始差异仅 `wall_ms` / `drawn_card_info.ms`） |
| compute 延迟 | P50/P95/P99 = **64.6 / 76.1 / 80.5 ms**（P95 < 100 ms） |
| with_decode 延迟 | P50/P95/P99 = 101.4 / 116.3 / 121.7 ms |
| VRAM | reserved = **98.0 MB**，max_reserved = 98.0 MB（< 200 MB） |

## 1. [P0] G1 m001 `19:59:32–19:59:44` 静默超时根因与修复

### 现场逐帧（`agent_audit.jsonl`）
- `f137`：`scene=animation`，`top=unknown`，`active_seat=top`，`action=N`。
- `f138`：`scene=normal`，`top=红+2`，`effective=R`，`hand_count=6`，`floated_count=1`，`gate_operable=false`，`plus2_stack_active=true`。
- `f139–f159`：`scene=normal`，`top=红+2`，`effective=R`，`floated_count=1`，`gate_operable=true`，`active_seat` 从 `top` 稳定到 `self`；`plus2_stack_active=true`，`plus2_penalty_window=null`，`action_kind=N`，`reason=plus2_auto_penalty_wait` 连续 **21 帧**（约 9s），debouncer 无动作可推荐，形成约 12s 静默直到超时。
- `f160`：`gate_operable=false` 且 `top=红+2`，`Plus2StateTracker.other_turn_frames` 凑满 2 帧后 `plus2_stack_active=false`；`f162` 才首次输出 `PC 万能 -> B`，但已错过行动窗口。
- 关键：该回合顶牌 `红+2` 已结算，手牌无红牌，**只有 `万能` 上浮**；按规则 `+2` 只在“待罚叠加”时限制只能出 `+2`，已进入普通己方回合后 `万能` 合法。

### 根因
`track_a_v3/pipeline_v3.py::resolve_plus2_by_float_truth` 原来只接受“多张手牌且上浮牌全部为**非万能、非+2**”的浮牌证据；代码显式排除了任何含 `万能` 的上浮。G1 是 6/7 张多牌手且**唯一上浮牌就是 `万能`**，因此该运行时证据被拒绝，`plus2_stack_active` 仍为 `True`，引擎 `_legal_candidates` 在 `+2` 未结算分支只允许 `+2`（手牌无 `+2`）→ legal 为空 → 输出 `plus2_auto_penalty_wait (N)`。

### 修复（最小范围，运行时路径）
- `resolve_plus2_by_float_truth`：
  1. 新增可选参数 `badge_visible: bool = False`；调用点传入 `gate.flags["plus2_effect_badge"]`。存在己方 `+2` 徽章时一律不覆盖。
  2. 在原有 `len(slots) >= 4`、所有上浮标签可识别、且无 `+2` 上浮牌、`gate_operable` + 普通场景的前提下，允许两种证明：
     - 上浮牌全部为非万能牌（原 212805 规则，不变）；
     - 上浮牌全部为 `万能` / `万能+4`（新增 G1 f141 规则）。
  3. 仍严格拒绝：Gold-43 g19 的 3 张手牌（`len(slots)<4`）、`万能 + 红4` 混合上浮、带 `+2` 徽章、非 `gate_operable`、动画帧、`+2` 牌上浮、零上浮帧。
- 解析成功后 `plus2_stack_active=False` 进入引擎，`decide()` 正常输出 `PC 万能 -> <合理颜色>`，不再等待旧 `+2` 规则；真实待罚回合仍输出 `N / plus2_auto_penalty_wait`，Gold-43 离线单帧 `plus2_stack_active=None` 路径不受影响。
- 验收测试：`tests/test_phase17_plus2_wild_float_202858.py` 覆盖 7 张手牌仅 `万能` 上浮 / 仅 `万能+4` 上浮 → `(False, True)`；g19 3 张、混合浮牌、`badge_visible=True`、非 operable、animation、`+2` 浮牌 → 保持 strict；引擎在已结算状态输出 `PC 万能`，真实待罚（window None/True）仍 `N`。

## 2. [P2] m002 `f593` 未打印 `PENALTY_COUNT_GUARD` 的原因

- 确认与 `baseline < 2` 有关：`arm_penalty_count_guard` 明确要求 `baseline >= 2`，否则直接返回 `False` 且不发事件。
- m002 决策 trace 中 `f569` 与 `f593` 的 `table_context.opponent_counts` 均为 `{"left": 3, "right": 1}`；`match_events.jsonl` 中 `turn_seq=33` 时 `card_counter.hand_counts.right=1`。己方 `UPC 万能+4 -> B` 在 `f593` 执行，追踪器在 `f603` 提交 `CARD_PLAYED(self, 万能+4)` 时 `right` 的已知基线为 `1`（<2），故按设计跳过布防，不发 `PENALTY_COUNT_GUARD`。
- 该守卫目的是防止 `baseline>=2` 的密集手牌被检测成 `1` 造成假下家威胁；本次右家已确定 1 张，后续质疑失败吃 `+6` 是计数上升，不存在“高基线塌缩到 1”的误判风险，因此不新增事件也不改 Phase15 的守卫条件。

## 3. [P2] m005 `f1597/f1616` 中 `蓝2`/`蓝9` 被标 `(浮)` 的原因（仅记录，不改模型）

- `f1597`（顶牌 `红5`，有效色 `R`）检测框：
  - `万能`：`visible_box=[614,614,84,338]`，中心 `float_cy_norm=815.1`，`h=338`；
  - `蓝2`：`visible_box=[942,613,84,338]`，中心 `814.1`，`h=338`；
  - `蓝9`：`visible_box=[1022,608,217,347]`，中心 `813.5`，`h=347`（宽度 217 明显为相邻/并框膨胀框）；
  - 其余 `黄4/黄8/绿7` 的 `h=218~226`、中心 `872~878`，未上浮。
- `f1616`（顶牌 `黄7`，有效色 `Y`）同理：`绿7/蓝2/蓝9` 的 `h=337~345`、中心 `814~819`；`黄4/黄8` 的 `h=211~224`、中心 `876~882`。
- 触发的规则：`annotate_hand_floats` 的绝对几何阈值 `center_y <= 850` 且 `height >= 250`（`HAND_FLOAT_ABS_CY_MAX=850` / `HAND_FLOAT_ABS_H_MIN=250`）。`蓝2/蓝9` 的检测框高度被拉高到约 338–347px（与浮起牌高度相同）且中心 y≈814，因此被几何标注为 `(浮)`；同时 `clickable_y=813~815 <= HAND_HIGHLIGHT_Y_NORM_MAX=845` 也标为 `highlighted=true`。
- 实际不影响出牌合法性：引擎随后按顶牌/有效色过滤，`f1597` 的 `floated_legal_cards=["万能"]`、`f1616` 的 `floated_legal_cards=["绿7"]`，`蓝2/蓝9` 未被当作可出牌；本轮按要求不改检测模型，仅记录该几何误标与膨胀框现象。

## 4. 变更文件

- `track_a_v3/pipeline_v3.py`：`resolve_plus2_by_float_truth` 支持多牌手仅 `万能`/`万能+4` 上浮解析已结算 `+2`，并增加 `badge_visible` 保护；调用点传入徽章状态。
- `tests/test_phase17_plus2_wild_float_202858.py`：5 项 Phase17 离线回归测试。
- `runs/phase17_plus2_float_202858/report.md`、`eval_track_a_v31_phase17/`：本报告与离线评测结果。
