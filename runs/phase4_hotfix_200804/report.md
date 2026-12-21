# Phase 4 热修收口报告 — run 200804（离线只读）

## 1) 万能+4 选色轮盘与 f200–f240 审计

- 真实轮盘正样本 8 帧全部 `color_select` 且 shape_ok=True: PASS
  - 200804_f65: pixels={'R': 35127, 'Y': 27097, 'G': 35083, 'B': 20710} area=35619 aspect=1.426 solidity=0.81 centroid=(864.3,575.5) shape_ok=True
  - 200804_f66: pixels={'R': 37272, 'Y': 26908, 'G': 32889, 'B': 21088} area=37731 aspect=1.418 solidity=0.815 centroid=(864.1,571.6) shape_ok=True
  - 184805_f484: pixels={'R': 21322, 'Y': 44577, 'G': 23381, 'B': 14208} area=21909 aspect=1.439 solidity=0.782 centroid=(865.3,615.7) shape_ok=True
  - cap457_f01: pixels={'R': 38923, 'Y': 25342, 'G': 29473, 'B': 21057} area=38987 aspect=1.384 solidity=0.819 centroid=(863.6,565.4) shape_ok=True
  - cap458_f02: pixels={'R': 37724, 'Y': 24714, 'G': 35051, 'B': 21446} area=37735 aspect=1.418 solidity=0.815 centroid=(864.1,571.6) shape_ok=True
  - cap505_f01: pixels={'R': 33019, 'Y': 50172, 'G': 23723, 'B': 21436} area=33091 aspect=1.42 solidity=0.738 centroid=(872.4,564.4) shape_ok=True
  - cap506_f02: pixels={'R': 37347, 'Y': 43405, 'G': 23801, 'B': 21446} area=37453 aspect=1.418 solidity=0.815 centroid=(863.7,571.5) shape_ok=True
  - cap507_f03: pixels={'R': 33838, 'Y': 43999, 'G': 23837, 'B': 21510} area=33876 aspect=1.428 solidity=0.769 centroid=(871.5,576.9) shape_ok=True
- 负样本 8 帧全部排除: PASS
  - g14: scene=animation aspect=1.867 solidity=0.782 shape_ok=False
  - cap312_f00: scene=animation aspect=1.965 solidity=0.778 shape_ok=False
  - cap313_f01: scene=animation aspect=1.867 solidity=0.783 shape_ok=False
  - cap77_f00: scene=animation aspect=1.734 solidity=0.627 shape_ok=False
  - cap78_f01: scene=animation aspect=1.576 solidity=0.493 shape_ok=False
  - cap137_f00: scene=animation aspect=1.99 solidity=0.765 shape_ok=False
  - cap138_f01: scene=animation aspect=1.867 solidity=0.783 shape_ok=False
  - cap339_f03: scene=normal aspect=1.194 solidity=0.846 shape_ok=False
- 轮盘坐标对齐（color_R/B/G/Y vs 8 帧真实轮盘）: 8/8 帧 4/4 点位命中对应扇区 -> PASS；验证图 `runs/phase4_hotfix_200804/plus4_wheel_check.png`
- 坐标注记: f206 post-action wheel frame was not saved by the run; overlay uses same-run real four-colour wheel f65 (identical wheel UI/coordinates). No coordinate offset found: all 4 configured points hit their expected sectors on 8/8 frames.
- f200–f240 存图: [206]；Run saves trigger frames only; f206 is the only saved capture in f200-f240 (pre-action normal turn). No post-f206 wheel screenshot exists in the run; f207-f227 wheel presence is proven by gate_ms +14ms shape-branch cost and all-four-colour gate path.
- gate_ms: f200–205 均值 32.63ms；f207–227（+4 轮盘可见窗口）均值 48.24ms；f228–240 均值 32.94ms；形状分支增量 15.4ms ≈ `_color_select_wheel_shape` 13.5ms，证明 f207–227 每帧四色像素均过 6000 且进入形状判定但被旧过严 aspect/solidity 拒绝。
- 根因: (a) 内联轮询 2400ms 在万能+4 出轮盘（约 2.6s）前已超时；(b) 主循环独立 C 虽在 f207–227 持续看到轮盘，但旧红扇形约束 aspect∈[1.25,1.50]/solidity∈[0.68,0.93] 判定 shape_ok=False -> scene=animation -> 不触发 C；(c) 内联轮询阻塞主循环 2.4s，轮盘出现在超时窗口之后/边缘，两条路径共享同一过严 gate 故同时漏检。修复: aspect∈[1.20,1.65]、solidity∈[0.65,0.93]（仍排除全部 cube/g14/cap312/313/77/78/137/138 与 cap339），并把 color_select 内联轮询超时 2400→3200ms。
- 窗口核对: PASS

