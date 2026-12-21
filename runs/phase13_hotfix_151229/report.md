# Phase 13 定向热修报告（m003 / 151229 真机验收回放）

- 验收来源：`runs/agent_auto_20261220_151229/`（3 局 `--auto-queue --max-games 3`，1 胜 2 负）
- 本轮范围：4 项定向修复（G3 已结算 `+2` 超时漏摸、G1 `f331` 非法虚张 `万能+4`、`challenge_prompt` 保守 EV 质疑、G3 `f807` 右家手牌骤降防抖）
- 红线：未启动游戏、未发送任何真机 `adb input tap`、未调用外部付费 API；未改动冻结 Gold-43 标注、原始 43 张截图、协议 v1.50、历史 `runs/` 与既有报告。

## 0. 冻结红线与验证总览

- 冻结标注 `data/annotations/annotations.jsonl` SHA256 前后一致：
  `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`。
- Gold-43 / r02 离线语义零退化：对比 `runs/phase9_hotfix_123002/eval_track_a_v31_phase9/`，`predictions_gold43_routeB.jsonl` 43/43 与 `predictions_r02_routeB.jsonl` 107/107 在所有既有语义字段（scene / effective_color / hand_cards / decision / action_kind / flags / reason / candidate_scores 等，忽略计时字段）上 **0 处差异**；新增字段仅在运行时上下文或新增 `plus2_penalty_window` / `challenge_evaluation`（离线为 `None`）。
- 性能（`runs/phase13_hotfix_151229/eval_track_a_v31_phase13/latency_vram_benchmark_routeB.json` / `summary.json`，100 次预热压测）：
  compute P50/P95/P99 = **68.0 / 86.2 / 94.6 ms**（P95 < 100ms）；
  VRAM reserved = **98.0 MB**（< 200MB）；with decode P50/P95/P99 = 105.5 / 131.2 / 140.1 ms（P95 < 150ms）。
- 离线指标不变：Gold-43 protocol 43/43、action 97.2%、effective_color 100%、hand_count 97.6%、key_hand 77.5%、top 69.4%；r02 hand_count 99.07%、aligned_key 92.0%、top fused 74.7%。
- 新增回归测试：`tests/test_phase13_hotfix_151229.py`（9 项）全部通过；全仓 pytest 见第 5 节。

---

## 1. [P0] G3 m003 `15:18:14–15:18:24`（关键帧 f850–f869，05:48–05:53）已结算普通 `+2` 顶牌 + 0 张上浮超时漏摸

### 1.1 帧审计定位（`runs/agent_auto_20261220_151229/agent_audit.jsonl`）

| 帧 | 时间 | scene | gate_operable | active_seat | top | plus2_stack_active | floated | hand_count | action_kind | reason |
|---|---|---|---|---|---:|---|---|---:|---:|---|---|
| 848–849 | 15:18:13 | animation | False | top | unknown | None | 0 | 4 | N | not_self_turn:unknown |
| 850 | 15:18:14 | normal | False | top | 蓝+2 | True | 0 | 4 | N | not_self_turn:unknown |
| 851 | 15:18:14 | normal | True | top | 蓝+2 | True | 0 | 4 | N | plus2_auto_penalty_wait |
| 852–866 | 15:18:14–15:18:20 | normal | **True** | **self** | **蓝+2** | **True** | **0** | 4 | N | **plus2_auto_penalty_wait**（连续 15 帧） |
| 867 | 15:18:20 | normal | False | self | 蓝+2 | False | 1 | 4 | N | not_self_turn:unknown |
| 868 | 15:18:20 | normal | False | self | 蓝2 | None | 0 | 4 | N | not_self_turn:unknown |
| 869 | 15:18:21 | normal | False | right | 蓝+2 | False | 0 | **5** | N | not_self_turn:unknown |

结论：**不是 `gate_operable` 漏检**（f852–866 `gate_operable=True`、active self、floated=0、无 `+2` 徽章、手牌 4 张 `[红9,黄0,黄6,绿1]`）；脚本确实卡在 `plus2_auto_penalty_wait`。原因：`Plus2StateTracker` 只把 f850 一帧非操作帧计为 other-turn，f851/f852 起己方回合后始终保留 `plus2_stack_active=True`；引擎在 0 上浮分支只要顶牌为 `+2` 且 active 未结算就直接返回 `N` 等待，直到 05:53 游戏超时自动摸牌（f869 hand 4→5）。

