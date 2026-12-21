# M1 数据体检、未见新局盲测与标注草稿预生成（m1_triage_20261218）

- 生成时间: `2026-12-18T23:10:10+08:00`
- 脚本: `tools/triage_captures_v1.py`（离线、只读原始 PNG/旧 GT；**未修改任何 vision_gate / hand_slot_cv_spike 阈值或参数**）
- 冻结旧 `data/annotations/annotations.jsonl` SHA256 前后: `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3` → `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`（一致=True）
- 采集数据: `518` 帧 / `130` burst / `5` 局；game_mode={'duo': 518}；event_tag={'animation': 518}；source={'adb_execout': 518}；分辨率一致性=True（尺寸不匹配 0 帧，均 1706x960）

> 说明：本轮按用户补充说明，5 局全部为 **duo 双人模式**，单人模式不作为当前缺口统计；所有分桶/标签均为冻结模型或启发式候选，**不是人工 GT**。

## 1. 5 局原始数据体检

### 1.1 每局概览与采集耗时

| round_id | burst 数 | 帧数 | burst帧数分布 | 分辨率 ok | capture_ms P50 / P95 / max | 实际帧间隔 P50 / P95 (s) | 对局时长 (s) |
|:--|--:|--:|:--|:--|:--|:--|--:|
| r20261218_01 | 14 | 56 | {4: 14} | 56/56 | 401.425 / 438.945 / 501.75 | 0.591 / 0.607 | 76.12 |
| r20261218_02 | 27 | 107 | {4: 26, 3: 1} | 107/107 | 402.51 / 451.851 / 528.93 | 0.594 / 0.617 | 191.76 |
| r20261218_03 | 24 | 96 | {4: 24} | 96/96 | 405.255 / 442.067 / 512.25 | 0.595 / 0.627 | 193.71 |
| r20261218_04 | 34 | 136 | {4: 34} | 136/136 | 406.715 / 446.082 / 514.73 | 0.599 / 0.634 | 235.65 |
| r20261218_05 | 31 | 123 | {4: 30, 3: 1} | 123/123 | 407.96 / 440.752 / 497.26 | 0.598 / 0.631 | 194.4 |

- **实际对局 ADB 抓帧 `capture_ms` 总体**: n=518 P50=405.205 P95=444.33 max=528.93 mean=400.935 ms。（M0 空闲 probe 单次约 165 ms；真实对局中 P50 ≈ 405.205 ms，约为 probe 的 2.4×，阶段三采集优化应以本表实际对局分布为依据。）
- 实际 burst 内帧间隔（timestamp 差值）总体: n=388 P50=0.597 P95=0.628 max=0.698 mean=0.591 s（manifest 配置 `interval_ms=180`，实际受抓帧耗时影响更大）。
- 帧数与 burst 完整性: 128/130 个 burst 为完整 f0–f3 四帧；不完整 burst 2 个: [{'round_id': 'r20261218_02', 'burst_id': 'b0041', 'frame_idxs': [0, 1, 2], 'n_frames': 3}, {'round_id': 'r20261218_05', 'burst_id': 'b0130', 'frame_idxs': [0, 1, 2], 'n_frames': 3}]。

### 1.2 自动分桶汇总（互斥主桶 + 多标签候选）

**主桶（互斥，按优先级：结算/大厅 > challenge > draw_result > color_select > 2张手牌 > 7+宽手牌 > operable_normal > animation_or_other）**

| primary_bucket | 帧数 | 占比 |
|:--|--:|--:|
| animation_or_other | 218 | 42.1% |
| wide_hand_7plus | 128 | 24.7% |
| operable_normal | 87 | 16.8% |
| two_card_uno_candidate | 42 | 8.1% |
| round_end_or_lobby | 25 | 4.8% |
| draw_result_candidate | 9 | 1.7% |
| challenge_candidate | 7 | 1.4% |
| color_select_candidate | 2 | 0.4% |

