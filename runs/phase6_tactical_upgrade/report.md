# Phase 6 阶段报告 — 实时事件流 / 可信度账本 / 跨色阻击 / 可复盘日志 / 受控自动循环

- 日期：2026-12-20
- 范围：离线实现、离线回放、离线评测与 Mock ADB 测试；**未启动游戏、未发送任何真机 `adb input tap`、未调用外部付费 API**。
- 目标运行（只读，不修改）：`runs/agent_auto_20261219_234748/`、`..._235122/`、`..._235350/`。

## 0. 红线校验

| 项目 | 结果 |
|---|---|
| 冻结 Gold-43 `data/annotations/annotations.jsonl` SHA256 | `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`，前后一致、未修改 |
| 原始 43 张截图 / 协议 v1.50 / 历史 runs / 既有评测报告 | 只读，未修改 |
| 既有执行层、`color_select`（轮盘+立方体）、`post_play_draw_guard`、`popup_timeout`、`WAITING_FOR_MATCH -> IN_MATCH -> MATCH_ENDED` 生命周期 | 保留；Phase 3/4/5 既有测试全部通过 |
| 整链 compute P95 < 100ms / VRAM < 200MB | 100 次真实 r02 帧预热基准：compute P95 **76.3ms**；VRAM alloc/max_alloc/reserved/max_reserved = 48.86 / 63.57 / 98.0 / 98.0 MB，均 <200MB |
| Gold-43 / r02 零语义退化 | 与 `runs/track_a_v31_eval_20261219_phase5_fixes` 对比：Gold-43 43/43 语义零差异；r02 107/107 语义零差异（仅新增日志字段及耗时字段不同） |
| 全量 pytest | `302 passed in 50.49s` |
| 新增测试 | `tests/test_phase6_belief_tactical.py` 14 项全部通过 |

## 1. Task 1 — 真实运行取证审计

详见 `runs/phase6_tactical_upgrade/audit.md`（含帧号、图像证据、根因与修复说明）：

- **234748 f62 假缺色绿**：开局/发牌阶段活跃座位与手牌计数抖动、把非活跃摸牌/计数跳变误记为“下家摸牌”，进而错误写入 `opponent_lacks_color[right]=['G']`，导致中期策略文案出现“命中下家缺色绿”。修复：MatchTracker 在非 `IN_MATCH` 完全静默；进入 `IN_MATCH` 时先清空赛前状态并执行 8 帧开局稳定期；仅当“某座位处于自己回合 + 有效色 C + 确认手牌计数 **恰好 +1**（排除罚牌）”才记 `PLAYER_DREW` 与缺色证据；开局期严禁写入任何缺色。
- **234748 f62→f91→f110→f187 方向抖动**：旧实现会因单帧活跃座位噪声或持续可见的 Reverse 顶牌反复翻转；f91 的“上家(右):2张”属于稀疏/密集扇形计数的误读噪声。修复：方向只在确认的 Reverse 打出（同一 Reverse token 只消费一次）或 ≥2 次连续已确认座位顺序不匹配时翻转；单帧噪声不提交座位、不翻转。
- **234748 f538 / f565 抽牌弹窗**：f538 客户端已给出「打出/保留」弹窗但顶牌遮挡/误读导致误判 `DRAW_KEEP 黄6`；f565 抽牌模型颜色置信度极低导致 `unknown`。修复：`draw_result_popup_hint` 在顶牌遮挡/误读时信任客户端可出态（附明确策略后缀），并按纯色像素占比纠正抽牌颜色（`pixel_color`）；同时保留拓扑修复 `200804 f391=红8`、`f454=红9`、`184805 f577=红6`。

## 2. Task 2 — MatchTracker 实时事件流 + 可信度账本 + 记牌器

`runtime/match_tracker.py`：

- 实时事件（连续帧确认，带 `event_id/turn_seq/frame_idx`）：
  - `CARD_PLAYED(seat, card, effective_color, from_count, to_count)`
  - `PLAYER_DREW(seat, delta, effective_color, from_count, to_count)`（仅非罚牌主动摸牌；delta==1）
  - `DIRECTION_FLIPPED(from_dir, to_dir, trigger_seat, via_reverse_or_active)`
  - `UNO_ALERT(seat)`、`COLOR_SELECTED(seat, color)`。
