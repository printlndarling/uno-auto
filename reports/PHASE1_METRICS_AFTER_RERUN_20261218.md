# Phase 1 Offline Validation Report

- Run ID: `game_duo_screening_20261218_v2`
- Generated: 2026-12-18T16:18:23+08:00
- Server: `http://127.0.0.1:8080`  |  model alias: `qwen3-vl-4b-instruct-q4_k_m`
- Dataset: 43 images (43 human-annotated)
- Annotation status now: 36 complete / 7 partial / 0 unannotated (total 43)
- Note: 43-image human-confirmed annotations (36 complete/7 partial); frozen config/prompt/protocol; fresh server CACHE_RAM=0

## Latency (warm server, wall time per HTTP request)

| Variant | N | P50 ms | P95 ms | P99 ms | Max ms | Mean ms | P95 budget |
|:--|--:|--:|--:|--:|--:|--:|:--|
| original_mt32 | 43 | 1562.2 | 1586.0 | 1612.5 | 1619.8 | 1557.2 | PASS |

| original_mt48 | 43 | 1576.9 | 1676.3 | 1697.1 | 1709.7 | 1591.2 | PASS |

| 1024_mt32 | 43 | 731.5 | 737.8 | 781.0 | 811.7 | 723.8 | PASS |

| 1024_mt48 | 43 | 731.9 | 739.1 | 781.9 | 811.6 | 724.4 | PASS |

| 960_mt32 | 43 | 688.2 | 695.6 | 742.2 | 773.2 | 676.1 | PASS |

| 960_mt48 | 43 | 686.5 | 695.8 | 736.0 | 764.9 | 674.8 | PASS |

Budget: P95 ≤ 2500.0 ms (PROJECT_SPEC.md §7.4).

### Latency-only repeats (excluded from recognition samples)

| Variant | N | P50 ms | P95 ms | P99 ms | Max ms | Mean ms |
|:--|--:|--:|--:|--:|--:|--:|
| original_mt32 | 129 | 1685.1 | 1764.8 | 1807.5 | 1826.9 | 1667.7 |
| original_mt48 | 129 | 1618.6 | 1768.2 | 1808.2 | 1815.2 | 1629.7 |
| 1024_mt32 | 129 | 792.9 | 800.1 | 803.6 | 812.9 | 782.1 |
| 1024_mt48 | 129 | 792.4 | 799.1 | 809.0 | 821.2 | 782.1 |
| 960_mt32 | 129 | 742.0 | 752.5 | 756.1 | 759.3 | 727.3 |
| 960_mt48 | 129 | 741.6 | 752.1 | 759.1 | 770.3 | 726.9 |

### Server-side timing split

| Variant | prompt tokens (mean) | prompt_ms P50/P95 | predicted_ms P50/P95 |
|:--|--:|--:|--:|
| original_mt32 | 2501.0 | 1375.0/1384.4 | 121.9/129.3 |
| original_mt48 | 2501.0 | 1387.0/1478.5 | 123.3/128.7 |
| 1024_mt32 | 1487.0 | 585.5/591.0 | 116.4/119.0 |
| 1024_mt48 | 1487.0 | 586.0/591.5 | 116.7/119.1 |
| 960_mt32 | 1421.0 | 547.0/552.2 | 115.3/116.4 |
| 960_mt48 | 1421.0 | 546.0/550.2 | 115.4/116.3 |

## Accuracy (against human annotations only; `(n)` = scored samples)

| Variant | Requests | Protocol compliance | Truncated | Annotated | Action type acc. (n) | Color acc. (n) | Coord hit rate (n) |
|:--|--:|--:|--:|--:|--:|--:|--:|
| original_mt32 | 43 | 100.0% | 0 | 43 | 16.7% (36) | n/a | 50.0% (6) |
| original_mt48 | 43 | 100.0% | 0 | 43 | 16.7% (36) | n/a | 50.0% (6) |
| 1024_mt32 | 43 | 100.0% | 0 | 43 | 16.7% (36) | n/a | 50.0% (6) |
| 1024_mt48 | 43 | 100.0% | 0 | 43 | 16.7% (36) | n/a | 50.0% (6) |
| 960_mt32 | 43 | 90.7% | 0 | 43 | 11.1% (36) | n/a | 33.3% (6) |
| 960_mt48 | 43 | 90.7% | 0 | 43 | 11.1% (36) | n/a | 33.3% (6) |

`n/a` = no scored sample (n=0) for that metric; a metric is scored only on records whose corresponding annotation field is filled and definite (`unknown` is not scored).

## Accuracy by hand-count bucket

