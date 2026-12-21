# Phase 15 MatchTracker 收尾补丁报告

- 基线日志：`runs/agent_auto_20261220_171417/`（3 局真机验收 2 胜 1 负；5/5 选色、`wild4_illegal_bluff_penalty`、卡片页快速跳过、两轮回房重开与账本写入均已验收，未回退）
- 红线自查：未修改冻结 `data/annotations/annotations.jsonl`、原始 43 张截图、协议 v1.50、历史 `runs/` 与既有评测报告；未改动识牌模型、策略权重、选色逻辑、executor 与生命周期状态机；未启动游戏、未发送真机 `adb input tap`、未调用外部付费 API；未新增图像检测开销。
- 冻结标注 SHA256（前后一致）：`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`

## 0. 结果速览

| 项目 | 结果 |
|---|---|
| 全仓 `pytest tests -q` | **368 passed in 80.76s**（Phase14 基线 362 + 新增 6 项 Phase15 测试） |
| 新增回归测试 | `tests/test_phase15_tracker_polish_171417.py` |
| 离线评测 | `runs/phase15_tracker_polish_171417/eval_track_a_v31_phase15/` |
| Gold-43 | top `0.6944` / excl `0.6765` / action `0.9722` / key `0.775` / color `1.0` |
| r02 | count `0.9907` / ge7 `0.9756` / aligned_key `0.92` / top `0.747` |
| 语义回归 | 相对 Phase14 eval：Gold-43 43 行、r02 107 行、`summary.json` 在排除耗时字段后逐字段 **0 差异** |
| compute 延迟 | P50/P95/P99 = **67.1 / 82.0 / 93.2 ms**（P95 < 100 ms） |
| with-decode 延迟 | P50/P95/P99 = 104.8 / 122.1 / 140.4 ms |
| VRAM | reserved = **98.0 MB**，max_reserved = 98.0 MB（< 200 MB） |

## 1. 修复 `direction=pending` 时 `PENALTY_COUNT_GUARD` 绑错座位（G3 m003 f662）

- 现场：G3 `f652–f662` 开局方向待确认时己方打出 `万能+4`；旧逻辑在方向推断前用默认 `ccw` 属性取 `next_opponent=right`，把守卫错绑到 `right`（`baseline=5, floor=3, armed_frame=662, until_frame=752`）。实际己方下一家为 `left`（顺时针），`f711` 的异常计数保护落错座位。
- 修复（`runtime/match_tracker.py`）：
  1. 将己方 `万能+4` 的 `PENALTY_COUNT_GUARD` 布防移到同一次 `_commit_seat` 的方向推断之后：`self -> left` 首次确认 `cw` 后直接绑定真实 `next_opponent=left`；方向已知时保持原逻辑绑定 `next_opponent`。
  2. 若推断后方向仍为 `pending`（无法从该次转移判定顺/逆时针），不再硬编码 `right`：`_arm_pending_direction_penalty_guard` 对 `left`/`right` 中基线有效的座位暂护，守卫标记 `pending_direction=True`；`_infer_pending_direction` / `_set_known_direction` 确认 `cw`/`ccw` 后立即调用 `_resolve_pending_penalty_guards`，保留真实 `next_opponent` 并将非目标座位释放。
  3. `snapshot()["penalty_count_guards"][seat]` 增加 `pending_direction` 诊断字段；`PENALTY_COUNT_GUARD` 事件同步携带该标志。
- 验收：新增测试覆盖 `cw -> left`（含 f662 布防与 f711 原始计数 2 被 `left` 守卫拦截为 `COUNT_ANOMALY_IGNORED(seat=left)`，`right` 无守卫/无异常事件）、`ccw -> right`，以及待定期间双候选暂护后首次确认 `cw` 立即收敛为仅 `left`。

## 2. 修复对手出 `万能` / `万能+4` 同秒计数回弹误记缺色（G1 m001 f260）

- 现场：`17:16:19 f260` 同一秒内，`right` 出 `万能` 的 `CARD_PLAYED` 报 `6→5`，同时计数由回合初 `4` 回弹到 `5`，触发 `PLAYER_DREW(右, 4→5, 缺上一有效色 B, conf=0.80)`。
- 根因：Phase 7 的 `same_color_play_draw` 只抑制“出牌颜色 == 回合开始色”的计数抖动；`万能` 的有效色为 `R` 而回合开始色为 `B`，因此未被覆盖，计数回弹被当成普通摸牌。
- 修复（`runtime/match_tracker.py`）：
  1. 确认打出 `万能` / `万能+4` 时在 `top_changed` 分支记录该座位 `(frame_idx, turn_seq)` 到 `_recent_wild_plays`（并在 `reset()` 清空）。
  2. `_commit_seat` 的普通 `PLAYER_DREW` 条件新增 `wild_play_draw_bounce` 抑制：同一座位确认打出 `万能`/`万能+4` 的当次转移，或在短窗口内（同 turn 或 ≤`wild_draw_bounce_frames=6` 帧的相邻 turn）因计数回弹触发的摸牌推理，不再发射假 `PLAYER_DREW`、不写入新缺色 belief，也不清除该座位已有缺色记录。
  3. 抑制仅作用于回弹这次推理：不修改 `_clear_lack` / `_record_play` 既有逻辑，已有更高置信度真实缺色记录（如 `B conf=0.82, evidence_count=2`）原样保留；不存在万能窗口的普通独立回合摸牌仍正常发射 `PLAYER_DREW` 并记缺色 `conf=0.80`。
- 验收：新增测试覆盖 `万能` 与 `万能+4` 两种计数回弹（`6→5` 出牌同时 `4→5` 抖动）均无假 `PLAYER_DREW`/无 `B` 缺色写入；普通独立回合摸牌仍正确记 `B` 缺色；已有更高置信度 `B` 缺色不被假 `0.80` 覆盖或清空。

## 3. 变更文件

- `runtime/match_tracker.py`：pending 方向守卫暂护/收敛、wild 计数回弹窗口抑制、快照 `pending_direction` 字段。
- `tests/test_phase15_tracker_polish_171417.py`：6 项 Phase15 离线回归测试。
- `runs/phase15_tracker_polish_171417/report.md`、`eval_track_a_v31_phase15/`：本报告与离线评测结果。
