# Phase 3 real-run audit (read-only)

## Scene / event index of the 4 runs
### 165642 — agent_supervised_20261219_165642
- audit frames=453 scenes={'challenge_prompt': 1, 'animation': 83, 'normal': 365, 'draw_result': 4}
  - f51 scene=normal top=绿4 hand=7 action=P 505 815 reason=default_preference exec=ok
  - f70 scene=normal top=绿8 hand=6 action=P 385 820 reason=default_preference exec=ok
  - f105 scene=normal top=蓝禁止 hand=5 action=P 504 820 reason=default_preference exec=ok
  - f121 scene=normal top=蓝Reverse hand=4 action=P 528 819 reason=default_preference exec=ok
  - f181 scene=normal top=红2 hand=3 action=D reason=no_legal_play_draw exec=ok
  - f201 scene=normal top=红Reverse hand=4 action=D reason=no_legal_play_draw exec=ok
  - f206 scene=draw_result top=红1 hand=4 action=DRAW_KEEP reason=draw_result_drawn_card_unknown_safe_keep exec=ok
  - f224 scene=normal top=绿Reverse hand=5 action=P 553 821 reason=default_preference exec=ok
  - f256 scene=normal top=黄3 hand=4 action=P 480 822 reason=default_preference exec=declined
  - f277 scene=normal top=黄2 hand=3 action=P 505 824 reason=default_preference exec=ok
  - f306 scene=normal top=黄4 hand=2 action=D reason=no_legal_play_draw exec=ok
  - f344 scene=normal top=蓝5 hand=3 action=P 504 821 reason=default_preference exec=ok
  - f367 scene=normal top=绿7 hand=2 action=UP 480 816 reason=default_preference exec=ok
  - f395 scene=normal top=红禁止 hand=1 action=D reason=no_legal_play_draw exec=ok
  - f399 scene=draw_result top=红8 hand=1 action=DRAW_KEEP reason=draw_result_drawn_card_unknown_safe_keep exec=ok
  - f427 scene=normal top=红禁止 hand=2 action=UP 481 818 reason=default_preference exec=declined
  - f431 scene=normal top=红Reverse hand=1 action=D reason=no_legal_play_draw exec=ok

### 170642 — agent_auto_20261219_170642
- audit frames=356 scenes={'animation': 94, 'normal': 246, 'draw_result': 2, 'challenge_prompt': 3, 'color_select': 2, 'round_end': 9}
  - f30 scene=normal top=红7 hand=7 action=D reason=no_legal_play_draw exec=ok
  - f54 scene=normal top=红4 hand=8 action=D reason=no_legal_play_draw exec=ok
  - f58 scene=draw_result top=红1 hand=8 action=DRAW_KEEP reason=draw_result_drawn_card_unknown_safe_keep exec=ok
  - f101 scene=normal top=蓝3 hand=9 action=P 648 818 reason=default_preference exec=ok
  - f119 scene=normal top=蓝禁止 hand=8 action=P 709 820 reason=default_preference exec=ok
  - f126 scene=normal top=蓝禁止 hand=7 action=D reason=no_legal_play_draw exec=ok
  - f175 scene=challenge_prompt top=黄Reverse hand=7 action=P 374 719 reason=challenge_prompt_auto_decline exec=ok
  - f266 scene=normal top=黄5 hand=11 action=P 382 825 reason=default_preference exec=ok

### 170848 — agent_auto_20261219_170848
- audit frames=609 scenes={'animation': 107, 'normal': 491, 'color_select': 2, 'draw_result': 2, 'other': 2, 'round_end': 5}
  - f19 scene=normal top=黄3 hand=7 action=P 551 819 reason=default_preference exec=ok
  - f41 scene=normal top=黄2 hand=6 action=P 577 827 reason=default_preference exec=ok
  - f89 scene=normal top=万能 hand=5 action=P 409 821 reason=default_preference exec=ok
  - f141 scene=normal top=红3 hand=4 action=P 433 820 reason=default_preference exec=ok
  - f183 scene=normal top=蓝+2 hand=3 action=P 504 816 reason=default_preference exec=ok
  - f256 scene=normal top=万能+4 hand=2 action=D reason=no_legal_play_draw exec=ok
  - f283 scene=normal top=绿7 hand=3 action=D reason=no_legal_play_draw exec=ok
  - f314 scene=normal top=黄8 hand=4 action=P 481 816 reason=default_preference exec=ok
  - f363 scene=normal top=蓝2 hand=3 action=P 504 818 reason=default_preference exec=ok
  - f406 scene=normal top=红4 hand=2 action=UP 481 812 reason=default_preference exec=ok
  - f431 scene=normal top=黄5 hand=1 action=D reason=no_legal_play_draw exec=ok
  - f436 scene=draw_result top=黄8 hand=1 action=DRAW_KEEP reason=draw_result_drawn_card_unknown_safe_keep exec=ok
  - f467 scene=normal top=蓝7 hand=2 action=UP 565 817 reason=default_preference exec=ok
  - f470 scene=normal top=蓝7 hand=2 action=UP 565 817 reason=default_preference exec=blocked

### 171147 — agent_auto_20261219_171147
- audit frames=290 scenes={'animation': 117, 'normal': 169, 'color_select': 1, 'round_end': 3}
  - f22 scene=normal top=黄1 hand=7 action=P 552 819 reason=default_preference exec=ok
  - f74 scene=normal top=蓝1 hand=6 action=PC 385 818 R reason=default_preference exec=timeout
  - f166 scene=normal top=绿7 hand=7 action=P 554 812 reason=default_preference exec=ok
  - f205 scene=normal top=万能 hand=6 action=D reason=no_legal_play_draw exec=ok
  - f252 scene=normal top=万能 hand=7 action=D reason=no_legal_play_draw exec=ok

