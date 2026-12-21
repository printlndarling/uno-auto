# Phase 3 离线回放与性能验证报告

## Bug A — 170848 无牌可出稳定抽牌 D

- saved f431: scene=normal action=D reason=no_legal_play_draw operable=True float_gate_blocked=False | 官方手牌上浮判定: 0张可出牌, 立即抽牌D
- saved f434: scene=normal action=D reason=no_legal_play_draw operable=True float_gate_blocked=False | 官方手牌上浮判定: 0张可出牌, 立即抽牌D
- 日志 f474..516 正常己方回合 21 帧，重放稳定输出 D: 21/21 -> PASS

## Bug B — 171147 四色轮盘识别与独立 C 接管

- 真实轮盘帧 cap312 gate: {'scene': 'color_select', 'gate_operable': True}
- 默认轮询: timeout=2400.0ms poll=40.0ms
- 单帧 color_select -> C dry-run 接管: {'executed': True, 'events': 1, 'kinds': ['C'], 'taps': 0, 'color': 'Y', 'reason': 'color_select_dialog', 'strategy_reason': '综合手牌/队友颜色选黄'}
- 结果: PASS

## Task 4/5 — 战术评分与 draw_result

- 165642 f256: 右=1 左=1 队友=4['R', 'R', 'Y', 'Y'] 余=106s action=P 黄+2 reason=opponent_block | 紧急阻击下家(右仅剩1张)优先出+2
  - `[战场] 逆时针 | 下家(右):1张! | 队友:4张[红2,黄2] | 上家(左):1张 | 余:01:46`
- 165642 f344: 右=1 左=3 队友=2['R', 'R'] 余=72s action=P 绿5 reason=tactical_cross_color_block | 下家(右)仅剩1张, 无攻击/缺色牌, 出异色同数字绿5换色
  - `[战场] 逆时针 | 下家(右):1张! | 队友:2张[红2] | 上家(左):3张 | 余:01:12`
- 下家1张+2阻击检查: PASS
- 165642 f206 truth=红7 -> drawn=红7 (synthetic_glyph, conf=0.6126) action=DRAW_PLAY reason=draw_result_tactical_number_play | 抽到可出的数字牌红7, 打出推进
- 165642 f399 truth=红8 -> drawn=红8 (synthetic_glyph, conf=0.8868) action=DRAW_PLAY reason=draw_result_tactical_teammate_compatible | 队友仅剩2张, 打出红8保持队友可出颜色
- 170642 f58 truth=红7 -> drawn=红7 (synthetic_glyph, conf=0.6057) action=DRAW_PLAY reason=draw_result_tactical_number_play | 抽到可出的数字牌红7, 打出推进
- 170848 f436 truth=黄8 -> drawn=黄8 (synthetic_glyph, conf=0.8879) action=DRAW_PLAY reason=draw_result_tactical_number_play | 抽到可出的数字牌黄8, 打出推进
- 四个抽牌弹窗全部非 unknown 且给出合理 PLAY/KEEP: PASS

## 100-run warm benchmark（table_context 开启）

- compute_total: {'p50_ms': 78.6, 'p95_ms': 84.36, 'max_ms': 116.24, 'mean_ms': 75.47}
- table_context: {'p50_ms': 17.47, 'p95_ms': 20.19, 'max_ms': 24.61, 'mean_ms': 12.17}
- VRAM: {'device': 'NVIDIA GeForce RTX 5060 Laptop GPU', 'allocated_mb': 48.86, 'max_allocated_mb': 63.57, 'reserved_mb': 78.0, 'max_reserved_mb': 78.0}
- compute P95 < 100ms: PASS; VRAM < 200MB: PASS; context median < 20ms: PASS

- context visualization: `/home/darling/projects/uno-auto/runs/phase3_tactical_audit/context_vis.png`
