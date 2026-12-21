# Phase 1 Offline Validation Report

- Run ID: `desktop_smoke_20261217`
- Generated: 2026-12-17T16:01:35+08:00
- Server: `http://127.0.0.1:8080`  |  model alias: `qwen3-vl-4b-instruct-q4_k_m`
- Dataset: 2 images (0 human-annotated)
- Note: DEPLOYMENT SMOKE ONLY: real Linux desktop screenshots (WeChat login window + desktop), NOT UNO game frames. No human annotations yet.

## Latency (warm server, wall time per HTTP request)

| Variant | N | P50 ms | P95 ms | P99 ms | Max ms | Mean ms | P95 budget |
|:--|--:|--:|--:|--:|--:|--:|:--|
| original_mt32 | 2 | 1287.4 | 1914.3 | 1970.0 | 1984.0 | 1287.4 | PASS |

| original_mt48 | 2 | 1329.1 | 1946.8 | 2001.7 | 2015.4 | 1329.1 | PASS |

| 1024_mt32 | 2 | 632.9 | 690.8 | 695.9 | 697.2 | 632.9 | PASS |

| 1024_mt48 | 2 | 637.0 | 694.3 | 699.4 | 700.7 | 637.0 | PASS |

| 960_mt32 | 2 | 615.2 | 650.7 | 653.9 | 654.7 | 615.2 | PASS |

| 960_mt48 | 2 | 614.4 | 648.4 | 651.5 | 652.2 | 614.4 | PASS |

Budget: P95 ≤ 2500.0 ms (PROJECT_SPEC.md §7.4).

### Latency-only repeats (excluded from recognition samples)

| Variant | N | P50 ms | P95 ms | P99 ms | Max ms | Mean ms |
|:--|--:|--:|--:|--:|--:|--:|
| original_mt32 | 20 | 1344.1 | 2090.2 | 2092.4 | 2093.0 | 1351.8 |
| original_mt48 | 20 | 1367.4 | 2119.2 | 2120.8 | 2121.2 | 1369.7 |
| 1024_mt32 | 20 | 651.5 | 731.0 | 731.4 | 731.5 | 652.4 |
| 1024_mt48 | 20 | 655.3 | 737.7 | 738.8 | 739.1 | 655.2 |
| 960_mt32 | 20 | 635.8 | 690.3 | 701.9 | 704.7 | 634.1 |
| 960_mt48 | 20 | 634.3 | 688.8 | 692.7 | 693.7 | 633.2 |

### Server-side timing split

| Variant | prompt tokens (mean) | prompt_ms P50/P95 | predicted_ms P50/P95 |
|:--|--:|--:|--:|
| original_mt32 | 2111.0 | 1153.5/1788.8 | 14.1/15.8 |
| original_mt48 | 2111.0 | 1167.3/1809.1 | 14.4/16.3 |
| 1024_mt32 | 1387.0 | 565.5/663.6 | 13.4/13.5 |
| 1024_mt48 | 1387.0 | 567.0/665.8 | 13.4/13.6 |
| 960_mt32 | 1352.0 | 543.5/621.9 | 13.2/13.5 |
| 960_mt48 | 1352.0 | 544.4/620.4 | 12.8/12.9 |

## Accuracy (against human annotations only)

| Variant | Requests | Protocol compliance | Truncated | Annotated | Action type acc. | Color acc. | Coord hit rate |
|:--|--:|--:|--:|--:|--:|--:|--:|
| original_mt32 | 2 | 100.0% | 0 | 0 | n/a | n/a | n/a |
| original_mt48 | 2 | 100.0% | 0 | 0 | n/a | n/a | n/a |
| 1024_mt32 | 2 | 100.0% | 0 | 0 | n/a | n/a | n/a |
| 1024_mt48 | 2 | 100.0% | 0 | 0 | n/a | n/a | n/a |
| 960_mt32 | 2 | 100.0% | 0 | 0 | n/a | n/a | n/a |
| 960_mt48 | 2 | 100.0% | 0 | 0 | n/a | n/a | n/a |

## Accuracy by hand-count bucket

| Variant | Bucket | Requests | Protocol compliance | Annotated | Action type acc. | Color acc. | Coord hit rate |
|:--|:--|--:|--:|--:|--:|--:|--:|

## Notes

- Ground truth comes only from data/annotations/annotations.jsonl written by a human (annotated_by == 'human').
- Latency is client wall-clock per HTTP request against a warm llama-server; P95 budget 2500 ms per §7.4.
- Coordinates are mapped from model 0..1000 space to original crop pixels with round((x/1000)*(W_c-1)); no 32-align rounding.
- Extra latency-only repeats are excluded from recognition samples.
- No annotated images in this run: accuracy metrics are intentionally n/a.