| Variant | Bucket | Requests | Protocol compliance | Annotated | Action type acc. (n) | Color acc. (n) | Coord hit rate (n) |
|:--|:--|--:|--:|--:|--:|--:|--:|
| original_mt32 / 10-14 | 1 | 100.0% | 0 | 1 | 0.0% (1) | n/a | n/a |
| original_mt32 / 7-9 | 2 | 100.0% | 0 | 2 | 100.0% (1) | n/a | 0.0% (1) |
| original_mt32 / >14 | 1 | 100.0% | 0 | 1 | 0.0% (1) | n/a | n/a |
| original_mt32 / unknown | 2 | 100.0% | 0 | 2 | n/a | n/a | n/a |
| original_mt32 / ≤6 | 37 | 100.0% | 0 | 37 | 15.2% (33) | n/a | 60.0% (5) |
| original_mt48 / 10-14 | 1 | 100.0% | 0 | 1 | 0.0% (1) | n/a | n/a |
| original_mt48 / 7-9 | 2 | 100.0% | 0 | 2 | 100.0% (1) | n/a | 0.0% (1) |
| original_mt48 / >14 | 1 | 100.0% | 0 | 1 | 0.0% (1) | n/a | n/a |
| original_mt48 / unknown | 2 | 100.0% | 0 | 2 | n/a | n/a | n/a |
| original_mt48 / ≤6 | 37 | 100.0% | 0 | 37 | 15.2% (33) | n/a | 60.0% (5) |
| 1024_mt32 / 10-14 | 1 | 100.0% | 0 | 1 | 0.0% (1) | n/a | n/a |
| 1024_mt32 / 7-9 | 2 | 100.0% | 0 | 2 | 100.0% (1) | n/a | 0.0% (1) |
| 1024_mt32 / >14 | 1 | 100.0% | 0 | 1 | 0.0% (1) | n/a | n/a |
| 1024_mt32 / unknown | 2 | 100.0% | 0 | 2 | n/a | n/a | n/a |
| 1024_mt32 / ≤6 | 37 | 100.0% | 0 | 37 | 15.2% (33) | n/a | 60.0% (5) |
| 1024_mt48 / 10-14 | 1 | 100.0% | 0 | 1 | 0.0% (1) | n/a | n/a |
| 1024_mt48 / 7-9 | 2 | 100.0% | 0 | 2 | 100.0% (1) | n/a | 0.0% (1) |
| 1024_mt48 / >14 | 1 | 100.0% | 0 | 1 | 0.0% (1) | n/a | n/a |
| 1024_mt48 / unknown | 2 | 100.0% | 0 | 2 | n/a | n/a | n/a |
| 1024_mt48 / ≤6 | 37 | 100.0% | 0 | 37 | 15.2% (33) | n/a | 60.0% (5) |
| 960_mt32 / 10-14 | 1 | 100.0% | 0 | 1 | 0.0% (1) | n/a | n/a |
| 960_mt32 / 7-9 | 2 | 100.0% | 0 | 2 | 100.0% (1) | n/a | 100.0% (1) |
| 960_mt32 / >14 | 1 | 100.0% | 0 | 1 | 0.0% (1) | n/a | n/a |
| 960_mt32 / unknown | 2 | 100.0% | 0 | 2 | n/a | n/a | n/a |
| 960_mt32 / ≤6 | 37 | 89.2% | 0 | 37 | 9.1% (33) | n/a | 20.0% (5) |
| 960_mt48 / 10-14 | 1 | 100.0% | 0 | 1 | 0.0% (1) | n/a | n/a |
| 960_mt48 / 7-9 | 2 | 100.0% | 0 | 2 | 100.0% (1) | n/a | 100.0% (1) |
| 960_mt48 / >14 | 1 | 100.0% | 0 | 1 | 0.0% (1) | n/a | n/a |
| 960_mt48 / unknown | 2 | 100.0% | 0 | 2 | n/a | n/a | n/a |
| 960_mt48 / ≤6 | 37 | 89.2% | 0 | 37 | 9.1% (33) | n/a | 20.0% (5) |

## State probe / card decomposition (diagnostic prompt only; against human annotations)

| Variant | Parsed (rate) | Annotated | Top card (n) | Effective color (n) | Countdown (n) | UI state (n) | Hand count (n) | Key cards exact (n) | Key cards recall / precision |
|:--|--:|--:|--:|--:|--:|--:|--:|--:|:--|
| 1024_mt32 | 38/43 (88.4%) | 43 | 9.7% (31) | 41.7% (36) | 22.2% (36) | 31.6% (38) | 58.3% (36) | 0.0% (36) | 39.7% / 44.9% |
| 1024_mt48 | 38/43 (88.4%) | 43 | 9.7% (31) | 41.7% (36) | 22.2% (36) | 31.6% (38) | 58.3% (36) | 0.0% (36) | 39.7% / 44.9% |
| 960_mt32 | 36/43 (83.7%) | 43 | 13.3% (30) | 45.7% (35) | 25.7% (35) | 36.1% (36) | 45.7% (35) | 0.0% (35) | 37.7% / 42.7% |
| 960_mt48 | 36/43 (83.7%) | 43 | 13.3% (30) | 45.7% (35) | 25.7% (35) | 36.1% (36) | 45.7% (35) | 0.0% (35) | 37.7% / 42.7% |
| original_mt32 | 40/43 (93.0%) | 43 | 12.1% (33) | 47.4% (38) | 34.2% (38) | 35.0% (40) | 50.0% (38) | 2.6% (38) | 54.4% / 61.9% |
| original_mt48 | 40/43 (93.0%) | 43 | 12.1% (33) | 47.4% (38) | 34.2% (38) | 35.0% (40) | 50.0% (38) | 2.6% (38) | 54.4% / 61.9% |

Definitions: **UI state** = probe `scene` vs annotated `scene`; **Hand count** = `len(probe.hand_cards)` vs annotated `hand_count`; **Key cards** = exact multiset match of normalised `probe.hand_cards` vs annotated `hand_cards` only for records with `hand_cards_complete=true` (recall/precision are mean per-image ratios).

## Notes

- Ground truth comes only from data/annotations/annotations.jsonl written by a human (annotated_by == 'human').
- Latency is client wall-clock per HTTP request against a warm llama-server; P95 budget 2500 ms per §7.4.
- Coordinates are mapped from model 0..1000 space to original crop pixels with round((x/1000)*(W_c-1)); no 32-align rounding.
- Extra latency-only repeats are excluded from recognition samples.
- Accuracy metrics in this re-render were evaluated at 2026-12-18T16:18:37+08:00 against current records in data/annotations/annotations.jsonl; original run artifacts were not modified when --no-write was used.