**多标签候选计数（可重叠，直接对应任务要求的桶名）**

| 候选桶 | 帧数 | 说明 |
|:--|--:|:--|
| operable_normal | 170 | gate_operable=True 且 scene=normal |
| two_card_uno_candidate | 42 | scene=normal 且纯CV预测手牌=2（其中 operable 子集见下） |
| wide_hand_7plus | 129 | 纯CV预测 7–15 张且非结算/大厅帧 |
| color_select_candidate | 2 | scene=color_select 或 flag color_select |
| draw_result_candidate | 9 | scene=draw_result 或 flag draw_result |
| challenge_candidate | 7 | scene=challenge_prompt 或 flag challenge_prompt |
| round_end_or_lobby | 25 | 疑似结算/大厅/非牌桌帧（规则见下） |
| animation_or_other | 120 | scene∈{animation,other} 且非上述结算/大厅嫌疑 |

- 子计数: `two_card_operable`=16；wide 分桶 `7–9`=121 / `10–12`=8 / `13+`=0；`multi_card_hint`=2。

### 1.3 疑似大厅/非对局/结算帧与冗余去重

- 自动标记疑似结算/大厅/非牌桌帧: **25 帧**（其中 gate_operable=True 的帧数 = 0，即这些帧均不会进入可行动态）；原因计数: {'gate_scene_round_end': 16, 'almost_no_hand_white_transition': 10, 'all_effective_color_scores_zero': 5, 'hidden_timer_board_overlay': 6, 'lobby_menu_darkblue_panel': 2}。
- 逐帧明细（`image_id` / scene / reasons）:
  - `cap_000161` r20261218_02 b0041 f0 scene=round_end reasons=['gate_scene_round_end', 'almost_no_hand_white_transition']
  - `cap_000162` r20261218_02 b0041 f1 scene=round_end reasons=['gate_scene_round_end', 'almost_no_hand_white_transition']
  - `cap_000163` r20261218_02 b0041 f2 scene=round_end reasons=['gate_scene_round_end', 'almost_no_hand_white_transition']
  - `cap_000256` r20261218_03 b0065 f0 scene=round_end reasons=['gate_scene_round_end']
  - `cap_000257` r20261218_03 b0065 f1 scene=round_end reasons=['gate_scene_round_end']
  - `cap_000258` r20261218_03 b0065 f2 scene=round_end reasons=['gate_scene_round_end']
  - `cap_000259` r20261218_03 b0065 f3 scene=round_end reasons=['gate_scene_round_end']
  - `cap_000385` r20261218_04 b0097 f1 scene=round_end reasons=['gate_scene_round_end']
  - `cap_000386` r20261218_04 b0097 f2 scene=round_end reasons=['gate_scene_round_end']
  - `cap_000387` r20261218_04 b0097 f3 scene=round_end reasons=['gate_scene_round_end']
  - `cap_000388` r20261218_04 b0098 f0 scene=animation reasons=['all_effective_color_scores_zero', 'hidden_timer_board_overlay']
  - `cap_000389` r20261218_04 b0098 f1 scene=animation reasons=['all_effective_color_scores_zero', 'hidden_timer_board_overlay']
  - `cap_000390` r20261218_04 b0098 f2 scene=animation reasons=['all_effective_color_scores_zero', 'hidden_timer_board_overlay']
  - `cap_000391` r20261218_04 b0098 f3 scene=animation reasons=['all_effective_color_scores_zero', 'hidden_timer_board_overlay']
  - `cap_000392` r20261218_04 b0099 f0 scene=animation reasons=['all_effective_color_scores_zero', 'hidden_timer_board_overlay', 'almost_no_hand_white_transition']
  - `cap_000393` r20261218_04 b0099 f1 scene=animation reasons=['almost_no_hand_white_transition']
  - `cap_000394` r20261218_04 b0099 f2 scene=challenge_prompt reasons=['lobby_menu_darkblue_panel']
  - `cap_000395` r20261218_04 b0099 f3 scene=draw_result reasons=['lobby_menu_darkblue_panel']
  - `cap_000512` r20261218_05 b0129 f0 scene=round_end reasons=['gate_scene_round_end', 'almost_no_hand_white_transition']
  - `cap_000513` r20261218_05 b0129 f1 scene=round_end reasons=['gate_scene_round_end', 'almost_no_hand_white_transition']
  - `cap_000514` r20261218_05 b0129 f2 scene=round_end reasons=['gate_scene_round_end', 'almost_no_hand_white_transition']
  - `cap_000515` r20261218_05 b0129 f3 scene=round_end reasons=['gate_scene_round_end', 'almost_no_hand_white_transition']
  - `cap_000516` r20261218_05 b0130 f0 scene=round_end reasons=['gate_scene_round_end', 'almost_no_hand_white_transition']
  - `cap_000517` r20261218_05 b0130 f1 scene=round_end reasons=['gate_scene_round_end']
  - `cap_000518` r20261218_05 b0130 f2 scene=animation reasons=['hidden_timer_board_overlay']