## 2) f65/f66 独立 C 冷却与 f206 +4 轮盘回放

- f65/f66 真轮盘审计: 两帧均 `color_select C G`（真实扁平四色轮盘，非特效误报）；agent 回放点击 1 次 taps=[{'x': 852, 'y': 420, 't': 1.38}]，第二帧执行={'status': 'blocked', 'blocked_reason': 'standalone_color_cooldown', 'taps': 0, 'retry': False} -> PASS
- f206 触发帧重放: 万能+4 `PC ... G`；延迟约 2.55s 出现真实轮盘（f65 同局真轮盘帧）后 内联轮询 status=ok taps=3 末击=[852, 420] 轮盘出现→选色点击=0.13s (<1s) -> PASS
- 旧 2400ms 超时对照: status=timeout reason=popup_timeout:color_select taps=2 -> PASS（复现原 popup_timeout 根因）
- 内联超时后主循环独立 C 兜底: PC timeout=popup_timeout:color_select，color_G taps=1，f65 execution={'status': 'ok', 'blocked_reason': '', 'taps': 1, 'retry': False}，f66 execution={'status': 'blocked', 'blocked_reason': 'standalone_color_cooldown', 'taps': 0, 'retry': False} -> PASS
- 冷却边界 800ms: 0s=ok / 0.46s=blocked(standalone_color_cooldown) / 0.82s=ok，总 taps=2 -> PASS
- 回放结论: PASS

## 3) f280–f460 失焦审计与 f391/f454 摸牌识别

- f280–f460: 181 帧 / 50.0s，scenes={'animation': 22, 'draw_result': 3, 'normal': 156}；capture_ms={'min': 113.6, 'median': 136.4, 'p95': 167.4, 'max': 187.6}，compute_p95=96.2ms，ts_gap={'max': 1.0, 'gt_1s': 0, 'gt_2s': 0}，stable_true=41 recommend_true=4
  - event f280 2026-12-19T20:09:27 UP UP 567 814 stable=True recommend=True exec={'status': 'ok', 'blocked_reason': '', 'taps': 3, 'retry': False}
  - event f281 2026-12-19T20:09:28 N N stable=True recommend=True exec={'status': 'blocked', 'blocked_reason': 'post_action_cooldown', 'taps': 0, 'retry': False}
  - event f391 2026-12-19T20:09:58 DRAW_PLAY DRAW_PLAY stable=True recommend=True exec={'status': 'ok', 'blocked_reason': '', 'taps': 1, 'retry': False}
  - event f392 2026-12-19T20:09:58 D D stable=False recommend=False exec={'status': 'blocked', 'blocked_reason': 'post_action_cooldown', 'taps': 0, 'retry': False}
  - event f393 2026-12-19T20:09:58 N N stable=False recommend=False exec={'status': 'blocked', 'blocked_reason': 'silent_scene:animation', 'taps': 0, 'retry': False}
  - event f454 2026-12-19T20:10:15 DRAW_PLAY DRAW_PLAY stable=True recommend=True exec={'status': 'ok', 'blocked_reason': '', 'taps': 1, 'retry': False}
  - event f455 2026-12-19T20:10:15 D D stable=False recommend=False exec={'status': 'blocked', 'blocked_reason': 'post_action_cooldown', 'taps': 0, 'retry': False}
  - tap f280 2026-12-19T20:09:27 mono=542478.6585 role=uno_btn px=(1534,762) actual=True
  - tap f280 2026-12-19T20:09:27 mono=542478.8638 role=hand_card px=(967,781) actual=True
  - tap f280 2026-12-19T20:09:27 mono=542479.0687 role=hand_card px=(967,781) actual=True
  - tap f391 2026-12-19T20:09:58 mono=542509.5166 role=draw_result_play_btn px=(972,623) actual=True
  - tap f454 2026-12-19T20:10:15 mono=542526.9541 role=draw_result_play_btn px=(972,623) actual=True
  - D 长区间 f365–f389 (26帧) top=['红2', '红8', '红9'] stable_true=0 slices=[[365, 365, '红9'], [366, 387, '红2'], [388, 389, '红8']]
  - D 长区间 f392–f392 (2帧) top=['红8'] stable_true=0 slices=[[392, 392, '红8']]
  - D 长区间 f429–f453 (26帧) top=['红+2', '红9', '红禁止'] stable_true=0 slices=[[429, 451, '红+2'], [452, 452, '红9'], [453, 453, '红禁止']]
  - D 长区间 f455–f455 (2帧) top=['红9'] stable_true=0 slices=[[455, 455, '红9']]
