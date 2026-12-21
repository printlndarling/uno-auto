# Phase 4 闭合验证报告（离线只读）

## Task 1 — 万能+4 / 万能 选色根因与修复回放

- 真实四色轮盘帧 6: 全部 `color_select` + `C <color>` -> PASS
  - `data/captures_track_a_v1/frames/r20261218_05/cap_000457_f01.png`: color_select C Y reason=color_select_dialog shape=True
  - `data/captures_track_a_v1/frames/r20261218_05/cap_000458_f02.png`: color_select C Y reason=color_select_dialog shape=True
  - `data/captures_track_a_v1/frames/r20261218_05/cap_000505_f01.png`: color_select C Y reason=color_select_dialog shape=True
  - `data/captures_track_a_v1/frames/r20261218_05/cap_000506_f02.png`: color_select C Y reason=color_select_dialog shape=True
  - `data/captures_track_a_v1/frames/r20261218_05/cap_000507_f03.png`: color_select C Y reason=color_select_dialog shape=True
  - `runs/agent_auto_20261219_184805/frame_000484_rec.png`: color_select C Y reason=color_select_dialog shape=True
- 3D 方块/g14/高面板负样本 8: 零 color_select 误判 -> PASS
  - `data/screenshots/game/uno_duo_g14.png`: animation N
  - `data/captures_track_a_v1/frames/r20261218_02/cap_000077_f00.png`: animation N
  - `data/captures_track_a_v1/frames/r20261218_02/cap_000078_f01.png`: animation N
  - `data/captures_track_a_v1/frames/r20261218_02/cap_000075_f02.png`: normal N
  - `data/captures_track_a_v1/frames/r20261218_04/cap_000312_f00.png`: animation N
  - `data/captures_track_a_v1/frames/r20261218_04/cap_000313_f01.png`: animation N
  - `data/captures_track_a_v1/frames/r20261218_02/cap_000137_f00.png`: animation N
  - `data/captures_track_a_v1/frames/r20261218_02/cap_000138_f01.png`: animation N
- 182914 f142 历史=PC `PC 480 819 B` 手牌 3 -> 下帧 animation 手牌 2；重放触发帧=PC `PC 482 818 B` -> 真实轮盘 `data/captures_track_a_v1/frames/r20261218_05/cap_000457_f01.png` = color_select `C Y`；inline=ok taps=3 planned_color=(754, 504) -> PASS；独立 C 接管=ok taps=[(951, 505)] expected=(951, 505) -> PASS
- 182914 f220 历史=UPC `UPC 544 809 B` 手牌 2 -> 下帧 animation 手牌 0；重放触发帧=PC `PC 504 810 B` -> 真实轮盘 `data/captures_track_a_v1/frames/r20261218_05/cap_000458_f02.png` = color_select `C Y`；inline=ok taps=3 planned_color=(754, 504) -> PASS；独立 C 接管=ok taps=[(951, 505)] expected=(951, 505) -> PASS
- 184805 f62 历史=PC `PC 385 820 Y` 手牌 6 -> 下帧 animation 手牌 5；重放触发帧=PC `PC 384 819 B` -> 真实轮盘 `data/captures_track_a_v1/frames/r20261218_05/cap_000505_f01.png` = color_select `C Y`；inline=ok taps=3 planned_color=(754, 504) -> PASS；独立 C 接管=ok taps=[(951, 505)] expected=(951, 505) -> PASS
- 184805 f372 历史=PC `PC 385 820 Y` 手牌 6 -> 下帧 animation 手牌 5；重放触发帧=PC `PC 384 820 Y` -> 真实轮盘 `data/captures_track_a_v1/frames/r20261218_05/cap_000506_f02.png` = color_select `C Y`；inline=ok taps=3 planned_color=(951, 505) -> PASS；独立 C 接管=ok taps=[(951, 505)] expected=(951, 505) -> PASS
- 正常万能回归 `182914_f61_wild_to_G`: normal PC 504 815 G -> PASS
- 正常万能回归 `184805_f484_wild_to_Y`: color_select C Y -> PASS
- Task 1 结论: PASS

## Task 2 — 四次运行偶发超时/漏点诊断与修复

- 己方回合 >2s 无动作间隙: 1
- 点击后手牌未变化: 13 起，分类={'wild_color_call_animation_missed_is_floated_false_kill': 1, 'tap_succeeded_hand_count_misread': 1, 'challenge_false_positive_lobby': 4, 'plus4_effect_false_operable_zero_floated': 4, 'single_frame_color_tap_no_hand_change_expected': 1, 'draw_ok_then_draw_result_popup': 1, 'modal_button_tap_no_hand_change_expected': 1}
- popup_timeout: 4；两步点击异常: 0
- 修复后 182914 f70: scene=animation action=N reason=not_self_turn:unknown operable=False flags={'ring_self': True, 'challenge_table_context': True, 'banner_animation': True}
- 修复后 184158 f229: scene=animation action=N reason=not_self_turn:unknown operable=False flags={'ring_self': True, 'challenge_table_context': True, 'self_plus4_effect': True}
- 修复后 184805 f102: scene=normal action=N reason=plus4_effect_zero_floated_wait operable=True flags={'ring_self': True, 'challenge_table_context': True}
- 修复后 184805 f257: scene=animation action=N reason=not_self_turn:unknown operable=False flags={'ring_self': True, 'challenge_table_context': True, 'self_plus4_effect': True}
- 修复后 184805 f418: scene=normal action=N reason=plus4_effect_zero_floated_wait operable=True flags={'ring_self': True, 'challenge_table_context': True}
- Task 2 修复帧检查: PASS