- 目检确认（lobby_menu_ids=['cap_000394', 'cap_000395']）：`round_end` 与全零色分/隐藏计时器帧多为「胜利/结算排行/再试一次吧」画面；少量 `animation + hand_empty` 为下一局发牌或 UNO splash 过渡；**发现 2 帧典型「经典/双人」大厅菜单帧**（`cap_000394` r04 b0099 f2、`cap_000395` b0099 f3，位于结算/UNO splash 之后），冻结 vision_gate 分别误触发为 `challenge_prompt` / `draw_result`（popup flag），但 `gate_operable` 均为 False；triage 以底部暗蓝面板像素占比启发式将其标为 `lobby_menu_darkblue_panel`（非模型阈值），已从 challenge/draw_result 候选桶移入 round_end_or_lobby；两帧均出现在 `audit_vis/gate_round_end_lobby_all.png` 以及对应 scene 全量审计图中。

- 去重建议（仅标记，不删原图）: 签名=mean absolute diff on 64x36 grayscale signature (0-255)，阈值 near=2.5 / very_near=1.0；精确 SHA256 重复组=0（额外帧 0）；近冗余建议帧合计 **94**（同 burst 93，跨 burst 1）。
- burst 内相邻帧 MAE: n=388 P50=5.731 P95=17.193 max=83.757 mean=7.582；burst 内全部两两 MAE: n=774 P50=8.839 P95=21.216 max=83.766 mean=10.001；跨 burst 最近邻 MAE: n=518 P50=9.812 P95=14.496 max=44.158 mean=9.954；近似静态 burst=2/130。
- 阈值敏感性（仅去重启发式）: {"1.0": {"same_burst_redundant": 8, "cross_burst_redundant": 0}, "2.5": {"same_burst_redundant": 93, "cross_burst_redundant": 1}, "5.0": {"same_burst_redundant": 181, "cross_burst_redundant": 4}}

### 1.4 配额缺口对照（`docs/TRACK_A_MVP_PLAN_V2.md` §5）

