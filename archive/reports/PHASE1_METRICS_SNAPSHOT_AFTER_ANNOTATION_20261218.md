# Phase 1 Offline Validation Report

- Run ID: `game_duo_screening_20261217_v1`
- Generated: 2026-12-17T21:16:09+08:00
- Server: `http://127.0.0.1:8080`  |  model alias: `qwen3-vl-4b-instruct-q4_k_m`
- Dataset: 27 images (27 human-annotated)
- Annotation status now: 26 complete / 1 partial / 0 unannotated (total 27)
- Note: Real Waydroid Android app com.netease.yqyn (经典 双人 2v2), 27 in-match screenshots captured on 2026-12-17. Original run-time note recorded before annotations; accuracy below is recomputed live against current official annotations (screening-scale, NOT acceptance).

## Latency (warm server, wall time per HTTP request)

| Variant | N | P50 ms | P95 ms | P99 ms | Max ms | Mean ms | P95 budget |
|:--|--:|--:|--:|--:|--:|--:|:--|
| original_mt32 | 27 | 1708.9 | 1785.4 | 1804.6 | 1806.2 | 1713.8 | PASS |

| original_mt48 | 27 | 1726.7 | 1771.1 | 1828.1 | 1846.8 | 1732.6 | PASS |

| 1024_mt32 | 27 | 716.1 | 735.7 | 794.9 | 814.7 | 719.5 | PASS |

| 1024_mt48 | 27 | 715.6 | 722.9 | 783.8 | 805.0 | 719.1 | PASS |

| 960_mt32 | 27 | 683.1 | 690.6 | 751.6 | 772.8 | 679.1 | PASS |

| 960_mt48 | 27 | 682.8 | 696.1 | 753.9 | 773.0 | 680.0 | PASS |

Budget: P95 ≤ 2500.0 ms (PROJECT_SPEC.md §7.4).

### Latency-only repeats (excluded from recognition samples)

| Variant | N | P50 ms | P95 ms | P99 ms | Max ms | Mean ms |
|:--|--:|--:|--:|--:|--:|--:|
| original_mt32 | 81 | 1726.9 | 1744.2 | 1756.5 | 1758.0 | 1727.5 |
| original_mt48 | 81 | 1748.5 | 1773.5 | 1774.8 | 1776.0 | 1745.8 |
| 1024_mt32 | 81 | 778.3 | 783.0 | 794.2 | 804.1 | 778.5 |
| 1024_mt48 | 81 | 778.9 | 784.3 | 793.5 | 799.5 | 779.0 |
| 960_mt32 | 81 | 739.0 | 748.7 | 756.5 | 758.3 | 732.3 |
| 960_mt48 | 81 | 738.0 | 746.9 | 753.5 | 759.3 | 730.9 |

### Server-side timing split

| Variant | prompt tokens (mean) | prompt_ms P50/P95 | predicted_ms P50/P95 |
|:--|--:|--:|--:|
| original_mt32 | 2501.0 | 1374.9/1384.7 | 120.7/122.3 |
| original_mt48 | 2501.0 | 1389.4/1402.5 | 121.7/123.7 |
| 1024_mt32 | 1487.0 | 573.8/577.5 | 115.9/116.8 |
| 1024_mt48 | 1487.0 | 573.9/578.8 | 115.8/116.8 |
| 960_mt32 | 1421.0 | 543.6/548.8 | 115.0/116.0 |
| 960_mt48 | 1421.0 | 544.1/547.9 | 115.1/116.7 |

## Accuracy (against human annotations only; `(n)` = scored samples)

| Variant | Requests | Protocol compliance | Truncated | Annotated | Action type acc. (n) | Color acc. (n) | Coord hit rate (n) |
|:--|--:|--:|--:|--:|--:|--:|--:|
| original_mt32 | 27 | 100.0% | 0 | 27 | 15.4% (26) | n/a | 50.0% (4) |
| original_mt48 | 27 | 100.0% | 0 | 27 | 15.4% (26) | n/a | 50.0% (4) |
| 1024_mt32 | 27 | 100.0% | 0 | 27 | 15.4% (26) | n/a | 50.0% (4) |
| 1024_mt48 | 27 | 100.0% | 0 | 27 | 15.4% (26) | n/a | 50.0% (4) |
| 960_mt32 | 27 | 85.2% | 0 | 27 | 7.7% (26) | n/a | 25.0% (4) |
| 960_mt48 | 27 | 85.2% | 0 | 27 | 7.7% (26) | n/a | 25.0% (4) |

`n/a` = no human ground truth yet for that metric; a metric is scored only on records whose corresponding annotation field is filled and definite (`unknown` is not scored).