- 开局防空污：严格生命周期门控，进入 `IN_MATCH` 复位 + 8 帧稳定期，禁止开局阶段写入缺色；运行时由 runner 在每帧 `predict_rgb` 前通过 `set_lifecycle_state()` / `set_frame_idx()` 注入。
- 信念账本：`seat -> color -> {confidence, last_frame, reason, evidence_count}`。主动摸牌初始 conf=0.80，重复证据 +0.08 上限 0.95；出该色牌立即清除；连续摸其他颜色对旧证据快速衰减（0.25/次，低于阈值清除）；回合老化衰减。仅 conf≥0.50 的信念进入 `lacks_color` 供战术使用。
- 记牌器：`played_counts`（颜色/动作/数字/总数）、`card_counter`（已出/各家手数/剩余）与队友具体手牌列表 `teammate_cards`。

## 3. Task 3 — 跨色阻击 + 队友具体牌协同 + 透明分量评分

`uno_engine/engine.py` / `uno_engine/state.py`：

- 每张浮起可出牌、抽牌弹窗 PLAY/KEEP、选色候选均输出 `components` 与 `total`（如 `block_next +60`、`lack_color_switch +55`、`avoid_feed -25`、`teammate_synergy +20/+35`、`high_value_dump`、`save_power_card`、`attack_value`、`avoid_skip_teammate`、`legality`、`strategy_fit` 等）。
- 经典场景（ccw、下家右仅剩 2 张且高置信缺黄、上家已出绿2、己方 `[绿5,绿8,黄2]`）：**选择黄2**；黄2 分量 `block_next=+60, lack_color_switch=+55, teammate_synergy=+20, high_value_dump=+2, deck_bias=+1`；绿5/绿8 均有 `avoid_feed=-25`，总分低于黄2。
- 队友具体手牌：`_teammate_playable_after` 评估同色/同点/可叠牌的真实可接续性；测试中队友具体 `[黄9]` 时 `teammate_synergy=35`，仅颜色 `['Y']` 时回退为 14，优先喂养可接牌并避免 Skip/Reverse 跳过队友。
- 修复 235122 f288 文案硬编码：不再无条件写“避开其1张回合”，改为按实际 `仅剩{nc}张…阻止其立即出牌` 动态生成。
- 弹窗判定：`draw_result_popup_hint` / `draw_result_top_occluded` 默认关闭以保持离线 Gold-43/r02 语义不变；运行时仅在真实抽牌弹窗且识别到抽牌时开启。

## 4. Task 4 — 全透明可复盘终端与 JSONL 日志

`tools/run_uno_agent_waydroid.py`、`tools/replay_shadow_log.py`：

- 实时事件行示例：`[事件] 下家(右) 摸1张 (右:2→3张, 当时色:Y) -> 记下家缺黄(conf=0.80)`。
- 己方回合块：`[战局]` 方向/倒计时/顶牌+有效色/左右手数+缺色证据(conf)/队友具体手牌前10张及总数/已出牌统计；`[己方]` 完整手牌+浮起可出牌；`[候选评分]` Top4 候选总分与分量拆解；`[执行]` 动作/像素计划/理由。
- 逐局落盘：`match_events.jsonl`（含完整事件、信念快照、记牌器/手数快照）、`decision_trace.jsonl`（完整己方手牌、战队上下文、缺色证据、全部候选分数、执行计划与结果）、`taps.jsonl`。
- `summary_turns.png` 保持兼容，并新增顶部/队友具体牌/Top2 候选说明。
- 测试 `test_terminal_and_jsonl_logs_are_transparent` 验证上述所有字段与日志行内容。

## 5. Task 5 — 回归与评测证据

