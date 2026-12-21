# Track A v3 评测报告（离线零泄漏，Gold-43 + r02）

- 生成时间：2026-12-19 13:52:57
- 顶牌裁剪方案：r03 验证选定 `yolo`（方案1=YOLO 2类顶牌框裁剪; 方案2=颜色/白底紧凑分割裁剪）
- Gold SHA256 前后一致：`True` (`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`)
- 训练/验证边界：r01/r04/r05 train，r03 val，仅评估 r02 + Gold-43；r02/Gold-43 未进入训练/模板/阈值调优。

## 1. Gold-43 同口径对比（v2 Route B vs v3 Route B）

| 指标 | v2 Route B | v3 Route B |
|---|---:|---:|
| Top card strict (all 36) | 61.1% | 69.4% |
| Top card excl typo g07/g09 | 64.7% | 67.7% |
| Action type | 100.0% | 97.2% |
| Coord hit | 100.0% | 100.0% |
| Key hand cards exact | 77.5% | 77.5% |
| Hand count | 97.6% | 97.6% |
| Effective color | 100.0% | 100.0% |
| UI state | 79.1% | 79.1% |
| Fence compliance | 100.0% | 100.0% |
| Protocol compliance | 100.0% | 100.0% |

- Gold top strict 正确数: v2 22/36 -> v3 25/36；excl g07/g09: v2 22/34 -> v3 23/34。
- Gold key hand: v2 31/40 -> v3 31/40。
- Gold action: v2 36/36 -> v3 35/36；coord hit 6/6。

## 2. r02 107 帧同口径对比（vs fused/DS silver）

| 指标 | v2 Route B | v3 Route B |
|---|---:|---:|
| Hand count all | 99.1% (106/107) | 97.2% (104/107) |
| Hand count DS>=7 wide | 97.6% (40/41) | 95.1% (39/41) |
| Aligned key hand | 92.0% (69/75) | 84.0% (63/75) |
| Aligned key DS>=7 | 90.0% (18/20) | 70.0% (14/20) |
| Top card vs fused silver | 55.4% (46/83) | 71.1% (59/83) |
| Top card vs DS raw silver | 55.7% (39/70) | 74.3% (52/70) |
| Positionwise color | - | - |
| Positionwise symbol | - | - |
| Positionwise joint | - | - |
| Fence compliance | n/a | n/a |
| Coord hit | n/a | n/a |
| r02 wall P50/P95 ms | 83.9/89.3 | 85.2/92.6 |

## 3. r03 验证集裁剪方案选择（仅 r03 real val，83 行）

| 方案 | Top joint | Symbol | Color | Unknown recall | det found | wall P50/P95 ms |
|---|---:|---:|---:|---:|---:|---:|
| yolo | 73.1% (49/67) | 73.1% | 92.5% | 100.0% (16) | 74.7% | 85.6/117.3 |
| seg | 56.7% (38/67) | 56.7% | 80.6% | 93.8% (16) | 62.6% | 87.7/91.2 |
| fixed | 70.2% (47/67) | 70.2% | 92.5% | 100.0% (16) | 0.0% | 85.0/90.8 |

选定方案：`yolo`（选择键：max (top_joint_accuracy, top_symbol_accuracy, unknown_recall, -wall_p95) on r03 real val; scores yolo=(0.7313, 0.7313, 1.0, -117.26) seg=(0.5672, 0.5672, 0.9375, -91.2)）。

## 4. top_card_v3 改进与训练摘要

- 模板策略：真实全露角模板 223 张（符号 1, 3, 4, 5, 7, 8, draw2, reverse, skip）；缺失模板符号 `0, 2, 6, 9, wild, wild4` 全部用程序化标准牌面补齐（真实角标字形来源于 r01/r04/r05 手牌露出条，6/9 带防混淆下划线；万能/万能+4 用四色轮盘与四小牌+4 图案）。
- 16 类符号 train 覆盖：{'0': 202, '1': 153, '2': 184, '3': 156, '4': 165, '5': 149, '6': 190, '7': 158, '8': 162, '9': 201, 'UNKNOWN': 360, 'draw2': 162, 'reverse': 175, 'skip': 172, 'wild': 190, 'wild4': 192}；空类：[]。
- 训练素材：real 274 + synth 2697；val real 83 + synth 660。
- wild/wild4 训练集老师标签噪声审计：剔除 8 行（仅 train），r03 val 保持原样；记录于 dataset_summary.json。
- top color head best ep9 pos_acc=0.9955；symbol head best ep15 pos_acc=0.9685 macro=0.973 unknown=0.9737。
- r03 joint real (fixed crop for checkpoint eval): joint=0.7015 symbol=0.7015 color=0.9254 unknown=1.0。
- YOLO11n 2 类（card_strip + top_card）：real train imgs=223 top boxes=159 hard=15 synth=835；r03 val mAP50=0.935 mAP50-95=0.845；ONNX 10.874 MB；train 273.6s。

## 5. 100 次预热压测（r02 真实帧；compute P95<100ms，VRAM<200MB）

| 项 | v2 Route B | v3 Route B |
|---|---:|---:|
| compute P50/P95/P99 ms | 49.4/53.4/55.6 | 50.6/53.6/54.0 |
| with decode P50/P95/P99 ms | 84.4/90.6/94.7 | 84.9/89.4/91.1 |
| hand_strip_yolo P50/P95 ms | 7.9/11.0/12.2 | 9.3/12.3/13.1 |
| top_card_cls P50/P95 ms | 7.1/8.3/10.8 | 7.2/8.0/8.7 |
| pure ONNX inference P50/P95/P99 ms | 5.7/6.4/8.8 | 5.6/5.8/6.1 |
| VRAM alloc/max/alloc/reserved MB | 48.86 / 63.57 / 98.0 | 48.86 / 63.57 / 98.0 |
| budget pass (compute<100ms, vram<200MB) | True | True / True |

## 6. 顶牌错误图集与新输出

- `runs/track_a_v3_eval_20261218/error_sheets/v3_gold_top_errors.png` (11 cards)
- `runs/track_a_v3_eval_20261218/error_sheets/v3_gold_hand_errors.png` (9 cards)
- `runs/track_a_v3_eval_20261218/error_sheets/v3_gold_action_errors.png` (1 cards)
- `runs/track_a_v3_eval_20261218/error_sheets/v3_r02_top_errors.png` (48 cards)
- `runs/track_a_v3_eval_20261218/error_sheets/v3_r03_val_top_errors.png` (18 cards)

- r02 top vs fused silver 相对 v2：修复 13 / 回退 0 / 仍错 48。
