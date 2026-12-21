# Phase 4 四次全自动对局只读诊断报告

扫描对象（只读）：`agent_audit.jsonl` / `agent_guard.jsonl` / `shadow_events.jsonl`

## 单局概览

| 运行 | 帧数 | 实际 taps | 自回合>2s空转 | 手牌未变点击 | 超时 | guard retry/suspend |
|---|---:|---:|---:|---:|---:|---:|
| 20261219_182914 | 1469 | 19 | 1 | 4 | 2 | 2 |
| 20261219_183730 | 882 | 24 | 0 | 2 | 0 | 2 |
| 20261219_184158 | 457 | 10 | 0 | 1 | 0 | 0 |
| 20261219_184805 | 663 | 32 | 0 | 6 | 2 | 0 |

## 1. 自回合 >2s 无成功动作空转

- **20261219_182914 f251–f446** (196 帧, 53.0s, 2026-12-19T18:30:32..2026-12-19T18:31:25) — 分类 `settlement_misclassified_normal_operable`; scenes={'normal': 196}, reasons={'top_card_unparsed': 196}, hand_count={0: 196}, top={'unknown': 196}

根因与修复：
- `settlement_misclassified_normal_operable`：182914 回合结束 `round_end` 之后进入结算/排行画面，旧 gate 看到计时/白色元素仍判 `normal + operable=true`，但手牌 0、顶牌 unknown，导致 53s 空转且无任何点击。已由 `runtime/match_lifecycle.py` 把 `round_end` 及该结算形态计入连续结束帧，10 帧（约 2s）后 `MATCH_ENDED` 自动退出；同时 `--continuous` 下回到 WAITING 零点击。

## 2. 手牌数未变化的点击（疑似漏点）