- 新增 `tests/test_phase6_belief_tactical.py`：覆盖经典黄2分量、队友具体牌协同 vs 仅颜色、开局防污+缺色写入/清除/衰减、方向单帧去抖 vs Reverse/连续座位错序、f538/f565 修复与拓扑保持、透明日志与 JSONL、UI 检测器/UNKNOWN 安全、档案/历史、默认零点击等待、auto-queue 多局目录隔离、弹窗/未验证按钮拒绝、匹配超时保护等 14 项。
- 离线回放（`runs/phase6_tactical_upgrade/offline_replay/`，`tools/phase6_offline_replay.py`）：
  - 3 个运行共 52 张已保存 `*_rec.png` 帧，逐帧重置与顺序回放两种模式；
  - `no_opening_fake_lack_all_3_runs = PASS`，f62 顺序/逐帧回放均无缺色、策略文案无“命中下家缺色”；
  - `f538_fixed_draw_play_yellow6 = PASS`（DRAW_PLAY 黄6，hint=True，候选 PLAY>KEEP）；
  - `f565_fixed_draw_play_red4 = PASS`（DRAW_PLAY 红4，pixel_color=R）；
  - `f288_rationale_fixed_no_hardcode = PASS`（逐帧回放 rationale 为“仅剩2张”，无“避开其1张”）；
  - 91/110/187 无错误方向翻转；234748 仅在 f356 真实 Reverse 时产生一次 ccw→cw。
- 离线评测（`runs/phase6_tactical_upgrade/eval_track_a_v31_phase6/`）：
  - Gold-43：top=0.6944, excl=0.6765, action=0.9722, key=0.775, color=1.0；
  - r02：count=0.9907, ge7=0.9756, aligned_key=0.92, top=0.747；
  - 100 次预热基准 compute p50/p95 = 62.9/76.3ms；with_decode p50/p95 = 98.7/110.5ms；VRAM 峰值 reserved 98.0MB。
  - 与 Phase 5 基线预测逐字段对比（忽略耗时键）语义差异 0（Gold-43 43 条、r02 107 条）。
  - 说明：离线回放使用的是带标注叠层的 `*_rec.png` 触发帧，部分帧推断出 8–12 张手牌，计时高于真实 raw r02 帧，仅作参考；预算判定以 100 帧真实 r02 预热基准为准。

## 6. Task 6 — 结算截图归档、战绩识别与 match_record/history

`runtime/match_archive.py`、`runtime/ui_detectors.py`、`data/templates/result_win_ribbon_1706x960.png`：

- 仓库中存在真实胜利结算/排行榜截图：`data/screenshots/ui/uno_duo_u08_result_duo.png`、`u09_result_duo_stable.png`，由真实 u09 裁剪胜利横幅模板；两帧均识别 `is_leaderboard=True, outcome=WIN`（template score 0.9896 / 1.0），其余截图为负样本。
- **缺失素材诚实说明**：仓库内没有真实 **LOSS / DRAW** 结算截图，也没有真实“金币不足/充值/商城”弹窗截图。因此：
  - 非真实胜利模板确认的结算一律返回 `outcome="UNKNOWN"`，绝不猜测 LOSS/DRAW；
  - 所有不确定数值字段（`own_final_score`、`teammate_final_score`、`opponent_final_scores`、`rank`、`coin_delta`、`own_rank` 等）保持 `null`，`extraction_source="uncalibrated_no_ocr"`，并列出 `uncertain_fields`；
  - 未知弹窗只返回 `kind="unknown_popup"`、`coin_insufficient=None` 并安全停止保存截图。
  - **需要你补充**：如需精确识别 LOSS/DRAW 结果或金币不足弹窗，请提供 1 张真实失败/平局结算截图和 1 张金币不足弹窗截图（只读离线帧即可），我将据此再校准模板/文本，而不会凭空编造。
- 对局结束 `post_match_result` 保存原始 `frame_result.png`（以及识别到排行榜时 `frame_leaderboard.png`）；每局写 `match_record.json` 并向全局默认 `runs/match_history.jsonl` 追加一行索引（测试注入临时历史路径，不污染全局）。
- `match_record.json` 含：match_id、start/end/duration、outcome、settlement、total_turns、己方动作分布（P/UP/PC/UPC/C/D/DRAW_PLAY/DRAW_KEEP/CHALLENGE_DECLINE）、popup_timeout/retry/exception/blocked/declined/fused 统计、`match_events.jsonl` / `decision_trace.jsonl` / `taps.jsonl` 路径。
- 多局（`--continuous` / `--auto-queue`）隔离到 `runs/agent_auto_<session>/matches/match_001/`、`match_002/`…。

## 7. Task 7 — 受控自动开局 / 续局循环