### 1.2 修复：三态 `plus2_penalty_window`（对齐 Phase 9 `plus4_penalty_window`）

- `uno_engine/state.py`：`GameState.plus2_penalty_window: Optional[bool] = None`，`from_dict` 支持顶层/`table_context` 读取。
- `track_a_v3/pipeline_v3.py`：新增纯函数 `resolve_plus2_penalty_window(...)`，运行时每帧更新三态：
  - `True`：检测到真实己方受罚徽章（`plus2_effect_badge`）或 `+2` 动画帧；
  - `False`：**连续 ≥2 帧** 满足 `scene in (normal,plus2_stack,uno_two_cards)` + `gate_operable=True` + `active_seat==self` + `floated_count==0` + 无徽章，确认是稳定普通己方回合；
  - `None`：离线 / 单帧 / 过渡模糊帧，保持遗留保守 `N`（未知顶牌帧保留上一状态）。
- `uno_engine/engine.py`：`_plus2_window_confirms_ordinary_self_turn` 仅在 `table_context_present and plus2_penalty_window is False and active_seat=="self"` 时成立；成立时 `_legal_candidates` 将顶牌 `+2` 视为已结算普通顶牌，零上浮分支不再进入 `plus2_auto_penalty_wait`，0 张可出牌立即输出 `D`（`no_legal_play_draw`，带 `plus2_penalty_window=False` / `plus2_settled_ordinary_turn=True` 标志）。
- 运行日志：`pipeline_v3` 的 decision flags / `runtime_flags` / `state_out` / 返回顶层以及 runner `agent_audit.jsonl` 均增加 `plus2_penalty_window`。
- 不回退行为：单帧/离线未确认样本 `plus2_penalty_window=None` 仍 `N`；真实待罚徽章/动画 `True` 仍 `N`；Gold-43 `g19`（`红+2`，floated=2）runtime 与离线仍 `N plus2_auto_penalty_wait`。按真实 f852→f853 帧序列推演，第 2 个稳定帧（约 0.5–1s）即由 `None` 转 `False` 并输出 `D`，避免 f852–f866 整段约 6 秒的 `plus2_auto_penalty_wait` 超时漏摸。

---

## 2. [P0/策略] G1 f331 手中持有同色合法牌时违规偷出 `万能+4`

### 2.1 现场回放

`matches/match_001/decision_trace.jsonl` f331（15:14:43，逆时针，顶 `蓝禁止`，effective `B`，下家右 `慕晴` 1 张，队友 4/左 4）：
手牌 `[万能+4, 红9, 红9, 绿4, 蓝Reverse]`，合法候选仅 `万能+4` 与 `蓝Reverse`。
旧评分：`万能+4` 3167.5（`priority_tier 3000 + block_next 60 + teammate_synergy 14 + save_power_card -7.5 + deck_bias 1 + attack_value 100`）> `蓝Reverse` 3113.0（attack_value 40），于是打出非法 `+4`，对手质疑成功，己方吃牌涨至 8 张并 `-89` 输掉 G1。

### 2.2 修复：`wild4_illegal_bluff_penalty`

- `uno_engine/engine.py`：
  - `COMPONENT_KEYS` 新增 `wild4_illegal_bluff_penalty`（`candidate_scores` 中恒存在，正常为 0.0）。
  - `_score_hand_candidate` 在 `win` 和 `stop_loss` 分支之后、共享局面分之前判定：若候选 `kind=="wild4"` 且识别手牌中存在至少 1 张 `not wild and color == active(effective_color)` 的非万能牌，则施加显著负分：
    - `next_opponent_count <= 2`：**-600.0**（`WILD4_ILLEGAL_BLUFF_PENALTY_THREAT`）；
    - 其他：**-350.0**（`WILD4_ILLEGAL_BLUFF_PENALTY_BASE`）。
  - 对应 candidate 行写入 `risk="非法虚张风险"`、`risk_flagged=True`，`rationale` 追加 `非法虚张风险(手牌有同色X牌可被质疑成功)`；若最终选了其他合法牌，`strategy_reason` 同步追加 `规避非法虚张风险(手牌有同色牌, 万能+4可被质疑成功)`，flags 记 `wild4_illegal_bluff_risk` / `wild4_illegal_bluff_same_color` / `wild4_illegal_bluff_avoided`。
  - 例外保持：手里确实无同色非万能牌（合法 `+4`，如 G3 f765）不罚；`<=30s` 极端 stop-loss 在共享组件前提前返回，不施加该惩罚；仅剩 `万能+4` 无其他合法候选时仍可选但明确标注风险。

