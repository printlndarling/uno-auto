# Phase 16 综合收尾修复与排查报告（211859 五局验收 + 综合审计）

- 最新真机验收日志：`runs/agent_auto_20261220_211859/`（5 局 3 胜 2 负，`UNKNOWN=0`，全程零己方超时；前序批次 `203428/`、`195833/`、`173958/` 继续作为对照）。
- 严格红线：未修改冻结 `data/annotations/annotations.jsonl`、原始 43 张截图、协议 v1.50、历史 `runs/` 与既有评测报告；未改识牌模型/权重；未启动游戏、未发送任何真机 `adb input tap`、未调用外部付费 API。
- 冻结标注 SHA256（本轮前后一致）：`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`
- 说明：`agent_summary.json` 的 `timeouts=0` 指执行层 `popup_timeout`，不是游戏倒计时超时；本轮 211859 两局失败均未出现 `plus2_auto_penalty_wait` 卡死。

## 0. 结果速览

| 项目 | 结果 |
|---|---|
| 全仓 `pytest tests -q` | **395 passed in 79.34s**（Phase16 203428 基线 387 + 新增 8 项） |
| 新增回归测试 | `tests/test_phase16_hotfix_211859.py`（8 项） |
| 本轮修改代码 | `uno_engine/engine.py`（队友 1 张绝杀保护、`next_opponent_count==3` 轻量避险权重、`floated_legal_slots`）、`tools/run_uno_agent_waydroid.py`（`(浮)` 展示口径统一） |
| 本轮仅核验/跳过重复改动 | `track_a_v3/pipeline_v3.py`（203428 P0 已修）；`uno_engine/engine.py` 同色万能已修；`runtime/waydroid_executor.py` 末张万能赢局色轮跳过已修 |
| 离线评测 | `runs/phase16_hotfix_211859/eval_track_a_v31_phase16_hotfix/` |
| Gold-43 | top `0.6944` / excl `0.6765` / action `0.9722` / key `0.775` / color `1.0` |
| r02 | count `0.9907` / ge7 `0.9756` / aligned_key `0.92` / top `0.747` |
| 语义回归 | 相对 Phase17 eval（= Phase15 语义基线）：Gold-43 43 行、r02 107 行、`summary/gold_summary/r02_summary` 排除耗时字段后 **0 差异** |
| compute 延迟（100 次，20 次预热） | P50/P95/P99 = **64.5 / 77.5 / 79.8 ms**（P95 < 100 ms，max 80.7 ms） |
| with_decode 延迟 | P50/P95/P99 = **100.0 / 112.2 / 116.6 ms** |
| VRAM | reserved = **98.0 MB**（max_reserved 98.0 MB，allocated 48.86 MB / max_allocated 63.57 MB，< 200 MB） |

## 1. [P0] 任务 1：队友 `+2` 后己方无 `+2`、非 `+2` 牌上浮超时（已修复，核验留证）

- 当前代码库已包含 Phase16 定向根治（`track_a_v3/pipeline_v3.py`，本轮未重复修改）：
  - `resolve_plus2_by_float_truth`：无徽章 + 可操作普通场景下，全非万能普通/功能牌上浮不限手牌张数放行；全万能/万能+4 上浮保持 `len(slots)>=4`；万能混合上浮仅 `len(slots)>=5` 放行；3 张 Gold g19、4 张混合保护、未知标签、浮牌 `+2`、带徽章、非 operable、动画、零浮牌仍严格返回 `(True, False)`。
  - `resolve_plus2_penalty_window(..., float_truth_resolved=...)`：浮牌证明已解析时，连续 2 个稳定 self 帧将窗口切 `False`；第 1 帧 `plus2_stack_active=False` 已足以让引擎直接出牌。
- 本轮新增测试覆盖并核对：
  - 队友 `+2` 后普通牌（`红8`）、`Reverse`（`红Reverse`）、`Skip`（`绿禁止`）、`万能`（4 张手仅 `万能` 浮）上浮均 `(False, True)`，引擎分别输出 `P 红8` / `P 红Reverse` / `P 绿禁止` / `PC 万能`，不再进入 `plus2_auto_penalty_wait`；窗口连续 2 帧切 `False`。
  - 真实待罚 `+2`（203428 m001 20:35:51 左家 `绿+2` 打到己方，可见 `+2` 徽章）`(True, False)`，引擎 `N / plus2_auto_penalty_wait`，不误点 `P/D`。
  - Gold-43 `g19`（3 张 `万能/红4/黄1`，几何浮 2 张）`(True, False)`，引擎 `N / plus2_auto_penalty_wait`。