| 场景 | 配额目标 | 当前候选/观测 | 结论 | 依据 |
|:--|--:|:--|:--|:--|
| P (可行动普通回合) | 200 | 170 | 不足 | vision_gate gate_operable & scene=normal（仅为候选，非人工标签） |
| UP / UPC / PC 两牌UNO复合 | 各30 | 16 | 严重不足/无法自动确认 | 仅 16 帧 operable+2张手牌可作为载体；无动作标签识别能力，已确认 0 |
| C (选色弹窗) | 30 | 2 | 严重不足 | vision_gate scene=color_select / flag color_select |
| D (摸牌/跳过动作) | 30 | 未标注 | 无法从现有自动结果计数（需人工动作标注） | gate_operable 候选 170 帧，可能包含 D，但无动作 GT |
| draw_result 弹窗 | 30 | 9 | 不足 | vision_gate scene=draw_result / flag draw_result |
| challenge_prompt (+4质疑) | 30 | 7 | 严重不足 | vision_gate scene=challenge_prompt / flag challenge_prompt |
| multi_reveal 多牌展示 | 30 | 2 | 严重不足/检测能力缺失 | vision_gate 无 multi_reveal scene，仅 flag other_multi_card 线索 |
| 7+ 宽手牌 | 20 | 129 | 数量充足（需人工核验精度） | 纯CV预测 7-9:121 / 10-12:8 / 13+:0；低置信 56 帧 |
| animation 过渡帧 | 50 | 126 | 数量充足 | vision_gate scene=animation（含部分结算/过渡误分，见审计） |
| round_end / lobby 结算大厅 | 30 | 25 | 不足 | gate round_end + 全零色分/隐藏计时器/无手牌过渡；且多为同 burst 重复，去重后更少 |
| other / N 负样本 | 80 | 348 | 充足 | 非 operable 帧（含 animation/弹窗/结算/过渡） |
| 单人模式 | 0（本轮不计） | 0 | 按补充说明：本轮仅双人模式 MVP，单人暂不作为当前缺口 | 5 局 game_mode 全为 duo |

**缺口摘要（严重点名）**：
1. **C 选色弹窗 0/严重不足**: 仅预测 2 帧（目标 30）。
2. **UP/UPC/PC 复合动作**: 无动作识别/标签，无法自动确认；仅有 16 帧 operable+2张手牌载体，远不足以支撑 UP/UPC/PC 各≥30。
3. **challenge_prompt**: 预测 7 帧（目标 30），严重不足。
4. **draw_result**: 预测 9 帧（目标 30），不足。
5. **multi_reveal**: vision_gate 无 multi_reveal scene，仅 other_multi_card 线索 2 帧，严重不足/需补采并人工标注。
6. **round_end/lobby**: 疑似 25 帧且同 burst 重复多，去重后 <30，仍不足。
7. **P 可行动普通回合**: operable_normal 候选 170 / 200，且部分在 wide/two-card 主桶中；数量接近但未完全达标（候选未按人工动作确认，D/N 等动作分布未知）。
8. **7+ 宽手牌与 animation**: 数量充足（wide 129 帧 vs 20；animation 126 帧 vs 50），但 wide 低置信几何 56 帧需人工/路线 B 核验。
9. **单人模式**: 5 局均 duo，按补充说明本轮不计缺口。

## 2. 未见新局盲测结果与可视化抽检

### 2.1 vision_gate 盲测体检（阈值冻结、零调参）