| 运行 | 帧 | 动作 | 角色 | 手牌前→后窗口 | 顶牌 | 分类 | 说明 |
|---|---:|---|---|---|---|---|---|
| 20261219_182914 | f70 | D | draw_pile | 4→[4, 4, 4, 4, 4, 4, 4, 4] | 万能 | wild_color_call_animation_missed_is_floated_false_kill | 顶牌万能且画面仍在「绿啦」喊色动画中：banner/shout 绿色阈值漏判动画，手牌尚未上浮(float=0) 被当作官方无牌可出误按 D，抽牌无效 |
| 20261219_182914 | f115 | P | hand_card,hand_card | 3→[3, 3, 3, 3, 3, 3, 3, 3] | 绿1 | tap_succeeded_hand_count_misread | 点击实际已出牌（随后出现动画/顶牌变化/下一推荐手牌内容改变），审计 hand_count 未变是宽手牌相邻同牌重复检测框导致，不是漏点 |
| 20261219_182914 | f450 | CHALLENGE_DECLINE | plus4_decline_btn | 1→[1, 1, 1, 1, 1, 1, 1, 1] | unknown | challenge_false_positive_lobby | 蓝色大厅/结算面板被误判为 challenge_prompt，连点两次接受加牌无效 |
| 20261219_182914 | f458 | CHALLENGE_DECLINE | plus4_decline_btn | 1→[1, 1, 1, 1, 1, 1, 1, 1] | unknown | challenge_false_positive_lobby | 蓝色大厅/结算面板被误判为 challenge_prompt，连点两次接受加牌无效 |
| 20261219_183730 | f584 | CHALLENGE_DECLINE | plus4_decline_btn | 1→[1, 1, 1, 1, 1, 1, 1, 1] | unknown | challenge_false_positive_lobby | 蓝色大厅/结算面板被误判为 challenge_prompt，连点两次接受加牌无效 |
| 20261219_183730 | f592 | CHALLENGE_DECLINE | plus4_decline_btn | 1→[1, 1, 1, 1, 1, 1, 1, 1] | unknown | challenge_false_positive_lobby | 蓝色大厅/结算面板被误判为 challenge_prompt，连点两次接受加牌无效 |
| 20261219_184158 | f229 | D | draw_pile | 9→[9, 9, 9, 9, 9, 9, 9, 9] | 万能+4 | plus4_effect_false_operable_zero_floated | 顶牌万能+4：+4 效果徽章/过渡动画盖住己方头像与计时圈 ROI，gate_operable 误判 true；手牌未上浮 (float=0) 被当作官方无牌可出，D 点抽牌无效（实际回合未到/已被跳过） |
| 20261219_184805 | f102 | D | draw_pile | 5→[5, 5, 5, 5, 5, 5, 5, 5] | 万能+4 | plus4_effect_false_operable_zero_floated | 顶牌万能+4：+4 效果徽章/过渡动画盖住己方头像与计时圈 ROI，gate_operable 误判 true；手牌未上浮 (float=0) 被当作官方无牌可出，D 点抽牌无效（实际回合未到/已被跳过） |
| 20261219_184805 | f257 | D | draw_pile | 7→[7, 7, 7, 7, 7, 7, 7, 7] | 万能+4 | plus4_effect_false_operable_zero_floated | 顶牌万能+4：+4 效果徽章/过渡动画盖住己方头像与计时圈 ROI，gate_operable 误判 true；手牌未上浮 (float=0) 被当作官方无牌可出，D 点抽牌无效（实际回合未到/已被跳过） |
| 20261219_184805 | f418 | D | draw_pile | 5→[5, 5, 5, 5, 5, 5, 5, 5] | 万能+4 | plus4_effect_false_operable_zero_floated | 实际行动方=left（其他玩家计时圈/质疑锤动画遮挡己方 strip ROI），gate_operable 误判 true；顶牌万能+4、手牌未上浮(float=0)，Bug-A 零上浮 D 规则误触发，非己方回合抽牌点击被客户端忽略 |
| 20261219_184805 | f484 | C | color_Y | 4→[4, 4, 4, 4, 4, 4, 4, 4] | unknown | single_frame_color_tap_no_hand_change_expected | 选色单帧 C 接管只点颜色按钮，手牌数不变是预期行为；下一帧离开 color_select |
| 20261219_184805 | f573 | D | draw_pile | 3→[3, 3, 3, 3, 3, 3, 3, 3] | 黄9 | draw_ok_then_draw_result_popup | 抽牌实际成功并弹出保留/打出弹窗；后续 DRAW_* 后手牌净变化被抵消 |
| 20261219_184805 | f577 | DRAW_PLAY | draw_result_play_btn | 3→[3, 3, 3, 3, 3, 3, 3, 3] | 红4 | modal_button_tap_no_hand_change_expected | 抽牌结果弹窗按钮不承诺立即改变手牌数；下一帧已离开 draw_result |

分类计数：
- `challenge_false_positive_lobby`: 4
- `draw_ok_then_draw_result_popup`: 1
- `modal_button_tap_no_hand_change_expected`: 1
- `plus4_effect_false_operable_zero_floated`: 4
- `single_frame_color_tap_no_hand_change_expected`: 1
- `tap_succeeded_hand_count_misread`: 1
- `wild_color_call_animation_missed_is_floated_false_kill`: 1