- 真机结果：`runs/agent_auto_20261220_211859/` 5 局全程零己方超时，Phase16 修复已在最新批次验收。既有 `tests/test_phase16_plus2_timeout_203428.py`、`tests/test_phase17_plus2_wild_float_202858.py` 全通过。

## 2. [P1] 任务 2：队友剩 1 张 `万能` 绝杀保护（211859 m002 f418）

### 现场与根因
- `m002 f418`（`21:21:52`）：顶 `万能+4 -> Y`，己方手牌 `[红禁止, 黄3, 黄+2, 绿禁止]`，合法上浮 `[黄3, 黄+2]`；`play_direction=ccw`，`next_opponent=right`（3 张），`prev_opponent=left`（4 张），`teammate_count=1`，`teammate_cards=['万能']`。
- 修复前评分：
  - `黄3` total **2006** = `priority_tier 2000 + high_value_dump 3 + deck_bias 3`，被选中；
  - `黄+2` total **1994** = `priority_tier 2000 + block_next 8 + attack_value 3 + save_power_card -20 + deck_bias 3`。
- 根因：Phase 9 的 `_teammate_playable_after` 为避免把 `万能/万能+4` 当普通同色助攻，无条件 `if tc.is_wild: continue`，因此队友唯一明牌 `万能` 的 `playable_tm` 为空；`黄+2` 又被 `save_power_card=-20` 压低，导致脚本过渡出 `黄3`，而不是跳过中间唯一对手、把绝杀回合直接交给队友的 `黄+2`。
- 规则依据：当前房间实测不可叠 `+2` 反弹；`m005 21:27:51–21:27:56` 可见 `+2` 直接罚 2 张并跳过受罚方（`f1267` 左家 `绿+2` 后 `top` 手牌 4→6 并轮转，未见反弹叠加）。因此 `黄+2` 可跳过 `right`，让 1 张 `万能` 的队友直接接回合收尾。

### 修复（`uno_engine/engine.py`，极窄作用域）
- 在 `_score_hand_candidate` 中新增 `kill_setup` 判定，仅在以下条件全部满足时成立：
  - 处于 `teammate_setup` 分支（非 `next_threat`、非 `stop_loss`）；
  - `teammate_count == 1`，且 `concrete_tm` 恰好 1 张；
  - 该唯一明牌是 `万能`/`万能+4`，或按当前候选打出后 `_teammate_playable_after` 可衔接（`bool(playable_tm)`）；
  - `next_opponent` 与 `prev_opponent` 均为 `left/right`（4 人桌中队友在 `top`，自己与队友之间恰好隔 1 个对手，排除直接跳过队友）；
  - 候选类型为 `skip` / `draw2`，或未触发非法虚张惩罚（`wild4_illegal_bluff_penalty >= 0`）的 `wild4`；
  - 不适用于普通数字/`reverse` 等不能跳过该唯一对手的牌。
- 命中时仅对候选增加既有组件 `strategy_fit += 40`，并将理由设为：
  - `reason=tactical_teammate_kill_setup`
  - 文本：`队友剩1张可接绝杀，出{牌}跳过唯一对手(下家{seat})`
- 保持 Phase 9 规则：`_teammate_playable_after` 未改，`teammate_count >= 2` 或任何普通候选仍跳过 `tc.is_wild`，不产生 `队友可接万能` 类 synergy。

### 离线回放
| 样本 | 修复前 | 修复后 |
|---|---|---|
| 211859 m002 f418 | `P 黄3`（2006），`tactical_teammate_setup_other` | **`P 黄+2`（2034）**，`tactical_teammate_kill_setup`；`黄3` 仍 2006；`strategy_fit=40` |
| 队友 2 张（`万能+红4`） | 无绝杀保护 | 仍不触发；`strategy_fit=0`，无 `队友可接万能` |
| `next_opponent=top`（队友紧邻下家） | 无绝杀保护 | 仍不触发，避免误判 |

## 3. [P1] 任务 3：同色万能、末张万能赢局与 3 张对手避险