- scene 分布: {'animation': 126, 'normal': 355, 'draw_result': 10, 'round_end': 16, 'challenge_prompt': 8, 'color_select': 2, 'other': 1}；gate_operable: **170/518 = 0.3282**；effective_color 分布: {'Y': 151, 'B': 78, 'G': 135, 'R': 154}。
- flags 触发计数: {'center_occluded': 136, 'banner_animation': 64, 'ring_self': 212, 'draw_result': 10, 'popup': 18, 'other_multi_card': 2, 'hand_empty': 27, 'round_end': 16, 'challenge_prompt': 8, 'color_select': 2}。
- `margin_ratio`（剔除 second=0 导致的 ≥1e6 极端值后）: n=488 P50=6.912 P95=44.284 max=1805.419 mean=16.708；极端 ≥1e6 帧数=30（全部为第二色分数为 0：['cap_000005', 'cap_000013', 'cap_000021', 'cap_000025', 'cap_000069', 'cap_000073', 'cap_000085', 'cap_000100', 'cap_000101', 'cap_000113', 'cap_000163', 'cap_000196', 'cap_000200', 'cap_000208', 'cap_000212', 'cap_000232', 'cap_000285', 'cap_000300', 'cap_000340', 'cap_000436', 'cap_000448', 'cap_000449', 'cap_000476', 'cap_000508', 'cap_000512', 'cap_000513', 'cap_000514', 'cap_000515', 'cap_000517', 'cap_000518']）；operable 子集: n=170 P50=7.203 P95=29.234 max=150.577 mean=11.067。
- 计算耗时: total_ms n=518 P50=60.48 P95=63.196 max=69.072 mean=60.314（冻结实现，CPU）。
- 可视化诊断图: `/home/darling/projects/uno-auto/runs/m1_triage_20261218/audit_vis/gate_low_margin_15.png`（margin_ratio 最低 15 帧）；`/home/darling/projects/uno-auto/runs/m1_triage_20261218/audit_vis/gate_color_select_all.png`（全部 color_select）；`/home/darling/projects/uno-auto/runs/m1_triage_20261218/audit_vis/gate_draw_result_all.png`（全部 draw_result）；`/home/darling/projects/uno-auto/runs/m1_triage_20261218/audit_vis/gate_challenge_all.png`（全部 challenge_prompt）；`/home/darling/projects/uno-auto/runs/m1_triage_20261218/audit_vis/gate_round_end_lobby_all.png`（全部疑似结算/大厅/非牌桌帧）；`/home/darling/projects/uno-auto/runs/m1_triage_20261218/audit_vis/gate_animation_sample15.png`（非结算 animation 抽样 15 帧）。
- **目检结论（对照 diagnostic sheets）**：
  - 弹窗/选色面：`color_select` 2 帧均为真实四色选色轮盘；`challenge_prompt` 8 帧中 7 帧为真实 +4 质疑弹窗、1 帧（cap_000394）为「经典」大厅菜单误触发；`draw_result` 10 帧中 9 帧为真实摸牌/抽牌结果画面、1 帧（cap_000395）为「经典/倍数」大厅菜单误触发。上述 scene/flags 命中帧 `gate_operable` 全部为 False，门控安全；误触发已在 triage 桶中剔除。
  - 结算/非牌桌帧：vision_gate 将 16 帧判为 round_end，另有「胜利/再试一次吧/UNO splash/发牌过渡」被判为 animation，加上 2 帧大厅菜单误触发，共 25 帧由 triage 标为结算/非牌桌/大厅嫌疑；这些帧 `gate_operable` 均为 False，不会产生可行动误报。
  - 弹窗漏检抽检：导出图中所有可见选色轮盘 / +4质疑 / 摸牌结果画面均被对应 scene 命中；低 margin 15 帧与 animation 抽样 15 帧中未见被漏判为 normal/operable 的弹窗（未逐帧目检全部 518 帧，最终以人工确认为准）。
  - 色判低置信：最低 margin_ratio 前 15 中前 5 帧为全零色分的结算板（cap_000388–392, mr=1.0, op=False）；可行动低 margin 帧主要为蓝/绿近并列（cap_000272 G/B=1.007、cap_000211 B/G=1.010、cap_000091 B/G=1.065、cap_000081 B/G=1.108、cap_000431 G/B=1.114），红/黄近并列多出现在非 operable animation（如 cap_000140/261/331 等）；这些帧应作为人工复核/负样本重点，盲测阶段不调阈值。

### 2.2 纯 CV 手牌槽位（hand_slot_cv_spike）盲测：重点 7+ 宽手牌