根因归类与修复对应：
- **operable 误判 / is_floated 误杀（+4 效果过渡）**：184158 f229、184805 f102/f257/f418 的顶牌均为 `万能+4`，手牌全部未上浮 (floated=0)。+4 效果徽章（f229/f257）、质疑失败锤子动画（f418）、选色超时后的过渡态（f102）污染己方计时圈 strip ROI，使 `gate_operable=true`，随后 Bug-A 把“零上浮”当作官方无牌可出并点 D；但实际并非己方回合/回合已被跳过，客户端忽略抽牌点击，手牌不变。修复：`vision_gate/gate.py` 新增己方头像红色 +4 效果徽章检测（`self_plus4_effect` → animation，f229/f257）；`uno_engine/engine.py` 对顶牌 `wild4` 且零上浮状态返回 `N (plus4_effect_zero_floated_wait)`，等待回合稳定，不再误点 D（f102/f418）。
- **动画漏判 + is_floated 误杀（万能喊色）**：182914 f70 顶牌 `万能`，画面仍有「绿啦」喊色动画，shout 绿色像素 5986 低于原 `banner_green_min=6500` 被漏判为 `normal`，手牌未上浮 (floated=0) 触发 D，抽牌无效。修复：`banner_green_min` 下调至 5500（已全量扫描 Gold/r02/captures/历史帧，仅多识别 f70 该帧，g14 等仍为 animation 零误报）。
- **settlement / lobby 误判 challenge_prompt**：182914 f450/f458、183730 f584/f592 为蓝色大厅，原 gate 仅凭 `panel_count>100000` 判 challenge_prompt 并连点 `plus4_decline_btn`，还触发 executor retry/suspend。修复：gate 增加真实两个绿色按钮模板（(508,654,259,75)/(939,654,259,75)）+ 桌面上下文（计时/己方计时圈/手牌白边）双重校验；大厅/结算无按钮不触发（详见 Task 3）。
- **tap 实际成功但 hand_count 未变**：182914 f115 P 实际打出了绿禁止（随后 animation/顶牌变绿禁止），宽手牌下相邻牌检测框重复导致 hand_count 仍显示 3；不是漏点。
- **预期不改变手牌数**：184805 f484 C 选色单帧接管（下一帧离开 color_select）、f577 DRAW_PLAY / f573 D→draw_result 弹窗路径均实际生效。
- **two-step 间隔/坐标漏点**：未发现。所有 P/UP/PC/UPC 的 hand_card 两次点击间隔均 ≥180ms 且坐标一致。
- **上一回合 turn_suspended 未解锁**：实际对局回合内未发生；4 次 retry/suspend 全部来自大厅误判 challenge_prompt。

## 3. 弹窗超时与 guard 事件

| 运行 | 帧 | 时间 | 动作/事件 | 说明 | 分类 |
|---|---:|---|---|---|---|
| 20261219_182914 | f142 | 2026-12-19T18:29:57 | PC 480 819 B / timeout | popup_timeout:color_select taps=2 | color_select_wheel_gate_missed |
| 20261219_182914 | f220 | 2026-12-19T18:30:21 | UPC 544 809 B / timeout | popup_timeout:color_select taps=3 | color_select_wheel_gate_missed |
| 20261219_182914 | - | 2026-12-19T18:31:29 | retry CHALLENGE_DECLINE | retry=1 reason=- | challenge_false_positive_lobby_retry_or_suspend |
| 20261219_182914 | - | 2026-12-19T18:31:31 | suspend CHALLENGE_DECLINE | retry=- reason=stuck_after_retry | challenge_false_positive_lobby_retry_or_suspend |
| 20261219_183730 | - | 2026-12-19T18:40:17 | retry CHALLENGE_DECLINE | retry=1 reason=- | challenge_false_positive_lobby_retry_or_suspend |
| 20261219_183730 | - | 2026-12-19T18:40:19 | suspend CHALLENGE_DECLINE | retry=- reason=stuck_after_retry | challenge_false_positive_lobby_retry_or_suspend |
| 20261219_184805 | f62 | 2026-12-19T18:48:24 | PC 385 820 Y / timeout | popup_timeout:color_select taps=2 | color_select_wheel_gate_missed |
| 20261219_184805 | f372 | 2026-12-19T18:49:54 | PC 385 820 Y / timeout | popup_timeout:color_select taps=2 | color_select_wheel_gate_missed |

## 4. 两步点击间隔审计

- 共审计 32 个 P/UP/PC/UPC 动作；异常 0 个。
- 两步 hand_card 点击间隔范围：197.2–211.6 ms（均 ≥180ms 设计值附近）。
