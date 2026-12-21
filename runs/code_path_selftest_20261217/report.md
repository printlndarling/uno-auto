# Phase 1 Offline Validation Report

- Run ID: `code_path_selftest_20261217`
- Generated: 2026-12-17T16:06:56+08:00
- Server: `http://127.0.0.1:8080`  |  model alias: `qwen3-vl-4b-instruct-q4_k_m`
- Dataset: 1 images (1 human-annotated)
- Note: CODE-PATH SELF-TEST ONLY: temporary annotation outside project, not acceptance data

## Latency (warm server, wall time per HTTP request)

| Variant | N | P50 ms | P95 ms | P99 ms | Max ms | Mean ms | P95 budget |
|:--|--:|--:|--:|--:|--:|--:|:--|
| 1024_mt32 | 1 | 527.9 | 527.9 | 527.9 | 527.9 | 527.9 | PASS |

| 960_mt32 | 1 | 526.1 | 526.1 | 526.1 | 526.1 | 526.1 | PASS |

Budget: P95 ≤ 2500.0 ms (PROJECT_SPEC.md §7.4).

### Server-side timing split

| Variant | prompt tokens (mean) | prompt_ms P50/P95 | predicted_ms P50/P95 |
|:--|--:|--:|--:|
| 1024_mt32 | 1283.0 | 500.7/500.7 | 16.2/16.2 |
| 960_mt32 | 1283.0 | 502.2/502.2 | 14.5/14.5 |

## Accuracy (against human annotations only)

| Variant | Requests | Protocol compliance | Truncated | Annotated | Action type acc. | Color acc. | Coord hit rate |
|:--|--:|--:|--:|--:|--:|--:|--:|
| 1024_mt32 | 1 | 100.0% | 0 | 1 | 100.0% | n/a | n/a |
| 960_mt32 | 1 | 100.0% | 0 | 1 | 100.0% | n/a | n/a |

## Accuracy by hand-count bucket

| Variant | Bucket | Requests | Protocol compliance | Annotated | Action type acc. | Color acc. | Coord hit rate |
|:--|:--|--:|--:|--:|--:|--:|--:|
| 1024_mt32 / ≤6 | 1 | 100.0% | 0 | 1 | 100.0% | n/a | n/a |
| 960_mt32 / ≤6 | 1 | 100.0% | 0 | 1 | 100.0% | n/a | n/a |

## Notes

- Ground truth comes only from data/annotations/annotations.jsonl written by a human (annotated_by == 'human').
- Latency is client wall-clock per HTTP request against a warm llama-server; P95 budget 2500 ms per §7.4.
- Coordinates are mapped from model 0..1000 space to original crop pixels with round((x/1000)*(W_c-1)); no 32-align rounding.
- Extra latency-only repeats are excluded from recognition samples.