- 全量槽数分布: {'0': 42, '1': 44, '2': 59, '3': 39, '4': 85, '5': 65, '6': 55, '7': 47, '8': 48, '9': 26, '10': 8}。
- 宽手牌（预测 >=7）共 **129** 帧: 7–9 张 **121**（7:47 / 8:48 / 9:26），10–12 张 **8**（10:8 / 11-12:0），13+ 张 **0**；按局分布 {'r20261218_01': 12, 'r20261218_02': 40, 'r20261218_03': 21, 'r20261218_04': 36, 'r20261218_05': 20}；按 scene {'animation': 16, 'normal': 112, 'draw_result': 1}。
- 几何低置信（冻结 `SUSPICIOUS_MIN_GAP_PX=40`/杂散单边/schema 等规则；未调参）: 全量 **95** 帧 {'narrow_slot_gap<40px': 78, 'single_stray_stripe_zero_slots': 17, 'schema_box_invalid': 2}；其中宽手牌低置信 **56**/129 = 0.4341；宽手牌窄间距(<40px) **56** 帧（主要为 9–10 张密集叠牌，槽间距约 25–35px）。
- 底部围栏与协议: 全部生成框 **2301** 个，中心 `y_norm>=550` **2301/2301 = 100.00%**（顶部边也 2301/2301），协议 `P x y` 可解析 2301/2301；全量最小中心 `y_norm=796`。
- schema 几何校验: `schema_ok` 框 **2298/2301**，异常帧 **2** 帧（['cap_000060', 'cap_000436']）：出现极窄槽（宽 5–7px）导致 `clickable_box` inset 后宽度=0，虽然是动画/多牌过渡边缘帧，但必须被 confidence/人工复核拦截，不能进入训练正样本；详见 `/home/darling/projects/uno-auto/runs/m1_triage_20261218/audit_vis/hand_lowconf_sample25.png`。
- 可视化: 所有 7+ 宽手牌与低置信/异常槽逐帧切槽图在 `audit_vis/hand_cv/`；宽手牌 25 帧拼图 `/home/darling/projects/uno-auto/runs/m1_triage_20261218/audit_vis/hand_wide_7plus_sample25.png`；槽距异常/低置信 25 帧拼图 `/home/darling/projects/uno-auto/runs/m1_triage_20261218/audit_vis/hand_lowconf_sample25.png`。
- **目检结论与路线判断**：
  - 宽手牌下白边竖线仍能稳定给出槽位分割线，绝大多数 7–9 张帧切槽与卡面左右边界对齐；所有框围栏 100% 满足。
  - 密集 9–10 张帧槽间距 25–35px（低于冻结 suspicious 阈值 40px），部分帧出现 1–2 个极窄伪槽（宽 5–7px），且低置信帧比例高（见上）；这些帧需靠 geometric confidence / 人工复核 / debounce 拦截。
  - **初步客观判断**：纯 CV 在未见新局宽手牌上仍可作为 **M3 的强基线/伪框生成器**，但紧密叠牌/极窄槽下不能 100% 信任；鉴于冻结规则已能自动标出低置信（无需调参），**建议保留路线 A 作为默认候选，同时启动 V2 备选路线 B（YOLO 左侧露出窄条）的 M3 A/B 对照准备**；在低置信宽手牌（尤其是 9–10 张窄间距帧）未通过人工核验前，不将纯 CV 伪框直接作为训练标签。

### 2.3 真实连拍序列多帧去抖（Debounce）离线模拟

> 口径：按 manifest burst_id 分组，帧序按 frame_idx；比较连续 2 帧一致（相邻对相等）、连续 3 帧窗口全相等、整 burst 全相等；并用四元组 `(gate_operable, scene, effective_color, pred_slot_count)` 模拟可行动帧 2/3 帧稳定通过率。

| 字段 | 相邻2帧一致率 | 3帧窗口一致率 | 整burst一致率 | f0跳变后尾稳定窗口数 |
|:--|--:|--:|--:|--:|
| gate_operable | 0.8814 (342/388) | 0.7868 (203/258) | 0.7154 (93/130) | 11 |
| scene | 0.8015 (311/388) | 0.5891 (152/258) | 0.5 (65/130) | 18 |
| effective_color | 0.8789 (341/388) | 0.8217 (212/258) | 0.7615 (99/130) | 9 |
| 手牌槽数 | 0.8015 (311/388) | 0.6899 (178/258) | 0.5308 (69/130) | 34 |
| 四元组联合 | 0.5851 (227/388) | 0.3876 (100/258) | 0.2769 (36/130) | 21 |