## Task 3 — 结算/大厅 challenge 误点修复 + 四局自动退出回放

- 大厅帧 182914 frame_000450_rec.png: scene=animation action=N operable=False challenge_buttons=False is_challenge=False
- 大厅帧 182914 frame_000458_rec.png: scene=animation action=N operable=False challenge_buttons=False is_challenge=False
- 大厅帧 183730 frame_000584_rec.png: scene=animation action=N operable=False challenge_buttons=False is_challenge=False
- 大厅帧 183730 frame_000592_rec.png: scene=animation action=N operable=False challenge_buttons=False is_challenge=False
- 大厅序列真实 agent loop 回放（lifecycle 关闭隔离验证）: taps=0 executed=0 -> PASS
- 真实 challenge 帧 gold_g30: scene=challenge_prompt P 选择=接受加牌 reason=challenge_prompt_auto_decline -> PASS
- 真实 challenge 帧 gold_g42: scene=challenge_prompt P 选择=接受加牌 reason=challenge_prompt_auto_decline -> PASS
- 真实 challenge 帧 run_184158_f221: scene=challenge_prompt P 选择=接受加牌 reason=challenge_prompt_auto_decline -> PASS
- 真实 challenge 帧 run_184805_f249: scene=challenge_prompt P 选择=接受加牌 reason=challenge_prompt_auto_decline -> PASS
- 真实 challenge 帧 cap_000244_f00: scene=challenge_prompt P 选择=接受加牌 reason=challenge_prompt_auto_decline -> PASS
- 真实 challenge 帧 cap_000245_f01: scene=challenge_prompt P 选择=接受加牌 reason=challenge_prompt_auto_decline -> PASS
- 真实 challenge 帧 cap_000246_f02: scene=challenge_prompt P 选择=接受加牌 reason=challenge_prompt_auto_decline -> PASS
- 真实 challenge 帧 cap_000365_f01: scene=challenge_prompt P 选择=接受加牌 reason=challenge_prompt_auto_decline -> PASS
- 真实 challenge 帧 cap_000366_f02: scene=challenge_prompt P 选择=接受加牌 reason=challenge_prompt_auto_decline -> PASS
- 真实 challenge 帧 cap_000367_f03: scene=challenge_prompt P 选择=接受加牌 reason=challenge_prompt_auto_decline -> PASS
- 回放 182914: 进入 f21 (2026-12-19T18:29:21) 首个动作 f24 P；自动退出 f245 (2026-12-19T18:30:30)，距首个 round_end 2.0s，结束帧阈值 10，退出前 lobby=False，退出后历史剩余行=1223；状态=MATCH_ENDED
- 回放 183730: 进入 f26 (2026-12-19T18:37:38) 首个动作 f26 D；自动退出 f385 (2026-12-19T18:39:19)，距首个 round_end 2.0s，结束帧阈值 11，退出前 lobby=False，退出后历史剩余行=496；状态=MATCH_ENDED
- 回放 184158: 进入 f31 (2026-12-19T18:42:08) 首个动作 f37 P；自动退出 f274 (2026-12-19T18:43:16)，距首个 round_end 2.0s，结束帧阈值 10，退出前 lobby=False，退出后历史剩余行=182；状态=MATCH_ENDED
- 回放 184805: 进入 f20 (2026-12-19T18:48:12) 首个动作 f40 P；自动退出 f652 (2026-12-19T18:51:15)，距首个 round_end 3.0s，结束帧阈值 10，退出前 lobby=False，退出后历史剩余行=10；状态=MATCH_ENDED
- continuous 重置回 WAITING: [{'frame': 12, 'state': 'WAITING_FOR_MATCH'}]
- Task 3 结论: PASS

## Task 4 — 100-run warm benchmark

- compute_total: {'p50_ms': 80.19, 'p95_ms': 88.14, 'max_ms': 101.22, 'mean_ms': 77.21}
- table_context: {'p50_ms': 17.72, 'p95_ms': 21.12, 'max_ms': 23.05, 'mean_ms': 12.42}
- VRAM: {'device': 'NVIDIA GeForce RTX 5060 Laptop GPU', 'allocated_mb': 48.86, 'max_allocated_mb': 63.57, 'reserved_mb': 78.0, 'max_reserved_mb': 78.0}
- compute P95 < 100ms: PASS；VRAM < 200MB: PASS；context P50 < 20ms: PASS

- 总体: PASS