## Bug A — 170848 self-turn no playable card, never tapped D

- f470: scene=animation operable=False hand=1 top=unknown action=N reason=not_self_turn:unknown exec={'status': 'blocked', 'blocked_reason': 'silent_scene:animation', 'taps': 0, 'retry': False}
- f471: scene=animation operable=False hand=1 top=unknown action=N reason=not_self_turn:unknown exec=None
- f472: scene=animation operable=False hand=1 top=unknown action=N reason=not_self_turn:unknown exec=None
- f473: scene=animation operable=False hand=1 top=unknown action=N reason=not_self_turn:unknown exec=None
- f474: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f475: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f476: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f477: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f478: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f479: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f480: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f481: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f482: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f483: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f484: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f485: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f486: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f487: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f488: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f489: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f490: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f491: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f492: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f493: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f494: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f495: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f496: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f497: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f498: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f499: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f500: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f501: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f502: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f503: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f504: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f505: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f506: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f507: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f508: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f509: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f510: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f511: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f512: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f513: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f514: scene=normal operable=False hand=1 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f515: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f516: scene=normal operable=True hand=1 top=蓝+2 action=N reason=hand_card_unparsed:unknown exec=None
- f517: scene=other operable=False hand=0 top=蓝9 action=N reason=not_self_turn:unknown exec=None
- f518: scene=other operable=False hand=1 top=蓝8 action=N reason=not_self_turn:unknown exec=None
- f519: scene=normal operable=False hand=2 top=蓝+2 action=N reason=not_self_turn:unknown exec=None
- f520: scene=normal operable=False hand=2 top=蓝+2 action=N reason=not_self_turn:unknown exec=None

- Count of normal N frames in f470..f520: 45. No frame reports `float_gate_blocked`; the engine returns early on `hand_card_unparsed:unknown` before the float-truth check. Fix principle: confirmed self normal turn + zero floated cards => immediately emit `D` (except active +2 auto-penalty wait).

## Bug B — 171147 f74 wild -> color_select fallback

- f73: scene=normal operable=True action=PC PC 387 825 R reason=default_preference stable=False rec=False exec=None
- f74: scene=normal operable=True action=PC PC 385 818 R reason=default_preference stable=True rec=True exec={'status': 'timeout', 'blocked_reason': 'popup_timeout:color_select', 'taps': 2, 'retry': False}
- f106: scene=color_select operable=True action=C C R reason=color_select_dialog stable=False rec=False exec=None
- taps f74..f110: [{'actual': True, 'action_kind': 'PC', 'line': 'PC 385 818 R', 'role': 'hand_card', 'x_norm': 385, 'y_norm': 818, 'x_px': 656, 'y_px': 784, 'frame_idx': 74, 'ts': '2026-12-19T17:12:08', 'mono': 531839.8658}, {'actual': True, 'action_kind': 'PC', 'line': 'PC 385 818 R', 'role': 'hand_card', 'x_norm': 385, 'y_norm': 818, 'x_px': 656, 'y_px': 784, 'frame_idx': 74, 'ts': '2026-12-19T17:12:08', 'mono': 531840.063}]
- guard popup events: [{'event': 'popup_timeout', 'action_kind': 'PC', 'popup': 'color_select', 'timeout_ms': 1200.0, 'ts': '2026-12-19T17:12:10', 'mono': 531841.431953334}]

Root cause: (1) 1200ms popup poll is shorter than the wild fly-in animation (popup appears ~32 frames later, f106); (2) debouncer requires 2 stable frames, so single color_select frame f106 was never recommended; (3) no independent main-loop C takeover when inline PC poll timed out. Real positive wheel `data/captures_track_a_v1/frames/r20261218_04/cap_000312_f00.png`; negatives cap137/cap505/g14. Fix: gate guards + 2400ms/40ms poll + immediate standalone `C <best_color>` takeover bypassing debounce/turn-lock/cooldown.

## Bug C — draw_result drawn-card crop diagnostics

- `165642` f206 truth=红7: saved `diag/165642_206_cur.png` (old crop x=945,y=540,s=440), `_clean.png`, `_tight.png` (face box x=825..1065,y=385..562). Old crop includes popup panel/overlay and puts the card small off-centre -> classifier `unknown`.
- `165642` f399 truth=红8: saved `diag/165642_399_cur.png` (old crop x=945,y=540,s=440), `_clean.png`, `_tight.png` (face box x=825..1065,y=385..562). Old crop includes popup panel/overlay and puts the card small off-centre -> classifier `unknown`.
- `170642` f58 truth=红7: saved `diag/170642_58_cur.png` (old crop x=945,y=540,s=440), `_clean.png`, `_tight.png` (face box x=825..1065,y=385..562). Old crop includes popup panel/overlay and puts the card small off-centre -> classifier `unknown`.
- `170848` f436 truth=黄8: saved `diag/170848_436_cur.png` (old crop x=945,y=540,s=440), `_clean.png`, `_tight.png` (face box x=825..1065,y=385..562). Old crop includes popup panel/overlay and puts the card small off-centre -> classifier `unknown`.

Root cause: `_recognize_drawn_card` used the wide 440px crop below/around the popup; the actual drawn face is ~235x177px at x=825..1065,y=385..562. Fix: tight face crop + top-left corner-glyph synthetic card reconstruction using existing `top_color`/`top_symbol` heads.