- 原始 `gate_operable=True` 帧: **170**；2 帧稳定后保留 **94**（保留率 0.5529），3 帧稳定后保留 **53**（保留率 0.3118）；被 2 帧稳定规则拦住的瞬时 operable 帧 **76** 个。
- 含 operable 帧的 burst: 原始 63 → 2帧稳定后 41 → 3帧稳定后 32。
- 结论：scene/gate_operable 在多数 4 帧 burst 内稳定（相邻一致率高），但 `effective_color` 与 `hand_slot_count` 在过渡帧波动明显；多帧去抖可直接拦截 f0 过渡跳变与 op 瞬时误触（具体保留/拦截数量见上表），建议行动前至少要求连续 2–3 帧 `gate_operable + scene` 稳定。

## 3. 精选关键帧、防泄漏 split 与零成本预标注草稿

- 精选关键帧总数: **200**（目标范围 150–250；已排除 2 帧 CV schema 几何异常帧 ['cap_000060', 'cap_000436']，原始 PNG 未删除）。
- 选择规则: 按价值优先级分层（所有稀有弹窗场景→结算/大厅负样本→animation 代表→7+/密集宽手牌→2张手牌→硬负样本→operable normal→多样补齐）；帧级去重 min MAE≥2.5，每 burst ≤2 帧；明细见 `selected_keyframes.json`。
- 按 split: {'test': 42, 'train': 125, 'val': 33}；按局: {'r20261218_01': 24, 'r20261218_02': 42, 'r20261218_03': 33, 'r20261218_04': 56, 'r20261218_05': 45}；按主桶: {'animation_or_other': 41, 'challenge_candidate': 4, 'color_select_candidate': 2, 'draw_result_candidate': 7, 'operable_normal': 52, 'round_end_or_lobby': 11, 'two_card_uno_candidate': 28, 'wide_hand_7plus': 55}；按 scene: {'animation': 23, 'challenge_prompt': 5, 'color_select': 2, 'draw_result': 7, 'normal': 157, 'round_end': 6}；按槽数段: {'0': 13, '1-2': 44, '10-12': 4, '3-6': 87, '7-9': 52}；7+ 宽手牌选中 56 帧（其中低置信 27 帧），operable 选中 97 帧。
- 建议 round 级 split（由 `schema_v1.assign_round_splits(seed='track_a_v1')` 确定性生成，同一 round/burst 不跨 split）：`{'r20261218_05': 'train', 'r20261218_04': 'train', 'r20261218_01': 'train', 'r20261218_03': 'val', 'r20261218_02': 'test'}`。

- 预标注草稿: `/home/darling/projects/uno-auto/runs/m1_triage_20261218/draft_cv_v1.jsonl`（200 条）。- `annotated_by` 全为 `draft_model`，`draft_source=vision_gate`；未写入 `data/annotations_track_a_v1.jsonl`（该 GT 文件仍为空占位）。
- 每条草稿预填字段: `effective_color`、`ui_state`（由 vision_gate scene/flags 映射）、`top_card.top_card_box`（vision_gate 固定 top_card ROI，动画/round_end 为 null）、`hand_slots`（visible_box/clickable_box/visible_width_px，来自冻结 hand_slot_cv_spike）、`hand_count`（预测槽数）；牌面 `color/symbol` 全部留 `UNKNOWN` 待人工/后续预标注；`hand_cards_complete=false`。
- 草稿校验冒烟: `validated=true` 条数=200/200；`annotate_track_a.load_drafts_file` 载入=200；工具预览加载=ok。
- 浏览器复核一键命令：
```bash
python3 tools/annotate_track_a.py --annotations data/annotations_track_a_v1.jsonl --captures data/captures_track_a_v1 --draft runs/m1_triage_20261218/draft_cv_v1.jsonl --no-auto-draft
# 打开 http://127.0.0.1:8765  (若希望额外加载自动 vision_gate 草稿可去掉 --no-auto-draft；本 draft 已含 vision_gate 字段)
```