### 2.3 回放结果

- f331 新评分：`蓝Reverse` 3113.0（选中，`P`，无选色） > `万能+4` 2567.5（`wild4_illegal_bluff_penalty=-600`，`risk=非法虚张风险`，未选）。
- f331 极端残局 `countdown_s=20`：stop-loss 分支不施加该惩罚（`wild4_illegal_bluff_penalty=0`），仍可按最高负分挤牌。
- G3 f765（`[万能+4,红9,红禁止,绿1,红9,绿1,绿8]`，顶 `蓝Reverse`，eff B，无蓝非万能牌）：仍选 `PC 万能+4 -> R`，`wild4_illegal_bluff_penalty=0`，无风险标注，合法 `+4` 不变。
- Gold-43 / r02 离线语义 0 差异。

---

## 3. [P1/策略] `challenge_prompt` 保守 EV/置信缺色质疑决策

### 3.1 真实按钮坐标核验（严禁盲猜）

- 来源原始帧：`runs/agent_auto_20261220_151229/frame_000891_rec.png`（1706×960）。
- 在 f891 弹窗绿色按钮连通域实测：
  - 左按钮 `接受加牌`：bbox `(508, 655, 259, 73)`，bbox 中心 `(637.5, 691.5)`，归一化 `(374, 721)`（保留既有 config 374,719）；
  - 右按钮 `质疑!`：bbox `(939, 655, 259, 73)`，bbox 中心 `(1068.5, 691.5)` → 归一化 `round(1068.5/1705*1000)=627`、`round(691.5/959*1000)=721` → **`(627, 721)`**，像素映射 `norm_to_pixel(627,721)=(1069, 691)`。
- 已写入 `config/waydroid_buttons_1706x960.json` 的 `buttons.plus4_challenge_btn`（`x_norm=627, y_norm=721, verified=true`，并保留 `source_screenshot`/`preview_image` 说明），同时保留 `CHALLENGE_POLICY="DO_NOT_CHALLENGE"` 兼容旧测试/校准，新增 `CHALLENGE_CALL_ENABLED=true`、`CHALLENGE_DECISION_MODE="CONSERVATIVE_EV"`。
- 预览图：`runs/phase13_hotfix_151229/challenge_button_preview.png`（crop：`challenge_button_preview_crop.png`）。红色十字/圆圈精确落在右侧绿色 `质疑!` 按钮中心（屏中弹窗标题为“啊柠是否还有 蓝色牌?”，底部显示“成功+0, 失败+6”），已目视确认。

### 3.2 可解释策略函数

新增 `runtime/challenge_policy.py`：`evaluate_plus4_challenge(belief, challenger_seat, queried_color, played_counts, *, hand_count=None, parse_error=False)`（`pipeline_v3` 已导入）。
- 固定赔率：接受加牌损失 `4`；质疑成功损失 `0`、失败吃 `+6` → 盈亏平衡 `p=1/3`；保守门槛 `p>=0.42` 且 `EV_challenge=(1-p)*6 < 4`。
- 所问颜色/发起者：支持中文/字母颜色别名、座位别名；从 belief 的 `beliefs/lacks_beliefs/lacks_color`（含 `table_context`/`tracker_snapshot` 嵌套）读取；手牌数支持显式 `hand_count` 或从 `opponent_counts/hand_counts/counts/card_counter`/seat dict 推断。
- 规则顺序：
  1. `parse_error` / 发起者不可读 / 所问颜色非法 / 手牌数不可读 / 数据异常 → 安全回退 `接受加牌`（`action=CHALLENGE_DECLINE`, `reason=parse_error|missing_challenger|invalid_queried_color|missing_hand_count`）；
  2. 该对手对所问颜色存在 `confidence >= 0.50` 的缺色证据 → `接受加牌`（`reason=lack_color_evidence`）；
  3. `n <= 2`（以及 `<4`）→ 保守 `接受加牌`；
  4. 未见牌库比例 `f = max(0, 25 - played_queried_color) / max(1, 108 - total_played)`，`p = 1 - (1-f)^n`；若 `p < 0.42` 或 EV 不优于 `4` → `接受加牌`；
  5. 否则 `n >= 4`、无缺色证据、`p>=0.42`、EV 优于 `+4` → **`action=CHALLENGE_CALL`**（`质疑!`，button `plus4_challenge_btn`）。