- **默认安全行为保持不变**：不传任何 auto flags 时，审计模式只在 `WAITING_FOR_MATCH` 静默零点击等待，匹配结束自动退出；从不消费金币/点击大厅按钮。
- 新 flags：`--auto-start`、`--auto-continue`、`--auto-queue`（=auto-start+auto-continue+continuous）、`--max-games N`、`--post-match-delay-ms`；另有测试用 timeout/confirm-frames 参数。
- 生命周期新增状态与转移（`runtime/match_lifecycle.py`）：
  - `WAITING_IN_LOBBY`：仅 auto-start/auto-queue 启用；先检查 max_games；连续 3 帧合法 2v2 房间（蓝背景+绿色开始按钮+匹配消耗蓝面板+中心无弹窗）且按钮 `verified:true` -> 点击 `lobby_start_btn` -> `MATCHMAKING`；按钮未验证直接 `unverified_button_blocked` 安全停止。
  - `MATCHMAKING`：静默等待比赛帧；支持超时（秒/帧数）保护并保存超时帧；比赛帧确认后进入 `IN_MATCH`。
  - `IN_MATCH -> POST_MATCH_RESULT`：本局结束后自动保存结算图、写记录；若 auto-continue/auto-queue 且未达 max_games，连续 3 帧确认排行榜且 `leaderboard_continue_btn verified:true` -> 点击“再来一局”回到 `WAITING_IN_LOBBY`；达到 max_games 或未启用续局则干净退出并输出 `[汇总]` 胜率与 `[战绩]` 表。
  - 自动状态下检测到任何弹窗（含金币不足/未知弹窗）立即 `stop_popup`、保存 `frame_*_popup_blocker.png` 并停止，绝不点击弹窗。
- 按钮配置写入 `config/waydroid_buttons_1706x960.json`：
  - `lobby_start_btn`：norm (500, 914)，verified=true，来源真实 u02 大厅（绿色开始 + “匹配消耗：30金币”）；
  - `leaderboard_continue_btn`：norm (322, 921)，verified=true，来源真实 u09 胜利排行榜左侧绿色“再来一局”。
- 执行层（`runtime/waydroid_executor.py`）新增白名单 `UI_BUTTON_WHITELIST={"lobby_start_btn","leaderboard_continue_btn"}`；`plan_ui_button`/`tap_ui_button` 在代码层硬拒绝未验证、deprecated、未知、禁用按钮（如充值/商城/弹窗），即使配置被手改也无法点击。
- 预览与检测器证据：`runs/phase6_tactical_upgrade/lobby_result_preview/`：
  - `lobby_start_preview.png` / `_crop.png`、`leaderboard_continue_preview.png` / `_crop.png`（已目视确认十字中心正落在“开始”和“再来一局”按钮上）；
  - `preview.json` 记录 u02 合法大厅通过、u01 弹出/模式选择拒绝、u09/u08 胜利排行榜 WIN、正常游戏帧负数拒绝及所有 null 结算字段。
- Mock ADB 测试验证：多局 `matches/match_001`、`match_002` 隔离与完整记录/历史；默认零点击；auto-queue+max_games 正常开始/续局/停止；未知弹窗/未验证按钮/匹配超时/金币不足保护；dry-run 下所有 UI 点击只产生计划，`actual_taps=0`。

## 8. 交付文件索引

- 审计：`runs/phase6_tactical_upgrade/audit.md`
- 报告：`runs/phase6_tactical_upgrade/report.md`
- 离线回放：`runs/phase6_tactical_upgrade/offline_replay/replay_summary.json`、`report.md`
- 离线评测：`runs/phase6_tactical_upgrade/eval_track_a_v31_phase6/`（summary.json、report.md、latency_vram_benchmark.json）
- 预览：`runs/phase6_tactical_upgrade/lobby_result_preview/`
- 新测试：`tests/test_phase6_belief_tactical.py`
- 新模块/改动：`runtime/match_tracker.py`、`runtime/match_lifecycle.py`、`runtime/match_archive.py`、`runtime/ui_detectors.py`、`runtime/waydroid_executor.py`、`uno_engine/engine.py`、`uno_engine/state.py`、`track_a_v3/pipeline_v3.py`、`tools/run_uno_agent_waydroid.py`、`tools/replay_shadow_log.py`、`tools/phase6_offline_replay.py`、`config/waydroid_buttons_1706x960.json`、`data/templates/result_win_ribbon_1706x960.png`