### 3(a) 同色 `PC 万能` 不再吃完整 `block_next=+60`（173958 m001 f178，已修复，核验留证）
- `uno_engine/engine.py` 已使用 `changes_color = bool(wild_color in COLORS and wild_color != active)`，`_draw_option_scores` 同步 `wild_changes_color`；只有真正离开当前有效色的万能拿完整 `block_next`。
- 本轮新增测试：
  - 当前有效色 `Y`、下家缺 `Y` 时，`万能` 选 `Y`，`block_next=0`；同色大数字 `黄3` 命中缺色 `block_next=60` 并优先打出。
  - 真正换色的 `万能`（选 `B != Y`）仍 `block_next=60`，输出 `PC 万能 -> B`。
- 既有 `tests/test_phase16_polish_180855.py` 全通过。

### 3(b) 末张 `万能` / `万能+4` 赢局无假 `popup_timeout:color_select`（173958 m002 f503，已修复，核验留证）
- `runtime/waydroid_executor.py` 已有 `hand_count == 1` / 终局探针（`round_end` / `settlement` / `hand_empty`）跳过色轮逻辑，返回 `status="ok"`、`color_select_skipped_on_win=True`、不发送颜色 tap。
- 本轮新增测试覆盖 `PC 万能` 与 `UPC 万能+4` 末张（`hand_count=1`、探针 `animation + hand_empty`）：
  - `status=ok`、`blocked_reason=""`、`color_select_skipped_on_win=True`、`win_skip_reason` 非空、tap 数分别 2/3（无颜色 tap）、耗时 < 1s。
- 既有非末张缺色轮仍超时逻辑由 `test_phase16_polish_180855.py` 回归保留。

### 3(c) `next_opponent_count == 3` 危险对手避险权重（211859 m003 f672）
- 现场评分审计（修复前）：
  - `红Reverse` **1012** = `priority_tier 1000 + block_next 8 + teammate_synergy 10（队友红6可接） + save_power_card -12 + deck_bias 6（己方红牌 4 张 +4，队友红牌颜色集合 +min(4,4)*0.5=+2）`
  - `黄1` **995** = `priority_tier 1000 + high_value_dump 1 + deck_bias -6（同色/上回合同色 -8、己方黄 +1、当前色 +1）`
  - 差仅 17 分，主要依赖队友 `红6` 的 10 分与 `deck_bias` 6 分抵消 `save_power_card -12`。
- 保守改动：仅在 `_score_hand_candidate` 的 `3 <= next_n <= 4` 弱封堵分支中，将 `next_n == 3` 时的攻击/换色 `block_next` 从 `8` 提到 `16`；`next_n == 4` 保持 `8`，其他权重与抽取分支不变。
- 离线回放与定量对比：
  - m003 f672：`红Reverse` 1012 → **1020**，`黄1` 995；仍选 `红Reverse`，但安全边际由 17 提升到 25。
  - 无队友红牌协同的构造样本（`红Reverse` vs `黄9`，下家左剩 3 张）：修复前 `红Reverse` 997 < `黄9` 1003（会出数字把回合交给 3 张对手）；修复后 `红Reverse` **1006 > 黄9 1003**，选择 `红Reverse`。
  - 边界：`next_n == 4` 时 `红Reverse` 仍 `block_next=8`，仍选 `黄9`（不扩大中期留牌影响面）。
  - Gold-43 / r02 离线评测语义相对 Phase17 基线 **0 差异**，全仓测试通过，因此纳入本权重。

## 4. [P2] 任务 4：显示口径与只读排查

### 4(a) `[己方]` 单卡 `(浮)` 与 `浮起可出` 展示不一致
- 根因：`tools/run_uno_agent_waydroid.py::_turn_block_lines` 单卡 `(浮)` 原按原始几何标记 `hand_slots[i].is_floated=True`，而 `浮起可出:[...]` 使用引擎按合法且上浮过滤后的 `flags["floated_legal_cards"]`；两者口径不同。已核查并非纯日志问题：原始 `is_floated` 确实存在几何误标。
  - `211859 m002 f333`（顶黄0 色Y）：4 张 raw slots 全部 `is_floated=True`（红禁止/黄3/黄7/绿禁止，框高 346–353、中心 y≈810–815 满足绝对浮牌阈值），但 `floated_legal_cards=['黄3','黄7']`。旧展示：`红禁止(浮),黄3(浮),黄7(浮),绿禁止(浮) | 浮起可出:[黄3,黄7]`。
  - `211859 m005 f1149`（顶红禁止 色R）：raw 浮 `红9/黄6/绿6`（框高 339–345、中心 y≈812–816），`floated_legal_cards=['红9']`；旧展示会出现 `黄6(浮),绿6(浮)` 与 `浮起可出:[红9]` 不一致。
  - `195833 m005 f1597/f1616`：同类几何膨胀框（`蓝2/蓝9` 框高 338–347、中心 y≈813–816），`floated_legal_cards` 仅 `万能` / `绿7`；沿用 Phase17 结论，本轮不改检测模型。
