# Phase 16 可选收尾补丁报告

- 基线日志：`runs/agent_auto_20261220_173958/`（3 局真机验收 2 胜 1 负；Phase 15 收尾已生效，未回退）
- 范围约束：未改动模型、`runtime/match_tracker.py`、生命周期状态机、冻结 `data/annotations/annotations.jsonl` 与历史 `runs/`；未启动游戏、未发送真机 `adb input tap`、未调用外部付费 API。
- 冻结标注 SHA256（前后一致）：`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`

## 0. 结果速览

| 项目 | 结果 |
|---|---|
| 全仓 `pytest tests -q` | **376 passed in 80.81s**（Phase15 基线 368 + 新增 8 项 Phase16 测试） |
| 新增回归测试 | `tests/test_phase16_polish_180855.py`（8 项） |
| 离线评测 | `runs/phase16_polish_180855/eval_track_a_v31_phase16/` |
| Gold-43 | top `0.6944` / excl `0.6765` / action `0.9722` / key `0.775` / color `1.0` |
| r02 | count `0.9907` / ge7 `0.9756` / aligned_key `0.92` / top `0.747` |
| 语义回归 | 相对 Phase15 eval：Gold-43 43 行、r02 107 行、`gold_summary.json` / `r02_summary.json` / `summary.json` 排除耗时字段后 **0 差异**（Gold 原始差异仅 `drawn_card_info.ms` 计时字段） |
| compute 延迟 | P50/P95/P99 = **65.2 / 78.9 / 80.5 ms**（P95 < 100 ms） |
| with-decode 延迟 | P50/P95/P99 = 100.8 / 112.3 / 117.6 ms |
| VRAM | reserved = **98.0 MB**，max_reserved = 98.0 MB（< 200 MB） |

## 1. 末张 `万能` / `万能+4` 赢局不再误判 `popup_timeout:color_select`（G2 m002 f503）

- 现场：`hand_count == 1` 打出末张 `万能+4` 后游戏直接结算（不弹色轮），旧 executor 轮询 3200 ms 未见到 `color_select`，返回 `timeout / popup_timeout:color_select`，仅发送 2 次手牌 tap；runner 因此丢掉 PC 执行计数并记 1 次 `popup_timeout`。
- 修复（`runtime/waydroid_executor.py`）：
  1. `_probe_popup_state` 保留原 `(present, is_cube)` 返回值不变，同时记录探测快照（场景、`hand_count`、`hand_empty`、`round_end`、终结页标记）。
  2. `_poll_for_popup` 在 `color_select` 未出现时识别赢牌上下文（起始 observation/action `hand_count == 1`）、探测到 `hand_count` 0/1 或 `hand_empty` 等赢牌信号，以及明确的结算/结束页（`settlement` / `result` / `leaderboard` / `game_over` 等），直接按成功返回且**不发送颜色 tap**；弱信号 `round_end` / `hand_empty` 仅在赢牌手计数确认时生效，非末张 `hand_count=2` 且无弹窗时仍保持原 `popup_timeout:color_select`。
  3. 成功跳过色轮时返回 `status="ok"`、`blocked_reason=""`，并新增诊断字段 `color_select_skipped_on_win` / `win_skip_reason`；runner 既有 `ok` 记账路径自动恢复 `popup_timeout=0` 与准确 `PC` 执行计数（`own_action_distribution.PC`）。
- 验收：新增测试覆盖末张 PC/万能+4（`hand_count=1`，probe 为普通场景/animation+hand_empty）2 次 tap、无颜色 tap、零超时；结算页/round_end/空手探针；非末张 `hand_count=2` 缺失色轮仍 timeout；以及 `run_agent` 端到端 `executed=1 / timeouts=0` 与 `decision_trace` 的 `ok` 记账。另用 G2 原始 `frame_000503_timeout.png` 离线回放 executor：`status=ok, taps=2, skipped=True, reason=hand_empty, elapsed=0.18s`。

## 2. 同色 `万能` 不再拿完整 `block_next` 奖励（G1 m001 f178）

- 现场：顶牌/有效色已为 `G`，花掉 `万能` 仍选 `G` 无换色阻击效果，但旧评分以 `changes_color = card.is_wild or ...` 恒真给 `block_next=+60`，使 `万能` 3071 压过保持绿色的 `绿8` 3014。
- 修复（`uno_engine/engine.py`）：
  1. `_score_hand_candidate` 中 `changes_color` 对 `万能` 改为按实际选色判断 `wild_color != active`；同色 `万能` 在 `nc<=2` 的 `block_next=+60` 与 `nc 3..4` 的 `+8` 均不再获得，真正换离当前有效色的 `万能` 保持完整奖励。
  2. `_draw_option_scores` 的 `DRAW_PLAY` 万能分支同步采用实际换色判断，保持手牌评分与抽牌结算评分一致；`万能+4` 仍通过攻击牌分支保留完整 `block_next`。
- 验收：f178 同场景 `decide()` 现选择 `P 绿8`（`万能` 3011 < `绿8` 3014），同色 `万能` 的 `block_next=0`；真正改缺色换色的 `万能` 仍为 `PC 万能 Y` 且 `block_next=60 / lack_color_switch=55`；`nc 3..4` 同色 `万能` 也不吃 `+8`。

## 3. 变更文件

- `runtime/waydroid_executor.py`：色轮轮询终结/末张赢牌识别与成功跳过、诊断字段。
- `uno_engine/engine.py`：同色 `万能` 不计 `block_next`（手牌与 `DRAW_PLAY` 两条评分路径）。
- `tests/test_phase16_polish_180855.py`：8 项 Phase16 离线回归测试。
- `runs/phase16_polish_180855/report.md`、`eval_track_a_v31_phase16/`：本报告与离线评测结果。
