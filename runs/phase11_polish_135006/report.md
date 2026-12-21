# Phase 11 极小收尾补丁报告（live `agent_auto_20261220_135006`）

本轮仅处理 3 项收尾改动，不改识牌模型 / 选色 / 主状态机架构；未启动游戏、未发真机 `adb input tap`、未调付费 API。

## 1. 4 人结算卡片页自动轻点 `点击跳过`（QoL）

- **检测**：`runtime/ui_detectors.py` 新增 `result_skip_text_1706x960.png` 底部 `点击跳过` 灰度模板校准；`validate_result_leaderboard` 仅在确认 LOSS 4 人卡片页（`is_loss_cards=True`、`leaderboard_phase=cards`、`continue_button_ready=False`）时检测跳过文字。
  - 实帧分数：`match_001 frame_result=0.9672`、`match_002=1.0000`、`match_003=0.8062`、Phase10 卡片页 `0.9116`（阈值 `0.75`）。
  - 加载页 / 就绪排行榜 / 大众房间 / 普通对局均为 `is_settlement_card_page=False, settlement_skip_visible=False`。
- **独立按钮配置**：`config/waydroid_buttons_1706x960.json` 新增 `settlement_skip_btn`（`verified=true, x_norm=500, y_norm=914` → 实点约 `(852,877)`，落在实测文字框 `x776–931, y859–895` 内）；`runtime/waydroid_executor.py` UI 按钮白名单加入该按钮，仍与 `plus4_challenge_btn` 等禁点隔离。
- **生命周期**（`runtime/match_lifecycle.py`）：
  - 仅当连续 ≥2 帧确认为 4 人结算卡片页且可见 `点击跳过`、非就绪页 / 非房间 / 非加载页时，发出独立动作 `click_settlement_skip`；
  - 冷却 `2.5s`，最多 `3` 次；
  - 状态始终留在 `POST_MATCH_RESULT`，不追加结果、不增加 `continue_click_count`、绝不触发 `LEAVING_LEADERBOARD`；
  - 快速进入排行榜后继续走既有 `continue_button_ready`（绿色 `再来一局` + 黄色 `和队友再来一局` 连续 3 帧）流程。
- **Runner**（`tools/run_uno_agent_waydroid.py`）：单独统计 `settlement_skip_clicks`，不提前 finalize / close archive；重放验证跳过按钮事件先于 `leaderboard_continue_btn`，`MATCH_ENDED` 只在继续点击后出现一次。

## 2. 封堵 `G1 f453` 与 `f475` 误发 `D`

### 2.1 `f453` 对手质疑 `+4` / 吃 `+6` 动画期（`13:53:12, 余:00:08`）

- 现场：己方 `f445` 打出 `万能+4` 后，左对手出现红叉 `质疑!` / `失败!` 动画；当时 `agent_audit` 仍判 `no_legal_floated_draw -> D`。
- 修复：新增 `plus4_challenge_fail_1706x960.png` 模板与 `detect_plus4_challenge_animation`（f453 分数 `0.9501`，其余实帧最高 `0.586`，阈值 `0.72`）；`track_a_v3/pipeline_v3.py` 在运行态表上下文开启且顶牌为 `万能+4`/`wild4` 或 `+4` 惩罚窗口时检查，命中则：
  - `table_context.plus4_challenge_guard=True`，decision 覆盖为 `N / plus4_challenge_guard`；
  - `float_gate_blocked=True`，runner 清除待执行 pending 并抑制出牌/摸牌点击。
- 复放：修复前 `D / no_legal_floated_draw` → 修复后 `N / plus4_challenge_guard`（`flags.plus4_challenge_guard=True`）。

### 2.2 `f475` 无 `0张` 座位的 `时间到` 横幅（`13:53:21, 余:--:--`）