- 修复：
  - `uno_engine/engine.py`：在 `flags["floated_legal_cards"]` 旁新增精确槽位 `flags["floated_legal_slots"] = [int(c.index) for c in floated]`。
  - `tools/run_uno_agent_waydroid.py`：单卡 `(浮)` 优先按 `floated_legal_slots` 标记；无槽位时按 `floated_legal_cards` 多集匹配手牌标签（先匹配 raw 浮牌，再补残留合法标签），仅在 flags 完全没有浮牌字段时回退 raw `is_floated`。
- 修复后示例：
  - `m002 f333`：`[己方] 手牌(4):[红禁止,黄3(浮),黄7(浮),绿禁止] | 浮起可出:[黄3,黄7]`
  - `m005 f1149`：仅 `红9(浮)`，`浮起可出:[红9]`。
- 新增测试覆盖上述两组、引擎槽位精确标记与旧调用回退，单卡 `(浮)` 与 `浮起可出` 列表严格同源。

### 4(b) 出牌回显错读、队友 `万能` 误读与动作漏记审计（仅记录根因与轻量建议）
| 样本 | 现场证据 | 根因判断 |
|---|---|---|
| `211859 m001 f39` 黄6→黄5 | 决策 f39 选 `黄6`；audit f41 `top=黄6`（正确）、f42 `top=黄5`；事件 f42 记 `CARD_PLAYED self 黄5` | 出牌飞入/翻转动画帧取样过早：f41→f42 顶牌标签不稳定，事件在 transient 帧提交 |
| `211859 m001 f101` 红6→红9 | 决策 f101 选 `红6`；audit f102 `top=红禁止`、f103/f104 `top=红9`；事件 f104 记 `红9` | 同上：f102 动画帧 `红禁止`，随后 f103 仍瞬态误读 `红9`，未等稳定即提交 |
| `211859 m001 f119` 蓝Reverse→蓝4 | 决策 f119 选 `蓝Reverse`（当时方向 cw）；audit f124 `top=蓝Reverse`（正确）、f127/f128 `top=蓝4`；事件 f128 记 `蓝4`，无 `DIRECTION_FLIPPED`；f147 己方决策时方向已恢复 `ccw` | 飞入动画瞬态把 Reverse 读成 `蓝4`，漏触发方向翻转；后续靠 `active_seat`/回合顺序纠回，未造成错牌 |
| `211859 m003 f567` 绿9→绿5 | 决策 f567 选 `绿9`；audit f569 `top=绿9`、f570 `top=绿5`、f571 又回 `绿9`；事件 f570 记 `绿5` | 出牌后 1 帧瞬态误读，事件落在 f570 |
| `211859 m004 f967` 蓝6→蓝禁止 | 决策 f967 选 `蓝6`；audit f969 手牌 5→4、f970 `top=蓝禁止`；事件 f970 记 `蓝禁止` | 出牌飞入动画帧顶牌瞬态误读 |
| `211859 m002 21:22:05` 队友末张 `万能`→`黄Reverse` | f418 `teammate_cards=['万能']`；audit f444 `top=万能`；f446–f454 `scene=animation` 连续 `top=黄Reverse`；事件 f449 `CARD_PLAYED top 黄Reverse` + 误发 `DIRECTION_FLIPPED`，实际 top 手牌 1→0 队友出完，比赛 WIN | 对手最后一张出牌动画/结算阶段顶牌持续被误读（与短瞬态不同，持续约 9 帧），且事件在动画帧提交并触发虚假方向翻转；峰值手牌归零与终局态可辅助识别 |
| `211859 m005 21:27:43–47` yuu 绿禁止 | f1250 事件 `CARD_PLAYED right 绿禁止`；但同事件 `hand_counts` 显示 `top: 5→4`、`right: 4→4`、`left: 6→6`，top 顶牌变 `绿禁止` | 实际出牌者为 `top`（yuu），事件按当前 `active_seat` 归到 `right`，属于座位错记/对 yuu 漏记；`active_seat` 在 f1249 尚为 right，f1250 才切 left |
| `211859 m002` 其他漏记 | 事件 `turn_seq` 出现 3→5、12→14、18→20 跳号：① turn4 `21:20:58–21:21:01` top 手牌 6→5、f287–f289 顶牌 `蓝1`，`played_counts.total` 只 +1（right 蓝5），疑似漏记 top `蓝1`；② turn13 `21:21:21–21:21:28` top 手牌 4→3、f345–f358 顶牌在 `蓝7/蓝4/蓝Reverse` 间不稳定，`played_counts.total` 只 +1（right 蓝1），疑似漏记 top 出牌；③ turn19 `21:21:40–21:21:54` top 出 `万能+4` 后 `left` 手牌 2→4、约 10s 无 CARD_PLAYED/PLAYER_DREW，随后 turn20 己方 `黄3`，疑似 `+4` 受罚/摸牌未发事件 | 漏记集中在动画帧顶牌不稳定、座位切换瞬间以及 `+4` 受罚/摸牌事件未覆盖；事件提交与座位归属存在竞态 |
| `203428 m003 f975` `万能+4 -> Y` 瞬时误记 `黄Reverse` | f974–f975 `scene=challenge_prompt`、`top_det.found=false`、fallback 固定 crop 误判 `黄Reverse`；f976 恢复 `万能+4`；决策使用持久化 `queried_color=B` 正确执行 `接受加牌` | 弹窗遮挡导致 YOLO top 定位 miss + 固定 crop 分类误判（沿用 Phase16 203428 报告结论，无错误动作） |