## Accuracy by hand-count bucket

| Variant | Bucket | Requests | Protocol compliance | Annotated | Action type acc. (n) | Color acc. (n) | Coord hit rate (n) |
|:--|:--|--:|--:|--:|--:|--:|--:|
| original_mt32 / 7-9 | 1 | 100.0% | 0 | 1 | 100.0% (1) | n/a | 0.0% (1) |
| original_mt32 / ≤6 | 26 | 100.0% | 0 | 26 | 12.0% (25) | n/a | 66.7% (3) |
| original_mt48 / 7-9 | 1 | 100.0% | 0 | 1 | 100.0% (1) | n/a | 0.0% (1) |
| original_mt48 / ≤6 | 26 | 100.0% | 0 | 26 | 12.0% (25) | n/a | 66.7% (3) |
| 1024_mt32 / 7-9 | 1 | 100.0% | 0 | 1 | 100.0% (1) | n/a | 0.0% (1) |
| 1024_mt32 / ≤6 | 26 | 100.0% | 0 | 26 | 12.0% (25) | n/a | 66.7% (3) |
| 1024_mt48 / 7-9 | 1 | 100.0% | 0 | 1 | 100.0% (1) | n/a | 0.0% (1) |
| 1024_mt48 / ≤6 | 26 | 100.0% | 0 | 26 | 12.0% (25) | n/a | 66.7% (3) |
| 960_mt32 / 7-9 | 1 | 100.0% | 0 | 1 | 100.0% (1) | n/a | 100.0% (1) |
| 960_mt32 / ≤6 | 26 | 84.6% | 0 | 26 | 4.0% (25) | n/a | 0.0% (3) |
| 960_mt48 / 7-9 | 1 | 100.0% | 0 | 1 | 100.0% (1) | n/a | 100.0% (1) |
| 960_mt48 / ≤6 | 26 | 84.6% | 0 | 26 | 4.0% (25) | n/a | 0.0% (3) |

## State probe / card decomposition (diagnostic prompt only; against human annotations)

| Variant | Parsed (rate) | Annotated | Top card (n) | Effective color (n) | Countdown (n) | UI state (n) | Hand count (n) | Key cards exact (n) | Key cards recall / precision |
|:--|--:|--:|--:|--:|--:|--:|--:|--:|:--|
| 1024_mt32 | 25/27 (92.6%) | 27 | 10.0% (20) | 52.0% (25) | 28.0% (25) | 36.0% (25) | 76.0% (25) | 0.0% (25) | 40.9% / 44.5% |
| 1024_mt48 | 25/27 (92.6%) | 27 | 10.0% (20) | 52.0% (25) | 28.0% (25) | 36.0% (25) | 76.0% (25) | 0.0% (25) | 40.9% / 44.5% |
| 960_mt32 | 24/27 (88.9%) | 27 | 10.5% (19) | 54.2% (24) | 33.3% (24) | 37.5% (24) | 62.5% (24) | 0.0% (24) | 38.8% / 42.8% |
| 960_mt48 | 24/27 (88.9%) | 27 | 10.5% (19) | 54.2% (24) | 33.3% (24) | 37.5% (24) | 62.5% (24) | 0.0% (24) | 38.8% / 42.8% |
| original_mt32 | 26/27 (96.3%) | 27 | 14.3% (21) | 53.8% (26) | 42.3% (26) | 38.5% (26) | 53.8% (26) | 0.0% (26) | 59.3% / 68.8% |
| original_mt48 | 26/27 (96.3%) | 27 | 14.3% (21) | 53.8% (26) | 42.3% (26) | 38.5% (26) | 53.8% (26) | 0.0% (26) | 59.3% / 68.8% |

Definitions: **UI state** = probe `scene` vs annotated `scene`; **Hand count** = `len(probe.hand_cards)` vs annotated `hand_count`; **Key cards** = exact multiset match of normalised `probe.hand_cards` vs annotated `hand_cards` only for records with `hand_cards_complete=true` (recall/precision are mean per-image ratios).

## Notes

- Ground truth comes only from data/annotations/annotations.jsonl written by a human (annotated_by == 'human').
- Latency is client wall-clock per HTTP request against a warm llama-server; P95 budget 2500 ms per §7.4.
- Coordinates are mapped from model 0..1000 space to original crop pixels with round((x/1000)*(W_c-1)); no 32-align rounding.
- Extra latency-only repeats are excluded from recognition samples.
- Accuracy metrics in this re-render were evaluated at 2026-12-18T11:58:42+08:00 against current records in data/annotations/annotations.jsonl; original run artifacts were not modified when --no-write was used.