- 现场：画面中央 `时间到`，倒计时解析为 `None`，但场上有座位数为 `左1 / 右2 / 队友10`（无 `0张`），旧守卫要求 `has_zero_seat` 因此漏放 `D`。
- 修复：新增 `timeup_banner_1706x960.png` 模板与 `detect_timeup_banner`（f475 `1.0000`、f1091 `0.6849`，其余实帧最高 `0.319`，阈值 `0.60`）；倒计时缺失时检查横幅：
  - `countdown_absent and (has_zero_seat or timeup_banner or 显式 --:--/??:?? 占位)` → `endgame_timeup_guard=True`；
  - decision 覆盖为 `N / endgame_timeup_guard`，抑制 `D` 与出牌点击；tracker / runner 同步抑制假 `UNO_ALERT`。
- 复放：修复前 `D / no_legal_floated_draw`（`endgame_timeup_guard=False`）→ 修复后 `N / endgame_timeup_guard`，`timeup_banner=True`，无 `UNO_ALERT`；既有 `f1091` 仍为 `N / endgame_timeup_guard`。

## 3. `30s–45s` 普通出牌残局甩分平滑（保守）

- `uno_engine/engine.py::_score_hand_candidate` 仅对普通出牌（`not next_threat`、`not teammate_setup`、非 `stop_loss`）且 `30 < countdown_s <= 45` 生效：
  - 线性平滑因子 `smooth = (45 - countdown_s) / 15`（45s 为 0，接近 30s 趋近 1）；
  - `save_power_card *= (1 - 0.5 * smooth)`，逐步减弱保留功能牌惩罚（最多减半）；
  - `high_value_dump`：数字牌乘 `(1 + 0.3 * smooth)`，功能牌加 `0.35 * smooth * card.cost`，略微提高高负分牌甩出权重。
- 边界：`countdown > 45`（含 45s）组件与旧策略完全一致；`countdown <= 30` 仍走原 `stop_loss_high_card` 分支；紧急阻击 `<=2张` 对手、助攻 `<=2张` 队友不参与平滑。
- 典型候选（`红禁止` vs `红1`）：100s `save=-18, dump=0`；40s `save=-15, dump=2.33`；31s `save=-9.6, dump=6.53`；30s `stop_loss_bonus` 分支不变。

## 4. 验证与交付

- 新增测试：`tests/test_phase11_polish_135006.py`（5 tests），覆盖卡片页安全跳过与不误触 `continue_clicks` / 不提前 finalize、f453 质疑期禁 `D`、f475 无 `0张` 时间到禁 `D` 与 UNO 抑制、`30s–45s` 平滑权重与边界。
- 全仓测试：`venv/bin/python -m pytest tests -q` → **342 passed in 74.30s**（新增 5 项，全部通过）。
- 离线 Gold-43 / r02 评测输出：`runs/phase11_polish_135006/eval_track_a_v31_phase11/`
  - Gold-43 top=0.6944（excl g07/g09=0.6765），action=0.9722，key=0.775，color=1.0；
  - r02 hand_count=0.9907（DS>=7 wide=0.9756），top=0.747；
  - 与 Phase 9 基线逐行语义对比：Gold-43 43/43、r02 107/107 零差异，`gold_summary` / `r02_summary` 零差异（Phase10 评测产物仅多一个历史遗留的 `endgame_timeup_guard=false` 标志键，动作/指标不变）。
- 100 次预热压测：compute P50/P95/P99 = **64.3 / 75.9 / 79.4 ms**（`P95 < 100ms`），VRAM allocated/max/reserved = 48.86 / 63.57 / **98.0 MB**（`< 200MB`）。
- 冻结 `data/annotations/annotations.jsonl` SHA256 前后一致：
  `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`。
- 新增模板：`data/templates/result_skip_text_1706x960.png`、`timeup_banner_1706x960.png`、`plus4_challenge_fail_1706x960.png`；未修改原图、协议 v1.50、冻结 Gold-43、历史 `runs/` 与既有报告。