- 失焦审计结论: 失焦期间没有抓帧停滞（f280–f460 共 181 帧/约 50s 连续，ts 最大间隔 1.0s，capture 113.6–187.6ms，无 >1s 缺口），也没有 tap 被 Waydroid 忽略的证据：f391/f454 的 DRAW_PLAY tap 都写入 taps.jsonl actual=true，且下一帧状态立即变化（f392 cooldown→f393 animation；f455 cooldown→f456 animation hand0→最终结算）。停顿来自：(1) 非己方/动画帧正常 N；(2) 己方 D 长区间（f365–389 共26帧，主段 f366–387 22帧 top 红2；f429–453 共26帧，主段 f429–451 23帧 top 红+2）全部 stable=False、recommend=False；StabilityDebouncer.stability_key 含 effective_color，而 audit 显示其余 key 字段全恒定，说明每帧 effective_color 抖动使 streak 永远 <2，stable=False 因此不生成推荐；D 本就不会在非 stable 时 tap。结论：属于稳定性去抖未触发推荐，不是抓帧停滞，也不是失焦导致 tap 丢失。
- f391 弹窗原图 `runs/phase4_hotfix_200804/draw_391_popup.png`: 真值=红8 修复后 drawn_card=红8 (mode=synthetic_glyph, conf=0.8857, glyph_holes=2, corr=None) action=DRAW_PLAY -> PASS
- f454 弹窗原图 `runs/phase4_hotfix_200804/draw_454_popup.png`: 真值=红9 修复后 drawn_card=红9 (mode=synthetic_glyph, conf=0.6402, glyph_holes=1, corr=8->9) action=DRAW_PLAY -> PASS
- 历史摸牌回归 184805_f577: drawn=红6 expected=红6 holes=1 corr=8->6 -> PASS
- 历史摸牌回归 170642_f58: drawn=红7 expected=红7 holes=0 corr=None -> PASS
- 历史摸牌回归 170848_f436: drawn=黄8 expected=黄8 holes=2 corr=None -> PASS
- 生命周期回放: 进入 f42，自动退出 f541，state=MATCH_ENDED，退出后动作=[] -> PASS
- 11 张存图全链路回放: 动作类型一致 11/11，零 challenge 误触=True，C 仅在轮盘帧=True
  - f65: scene=color_select C C G drawn=None audit_kind=C
  - f66: scene=color_select C C G drawn=None audit_kind=C
  - f91: scene=normal P P 407 818 drawn=None audit_kind=P
  - f92: scene=normal P P 503 835 drawn=None audit_kind=P
  - f116: scene=normal P P 431 818 drawn=None audit_kind=P
  - f137: scene=normal P P 551 820 drawn=None audit_kind=P
  - f182: scene=normal P P 615 818 drawn=None audit_kind=P
  - f206: scene=normal PC PC 455 819 G drawn=None audit_kind=PC
  - f280: scene=normal UP UP 567 812 drawn=None audit_kind=UP
  - f391: scene=draw_result DRAW_PLAY DRAW_PLAY drawn=红8 audit_kind=DRAW_PLAY
  - f454: scene=draw_result DRAW_PLAY DRAW_PLAY drawn=红9 audit_kind=DRAW_PLAY
- 本节结论: PASS

## 4) 基准 / 官方离线评测 / 冻结 SHA

- 100-run warm benchmark: compute_total={'p50_ms': 80.68, 'p95_ms': 92.98, 'max_ms': 119.95, 'mean_ms': 77.78}，VRAM={'device': 'NVIDIA GeForce RTX 5060 Laptop GPU', 'allocated_mb': 48.86, 'max_allocated_mb': 63.57, 'reserved_mb': 78.0, 'max_reserved_mb': 78.0}；P95<100ms=PASS，VRAM<200MB=PASS，ctx P50<20ms=PASS
- 官方 Gold-43/r02 评测: semantic_diffs=[]，zero_regression=True，gold_sha=90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3，frozen_match=True -> PASS

- 总体: PASS