- 共同根因：出牌/受罚/终局动画期间顶牌区域存在 1–3 帧闪烁误读（对手末张场景持续约 9 帧）；事件追踪器在 `scene=animation` 或 `active_seat` 刚切换帧直接以当前 `top_card_label` 提交事件，未等待稳定且未核对 `hand_counts` 变化归属。
- 轻量缓解建议（本轮不强改模型权重、不改追踪器策略，仅记录）：
  1. 事件提交要求 `scene != animation` 且顶牌标签连续 ≥2 稳定帧；动画帧只更新候选缓存不提交。
  2. 用 `hand_counts` 差分校验事件：出牌事件必须匹配某座位手牌 −1（罚牌/摸牌匹配 +N），座位归属以手牌变化座位优先于 `active_seat`，可修复 m005 yuu 类错记与 m002 turn4/13 类漏记。
  3. 终局/`hand_empty`/`round_end` 前后抑制方向翻转与顶牌事件提交；末张 `万能` 可结合出牌前 `teammate_cards=['万能']` 与手牌归零判断，避免误记 `黄Reverse`。
  4. 对 `Reverse` 标签丢失场景保留 `active_seat`/回合顺序方向纠错（m001 f119 已实际纠回）；对 `+4` 受罚/摸牌补 `PLAYER_DREW`/罚牌事件覆盖。

### 4(c) 顺手核查记录
1. **`195833 m002 f593` 为何未打印 `PENALTY_COUNT_GUARD`**：确认与 `baseline < 2` 一致。决策 trace f569/f593 `opponent_counts={'left':3,'right':1}`；`arm_penalty_count_guard` 要求 `baseline >= 2`，否则直接返回 False 不发事件。右家已确定 1 张，后续质疑失败吃 `+6` 是计数上升，不存在“高基线塌缩到 1”风险，沿用 Phase17 结论，不改守卫条件。
2. **`203428 m005 f1467/f1470` 连发两次 `P 黄9` 只出掉 1 张**：`agent_audit` / `agent_guard` 显示首次 f1467 在 `20:44:30–31` 发送 2 次 tap（选牌+确认），f1467/f1468 `locked_turn=True`；f1469 手牌 6→5、顶牌瞬态 `蓝5`，guard 在 `20:44:32` 以 `turn_unlock visible_state_change`（`hand_count=5, top=蓝5`）解锁；f1470 于 `20:44:32` 再次发送 `P 黄9`，但此时仍在首次出牌动画/结算过渡，游戏忽略第二次点击；`match_events` f1473 只在 `20:44:33` 提交一次 `CARD_PLAYED self 黄9`（手牌 6→5）。原因：解锁只看“可见手牌数变化”，未等己方回合结束/事件提交，导致动画期间二次点击。低风险建议：解锁需同时满足 `hand_count` 减少 + 顶牌稳定/`active_seat` 离开 self，或增加覆盖出牌动画的最短锁定时间（约 1.2–1.5s）；本轮仅记录。
3. **`203428` 两个新弹窗抓图位置**（复用 `runs/phase16_plus2_timeout_203428/report.md`）：
   - G1 `20:37:35–20:37:55`（f447–f496，`POST_MATCH_RESULT/round_end`）队友 `邀请 [忽略][接受]`：建议下次在 `POST_MATCH_RESULT` 且 `round_end` 连续 ≥3 帧保存整帧 + 中央面板 ROI `[350,380,1000,480]` 到 `matches/match_001/frame_popup_invite.png`；模板候选 `[忽略]`、`[接受]`，目标 `data/screenshots/ui/uno_duo_u11_teammate_invite.png`。
   - 开局 `20:34:40–20:34:44`（f27–f37，`MATCHMAKING/round_end`）每日 50 场剩余提示 `消息 [确认]`：建议在 `lifecycle_state in (MATCHMAKING, WAITING_IN_LOBBY)` 且 `round_end` 连续 ≥2 帧保存整帧 + ROI `[380,440,951,361]` 到 `matches/<match>/frame_popup_daily_limit.png`；模板候选 `[确认]`，目标 `data/screenshots/ui/uno_duo_u10_daily_limit_popup.png`。
   - 两处均无推荐执行帧，因此本轮 run 未落盘对应弹窗截图；现有逻辑均安全等待未误点。