## 4. 下一步成本与补采建议

### 4.1 DeepSeek Flash 离线手牌牌名预标注估算（仅估算，本轮未发起任何 API 调用）

- 对象：仅精选关键帧 **200** 帧（非全量 518 帧）；假设 1 帧=1 次请求（整图或 hand ROI，非 thinking，失败重试不计；若顶牌另发 ROI 则请求数翻倍为 400）。
- 请求数：**200**（若同时请求顶牌 ROI 预标注则为 400）。
- 耗时（按历史 DeepSeek Probe/动作延迟参考 P50=5.43s / P95 probe=6.482s / 动作尾延迟 P95=32.935s）：
  - 顺序串行：中位约 **1086.0 s ≈ 18.1 min**；P95(probe) 约 **1296.4 s ≈ 21.6 min**；按动作 P95 尾延迟上限约 **6587.0 s ≈ 1.83 h**。
  - 4 并发粗略估算：中位约 271.5 s ≈ 4.5 min；P95(probe) 约 324.1 s ≈ 5.4 min（受网关/限流影响未计）。
- 费用（按历史参考单价：单次 $0.00031–$0.00126 peak，典型 ≈ $0.000786，off-peak ≈ $0.000393；实际以官方 usage/账单为准）：
  - 典型 ≈ **$0.1572**；峰值上限（最贵单价 × 请求数）≈ **$0.2520**；再加 20% 重试余量 ≈ **$0.3024**；off-peak ≈ **$0.0786**。
  - 结论：如获批，优先只对精选帧做 1 次手牌牌名预标注，预算上限可控制在 **<$1**（实际典型为几美分~十几美分）；数据外发到 DeepSeek 官方 API 仍需用户明确授权。

### 4.2 接下来：先核对草稿还是先补采？

- **建议：先按缺口清单补采 2–3 局稀缺场景，再统一人工标注**；理由是当前 5 局虽是真实 duo 双人对局且 normal/宽手牌/2张手牌素材充足，但稀缺弹窗与复合动作几乎为空（C=2/30、challenge=7/30、draw_result=9/30、multi_reveal 检测≈2、UP/UPC/PC 无确认标签、round_end/lobby 去重后不足 30），现在先标注 200 帧会导致后续补采批次再次单独标注，并增加 split/版本管理成本。
- 前置小动作（可选，5–10 分钟）：先用浏览器加载 `--draft` 抽检 5–10 帧，确认草稿字段/画框/保存流程正常（小规模冒烟，不展开全量标注）。
- 补采建议：优先用交互/短 burst 针对 C 选色弹窗、challenge 质疑、draw_result、multi_reveal、两牌 UNO 的 UP/UPC/PC 时刻、round_end；同时由于本次 `change` 采集使 manifest `event_tag` 全为 `animation`，后续建议边看边用交互模式打标签，或在标注时由人工改 `event_tag`/备注；补采后重跑本脚本增量生成新版 draft，再统一核对。

## 5. 产物清单

- `runs/m1_triage_20261218/triage_report.md`（本报告）
- `runs/m1_triage_20261218/triage_summary.json`、`per_frame.jsonl`、`metrics/signatures.npy`
- `runs/m1_triage_20261218/selected_keyframes.json`、`draft_cv_v1.jsonl`
- 诊断可视化: `audit_vis/`（gate_contact sheets: `gate_low_margin_15.png`, `gate_color_select_all.png`, `gate_draw_result_all.png`, `gate_challenge_all.png`, `gate_round_end_lobby_all.png`, `gate_animation_sample15.png`；hand sheets: `hand_wide_7plus_sample25.png`, `hand_lowconf_sample25.png`；逐帧切槽图 `audit_vis/hand_cv/`）
