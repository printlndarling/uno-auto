# Phase 4 二次收口报告 — 200804 D 抽牌防卡死 + popup_timeout 抓图

## 1) f366–387 / f429–451 D 抽牌根因与修复

- 历史 audit 字段: action_kind, action_line, frame_idx, gate_operable, hand_count, lifecycle_state, locked_turn, reason, recommend, scene, stable, timings_ms, top_card_label, ts
- 历史 audit 是否包含 effective_color: False
- 审计说明: Historical agent_audit.jsonl does not log effective_color (fields: action_kind, action_line, frame_idx, gate_operable, hand_count, lifecycle_state, locked_turn, reason, recommend, scene, stable, timings_ms, top_card_label, ts); it only logs stable/recommend, so the exact historical colour trajectory cannot be recovered from the frozen log. All other StabilityDebouncer.stability_key components (gate_operable=True, scene=normal, hand_count=1) were constant while stable stayed False for 22/23 frames. Moreover engine reason no_legal_floated_draw (not no_legal_play_draw) shows hand labels were unparsed/unknown, which triggered the all_unknown ghost early-return before the streak could ever advance. Note runtime ColorHysteresis (switch_streak=2) absorbs 1-frame raw flips, so sustained effective_color jitter as the sole blocker is also inconsistent with needed=2. The patch therefore decouples eligible zero-floated D from effective_color AND lets it update stability despite unknown hand labels. effective_color/raw/color_jitter_blocked/floated_count/plus2_stack_active are now logged on every audit row for future runs.
- f366-f387: invariants={'all_kind_D': True, 'all_scene_normal': True, 'all_operable_true': True, 'all_hand_count_1': True, 'top_labels': ['红2'], 'all_reason_no_legal_floated_draw': True, 'all_stable_false': True, 'all_recommend_false': True, 'all_gate_ms': [33.72]}
  - replay_known_hand: first D f3 stable=False recommend=False; exec f4 taps=[{'x': 401, 'y': 220, 't': 1.84}] elapsed=0.46s timeouts=0 -> PASS
  - replay_unknown_hand: first D f3 stable=False recommend=False; exec f4 taps=[{'x': 401, 'y': 220, 't': 1.84}] elapsed=0.46s timeouts=0 -> PASS
- f429-f451: invariants={'all_kind_D': True, 'all_scene_normal': True, 'all_operable_true': True, 'all_hand_count_1': True, 'top_labels': ['红+2'], 'all_reason_no_legal_floated_draw': True, 'all_stable_false': True, 'all_recommend_false': True, 'all_gate_ms': [33.77]}
  - replay_known_hand: first D f3 stable=False recommend=False; exec f4 taps=[{'x': 401, 'y': 220, 't': 1.84}] elapsed=0.46s timeouts=0 -> PASS
  - replay_unknown_hand: first D f3 stable=False recommend=False; exec f4 taps=[{'x': 401, 'y': 220, 't': 1.84}] elapsed=0.46s timeouts=0 -> PASS
- Debouncer f366–387 轨迹: f366 eff=R/raw=Y stable=False rec=False, f367 eff=Y/raw=R stable=True rec=True, f368 eff=R/raw=Y stable=True rec=False, f369 eff=Y/raw=R stable=True rec=False, f370 eff=R/raw=Y stable=True rec=False ... 共 22 帧; ok=True
- 修复: StabilityDebouncer 对“己方 normal + operable + 非 +2/+4 罚牌期 + 官方 UI 0 张牌上浮 + 推荐 D”使用剔除 effective_color（及抖动牌名）的稳定键与回合键；连续 2 帧即 stable/recommend 并执行 D，同回合不重复触发；all_unknown 幽灵帧早退对合格 D 不再生效；+2/+4 罚牌、上浮牌、ghost 帧仍被排除。
- 本节结论: PASS

## 2) popup_timeout 现场抓图

- 合成触发 popup_timeout:color_select -> 保存 frame_000004_timeout.png shape=[960, 1706, 3]，hand taps=2，timeout=1 -> PASS
- 实现: WaydroidExecutor._poll_for_popup 保留轮询末帧，超时时 run_agent 将原始 RGB 保存为 run 目录 frame_XXXXXX_timeout.png，并把路径写入 audit_row.timeout_frame。

## 3) 全链路与回归

- 200804 已保存 11 张触发帧全链路回放: same_kind=11/11，零 challenge 误触=True，D 仅零上浮 normal=True -> PASS
  - f65: color_select C C G drawn=None audit_kind=C
  - f66: color_select C C G drawn=None audit_kind=C
  - f91: normal P P 407 818 drawn=None audit_kind=P
  - f92: normal P P 503 835 drawn=None audit_kind=P
  - f116: normal P P 431 818 drawn=None audit_kind=P
  - f137: normal P P 551 820 drawn=None audit_kind=P
  - f182: normal P P 615 818 drawn=None audit_kind=P
  - f206: normal PC PC 455 819 G drawn=None audit_kind=PC
  - f280: normal UP UP 567 812 drawn=None audit_kind=UP
  - f391: draw_result DRAW_PLAY DRAW_PLAY drawn=红8 audit_kind=DRAW_PLAY
  - f454: draw_result DRAW_PLAY DRAW_PLAY drawn=红9 audit_kind=DRAW_PLAY
- 100-run warm benchmark: compute={'p50_ms': 78.76, 'p95_ms': 91.37, 'max_ms': 112.18, 'mean_ms': 76.05} VRAM={'device': 'NVIDIA GeForce RTX 5060 Laptop GPU', 'allocated_mb': 48.86, 'max_allocated_mb': 63.57, 'reserved_mb': 78.0, 'max_reserved_mb': 78.0} -> P95<100=PASS VRAM<200=PASS
- 官方 Gold-43/r02: diffs=[] zero_regression=True gold_sha=90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3 -> PASS

- 总体: PASS