- 返回结构含 `action`, `decision`, `challenge`, `selected_card`, `button`, `reason`, `challenger_seat`, `queried_color`, `hand_count`, `p_success`, `ev_challenge`, `ev_accept`, `break_even_p`, `deck_color_fraction`, `lack_evidence`, `lack_confidence`, `safe_fallback`, `explanation`。

### 3.3 运行时上下文与动作流

- `pipeline_v3` 新增纯函数 `update_plus4_challenge_history(...)`：在普通帧记录最后一个非 `+4` 已知顶牌的有效色（f880 `蓝+2` eff B → 所问颜色 B）；在 `万能+4` 顶牌帧记录当前对手座位（f887–889 active left → 发起者 left）；**`challenge_prompt` 帧冻结历史**，避免 f890 弹窗下噪声 OCR `绿Reverse`/eff G 覆盖已存 B/left。
- f891 实际回放（预置 f880/f887–889 历史）：`scene=challenge_prompt`, `action_kind=CHALLENGE_CALL`, `x=627, y=721`, `selected_card=质疑!`, `reason=challenge_prompt_ev_call`, `protocol_ok=True`, `recommendation_display="CHALLENGE_CALL 质疑!"`，评估结果 left 剩 4 张、无缺蓝证据、`p≈0.65`、`EV≈2.09 < 4`；`strategy_reason` 记录计算解释。
- 无历史单帧/离线（如旧 `g30/g42/f947` 单帧）：回退既有 `P 374 719` / `接受加牌` / `challenge_prompt_auto_decline`，旧测试全部保持通过。
- `CHALLENGE_CALL` 已贯通：
  - `runtime/waydroid_executor.py`：`ALLOWED_SCENES` 仅允许 `challenge_prompt`；独立 `_challenge_button_norm` / `_make_challenge_step`，仅在 `CHALLENGE_CALL_ENABLED && CONSERVATIVE_EV` 且 `challenge_authorized != False` 时可用；旧的 `_button_norm("plus4_challenge_btn")` 与 legacy `P + plus4_challenge_btn` 仍 hard-block（0 额外 tap）。
  - `runtime/match_archive.py`：`ACTION_KEYS` 增加 `CHALLENGE_CALL`，`recommended_action_distribution` 与 `own_action_distribution` 独立计数并进入 `match_record.json`。
  - `tools/run_uno_agent_waydroid.py`：`ACTIONABLE_KINDS` 增加 `CHALLENGE_CALL`；`agent_audit.jsonl` 增加 `challenge_evaluation`（及 `plus2_penalty_window`）；`decision_trace.jsonl` 记录 `challenge_evaluation`。
  - `tools/shadow_mode_waydroid.py::_format_recommendation` 输出 `CHALLENGE_CALL 质疑!`；`tools/replay_shadow_log.py` 同步 actionable 集合。

---

## 4. [P1] G3 f807 右家 `等风` 吃 `+6` 后被误计为 `1张` 根因与防抖

### 4.1 帧/截图排查（m003 15:17:38–15:17:56）

- f765（15:17:38）己方打出 `PC 万能+4 -> R`（当时 `read_side_count` 右家 = **5**，peaks `[[1353,422],[1379,462],[1408,507],[1442,558],[1485,624]]`）。
- f766–f774 动画/过渡；f775–f798 右家 `等风` 处理 `+4` 并质疑失败吃 `+6`（真实手牌约 **11 张**；`frame_000807_rec.png` 画面右家扇形明确约 11 张）。
- f799–f801 active top；f802–805 top 打 `红禁止`；f806 active top，f807 active self，顶 `红禁止`，decision trace 输出 `opponent_counts.right=1`，old engine 以“下家(右仅剩1张)”选 `黄禁止`（f825 同样误判并出 `绿8`）。
- 根因：`table_context/extractor.py::read_side_count` 用红色牌背沿扇形轴的一维密度峰计数（高斯 σ=12，峰间距去重 ≥28）。11 张密集扇形在 ROI `[1280,325,265,375]` / axis `[0.55,0.835]` 下重叠成单一主峰：对 `frame_000807_rec.png` 实测 `peaks=[[1485,624]]` → count=1（对比 f765 peaks 5；f891 3；g19 3）。`MatchTracker` 在 `confirm_frames=2` 后接受了该重复 raw=1，造成假“下家1张”威胁。
- 同时发现 tracker 伪出牌抑制条件写反：`_commit_seat` 中 `int(end_count) <= int(start_count)` 会抑制“自摸后未减牌”的伪出牌，但己方真实出牌手牌减少（如 f765 self 7→6）也被抑制，导致 m003 `match_events.jsonl` 缺失 self `CARD_PLAYED 万能+4`，也无法在己方打出 `+4` 时布置保护。已按注释/Phase 12 用例（6→6 不变）改为 `int(end_count) >= int(start_count)`，真实己方出牌恢复记录。