## 5. 变更文件与已跳过项

### 本轮实际修改
- `uno_engine/engine.py`
  - 队友剩 1 张 `万能/万能+4`（或可衔接）/隔 1 对手时，对合法 `Skip/+2` 及无非法虚张风险的 `万能+4` 给予 `strategy_fit=40` 与 `tactical_teammate_kill_setup` 理由；不影响 `teammate_count>=2` 的 wild 排除规则。
  - `next_opponent_count == 3` 的攻击/换色 `block_next` 由 8 提到 16，`next_n == 4` 保持 8。
  - `flags["floated_legal_slots"]` 输出精确合法浮牌槽位。
- `tools/run_uno_agent_waydroid.py`：`_turn_block_lines` 的 `(浮)` 标记改按合法浮牌槽位/列表同源展示。
- `tests/test_phase16_hotfix_211859.py`（8 项）：float truth 普通/Reverse/Skip/万能与真实待罚/g19；f418 绝杀保护与 teammate_count>=2 wild 排除；同色万能 block_next；末张万能/万能+4 赢局无 timeout；3 张对手轻量权重边界；`(浮)` 与 `浮起可出` 展示一致。
- `runs/phase16_hotfix_211859/report.md`、`runs/phase16_hotfix_211859/eval_track_a_v31_phase16_hotfix/`：本报告与离线评测产物。

### 已核验并跳过重复改动
- 任务 1 P0 `resolve_plus2_by_float_truth` / `resolve_plus2_penalty_window`：当前代码已修复，未重复修改，新增测试仅留证。
- `173958` 3(a) 同色万能 `block_next`：当前 `uno_engine/engine.py` 已修复，未重复改动。
- `173958` 3(b) 末张万能/万能+4 色轮跳过：当前 `runtime/waydroid_executor.py` 已修复，未重复改动。
- `203428` 弹窗与 `195833 f593`：沿用既有报告记录，本轮仅索引核查。
- 出牌回显错读、漏记、`f1467/f1470` 重复点击：按 P2 要求仅审计并给轻量建议，未强改检测模型/追踪器/执行器锁策略。

## 6. 验证命令与结果

- 全仓测试：`PYTHONPATH=. venv/bin/pytest -q tests` → **395 passed in 79.34s**（相对 Phase15 基线 368、Phase16 基线 387 只增不减）。
- 离线评测：`PYTHONPATH=. venv/bin/python tools/eval_track_a_v31.py --out-dir runs/phase16_hotfix_211859/eval_track_a_v31_phase16_hotfix --n-runs 100`
  - Gold-43：`top=0.6944 excl=0.6765 action=0.9722 key=0.775 color=1.0`
  - r02：`count=0.9907 ge7=0.9756 aligned_key=0.92 top=0.747`
  - 语义对比 Phase17 eval：Gold-43 43 行、r02 107 行、三个 summary 均 **0 差异**。
- 100 次预热压测（20 warmup）：compute P50/P95/P99 = **64.5 / 77.5 / 79.8 ms**，`compute_p95_under_100ms=true`；with_decode P95 **112.2 ms**；VRAM reserved **98.0 MB**（`vram_under_200mb=true`）。
- 冻结文件校验：`sha256sum data/annotations/annotations.jsonl` = `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`（未变）。历史 runs/、既有评测报告、原始截图、协议 v1.50 均未修改。
