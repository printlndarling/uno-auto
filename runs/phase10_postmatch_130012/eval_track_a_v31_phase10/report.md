# Track A v3.1 Hybrid 评测报告（离线零泄漏，Gold-43 + r02）

- 生成时间：2026-12-20 13:42:36
- 结构：v2 专用 hand_strip_yolo（宽手牌框）+ v3 top_card_yolo 定位 + v3 顶牌 heads + v2 手牌 heads
- Gold SHA256 前后一致：`True` (`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`)
- r02/Gold-43 仅评估，不进入训练/模板/阈值调优。

## 1. Gold-43 对比

| 指标 | v2 Route B | v3 Route B | v3.1 Hybrid |
|---|---:|---:|---:|
| Top card strict (all 36) | 61.1% | 69.4% | 69.4% |
| Top card excl typo g07/g09 | 64.7% | 67.7% | 67.7% |
| Action type | 100.0% | 97.2% | 97.2% |
| Coord hit | 100.0% | 100.0% | 100.0% |
| Key hand cards exact | 77.5% | 77.5% | 77.5% |
| Hand count | 97.6% | 97.6% | 97.6% |
| Effective color | 100.0% | 100.0% | 100.0% |
| UI state | 79.1% | 79.1% | 79.1% |
| Fence compliance | 100.0% | 100.0% | 100.0% |
| Protocol compliance | 100.0% | 100.0% | 100.0% |

- Gold top strict: v2 22/36 -> v3 25/36 -> v3.1 25/36
- Gold key hand: v2 31/40 -> v3 31/40 -> v3.1 31/40
- Gold effective color: v2 41/41 -> v3 41/41 -> v3.1 41/41

## 2. r02 107 帧对比（vs DS/fused silver）

| 指标 | v2 Route B | v3 Route B | v3.1 Hybrid |
|---|---:|---:|---:|
| Hand count all | 99.1% (106/107) | 97.2% (104/107) | 99.1% (106/107) |
| Hand count DS>=7 wide | 97.6% (40/41) | 95.1% (39/41) | 97.6% (40/41) |
| Aligned key hand | 92.0% (69/75) | 84.0% (63/75) | 92.0% (69/75) |
| Aligned key DS>=7 | 90.0% (18/20) | 70.0% (14/20) | 90.0% (18/20) |
| Top card vs fused silver | 55.4% (46/83) | 71.1% (59/83) | 74.7% (62/83) |
| Top card vs DS raw silver | 55.7% (39/70) | 74.3% (52/70) | 78.6% (55/70) |
| Positionwise color | - | - | - |
| Positionwise symbol | - | - | - |
| Positionwise joint | - | - | - |
| Fence compliance | n/a | n/a | n/a |
| Coord hit | n/a | n/a | n/a |

## 3. 100 次预热压测（r02 真实帧；compute P95<100ms，VRAM<200MB）

| 项 | v2 Route B | v3 Route B | v3.1 Hybrid |
|---|---:|---:|---:|
| compute P50/P95/P99 ms | 49.4/53.4/55.6 | 50.6/53.6/54.0 | 66.2/85.6/106.4 |
| with decode P50/P95/P99 ms | 84.4/90.6/94.7 | 84.9/89.4/91.1 | 101.8/135.0/152.8 |
| hand_strip_yolo P50/P95 ms | 7.9/11.0/12.2 | 9.3/12.3/13.1 | 8.8/12.1/14.6 |
| top_card_yolo P50/P95 ms | - | - | 10.1/12.6/15.7 |
| top_card_cls P50/P95 ms | 7.1/8.3/10.8 | 7.2/8.0/8.7 | 7.5/11.1/16.4 |
| VRAM alloc/max/alloc/reserved MB | 48.86 / 63.57 / 98.0 | 48.86 / 63.57 / 98.0 | 48.86 / 63.57 / 98.0 |
| budget pass compute<100ms / VRAM<200MB | True / None | True / True | True / True |

## 4. 目标校验

- r02 wide-hand DS>=7 accuracy: v2 97.6% ; v3 95.1% ; v3.1 97.6% (target >=90%) => True
- v3 top gain retained on r02: v2 55.4% ; v3 71.1% ; v3.1 74.7%
- compute P95 <100ms: True (66.2/85.6/106.4)
- VRAM <200MB: True (reserved 98.0 MB)