### 4.2 轻量防抖（不改检测模型）

`runtime/match_tracker.py`：
- 新增 `penalty_count_guard_frames=90`、`_penalty_count_guards`、公共 `arm_penalty_count_guard(seat, baseline=None, frame_idx=None, reason=...)`。
- 当 tracking 到己方真实 `CARD_PLAYED 万能+4` 提交时，对下家（`direction_map["self"]`，ccw 为 right）自动布防：基线取回合开始计数（f765 baseline=5），`floor = max(2, baseline-2)`（=3），窗口 `armed_frame+90` 帧（约 9s，f807 距 f765 约 42 帧仍在窗内；f891 约 126 帧后自然过期）。仅基线 ≥2 时启用。
- 窗口内 `_update_counts` 遇到 raw < floor（如 dense fan 输出的 1）时不更新确认计数、清 pending，保留 guarded count=5，并记录一次 `COUNT_ANOMALY_IGNORED` 事件（含 raw_count/guarded_count/floor/baseline/armed_frame/until_frame）及 `PENALTY_COUNT_GUARD` 事件；snapshot 暴露 `penalty_count_guards` 诊断。
- 效果：f807 类帧不会再产生 `下家(右):1张` 的假威胁（guarded right=5，next_opponent_count=5）；真实检测到的较高牌数（≥floor）仍正常确认，窗口过期后恢复正常更新。属于轻量防抖，未重构视觉计数模型；若需 11 张精确读数仍属后续检测优化范围。

---

## 5. 测试与复现

- 新增 `tests/test_phase13_hotfix_151229.py`（9 项）：
  1. 已结算 `+2` + 0 上浮 `plus2_penalty_window=False` → `D`；`None/True/非self/无table_ctx` 与 Gold g19 仍 `N plus2_auto_penalty_wait`；
  2. `resolve_plus2_penalty_window` 三态连续帧/徽章/动画推演；
  3. G1 f331 回放选 `蓝Reverse`，`万能+4` 标 `非法虚张风险` 且 -600；`<=30s` 保命例外无惩罚；
  4. G3 f765 合法 `万能+4` 不变；
  5. `evaluate_plus4_challenge`：`n=4` 无缺色 → `CHALLENGE_CALL`；高置信缺色 → 接受；`n<=2/3` → 接受；发起者/颜色/手牌数缺失、`parse_error`、坏 `played_counts` → 安全接受；低概率 → 接受；
  6. `challenge_prompt` 历史冻结（f890 噪声不覆盖 B/left）；
  7. f891 pipeline 回放 → `CHALLENGE_CALL (627,721)` 且单帧无历史回退 `接受加牌 (374,719)`；`_format_recommendation` 输出；
  8. 按钮配置坐标 + 预览图存在 + executor 显式 `CHALLENGE_CALL` 单 tap `(1069,691)` / legacy `P + plus4_challenge_btn` 仍 blocked / archive 独立计数；
  9. `+6/+4` 短窗防骤降：self `万能+4` CARD_PLAYED 恢复、right baseline5 floor3、连续 raw1 保持 right5 且产生 `COUNT_ANOMALY_IGNORED`、f807 类 active self 时 `next_opponent_count=5`、窗口过期释放。
- 离线评测产物：`runs/phase13_hotfix_151229/eval_track_a_v31_phase13/`（含 Gold/r02 predictions、summary、latency_vram_benchmark、report.md）。
- 全仓 pytest：`venv/bin/python -m pytest tests -q` → **356 passed in 79.45s (0:01:19)**。
- 最终冻结校验：`sha256sum data/annotations/annotations.jsonl` = `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`（未变）。
