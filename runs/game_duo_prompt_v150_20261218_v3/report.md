# Phase 1 Offline Validation Report

- Run ID: `game_duo_prompt_v150_20261218_v3`
- Generated: 2026-12-18T17:22:27+08:00
- Server: `http://127.0.0.1:8080`  |  model alias: `qwen3-vl-4b-instruct-q4_k_m`
- Dataset: 43 images (43 human-annotated)
- Annotation status now: 36 complete / 7 partial / 0 unannotated (total 43)
- Note: paired A/B prompt audit arm v1.50; fixed 1024 mt32; 43 human annotations

## Latency (warm server, wall time per HTTP request)

| Variant | N | P50 ms | P95 ms | P99 ms | Max ms | Mean ms | P95 budget |
|:--|--:|--:|--:|--:|--:|--:|:--|
| 1024_mt32 | 43 | 782.7 | 795.8 | 828.0 | 848.2 | 773.4 | PASS |

Budget: P95 ≤ 2500.0 ms (PROJECT_SPEC.md §7.4).

### Latency-only repeats (excluded from recognition samples)

| Variant | N | P50 ms | P95 ms | P99 ms | Max ms | Mean ms |
|:--|--:|--:|--:|--:|--:|--:|
| 1024_mt32 | 86 | 840.4 | 850.2 | 852.8 | 855.6 | 830.1 |

### Server-side timing split

| Variant | prompt tokens (mean) | prompt_ms P50/P95 | predicted_ms P50/P95 |
|:--|--:|--:|--:|
| 1024_mt32 | 1487.0 | 622.2/632.5 | 129.8/136.1 |

## Accuracy (against human annotations only; `(n)` = scored samples)

| Variant | Requests | Protocol compliance | Truncated | Annotated | Action type acc. (n) | Color acc. (n) | Coord hit rate (n) |
|:--|--:|--:|--:|--:|--:|--:|--:|
| 1024_mt32 | 43 | 100.0% | 0 | 43 | 16.7% (36) | n/a | 50.0% (6) |

`n/a` = no scored sample (n=0) for that metric; a metric is scored only on records whose corresponding annotation field is filled and definite (`unknown` is not scored).

## Accuracy by hand-count bucket

| Variant | Bucket | Requests | Protocol compliance | Annotated | Action type acc. (n) | Color acc. (n) | Coord hit rate (n) |
|:--|:--|--:|--:|--:|--:|--:|--:|
| 1024_mt32 / 10-14 | 1 | 100.0% | 0 | 1 | 0.0% (1) | n/a | n/a |
| 1024_mt32 / 7-9 | 2 | 100.0% | 0 | 2 | 100.0% (1) | n/a | 0.0% (1) |
| 1024_mt32 / >14 | 1 | 100.0% | 0 | 1 | 0.0% (1) | n/a | n/a |
| 1024_mt32 / unknown | 2 | 100.0% | 0 | 2 | n/a | n/a | n/a |
| 1024_mt32 / ≤6 | 37 | 100.0% | 0 | 37 | 15.2% (33) | n/a | 60.0% (5) |

## State probe / card decomposition (diagnostic prompt only; against human annotations)

| Variant | Parsed (rate) | Annotated | Top card (n) | Effective color (n) | Countdown (n) | UI state (n) | Hand count (n) | Key cards exact (n) | Key cards recall / precision |
|:--|--:|--:|--:|--:|--:|--:|--:|--:|:--|
| 1024_mt32 | 38/43 (88.4%) | 43 | 9.7% (31) | 41.7% (36) | 22.2% (36) | 31.6% (38) | 58.3% (36) | 0.0% (36) | 39.7% / 44.9% |

Definitions: **UI state** = probe `scene` vs annotated `scene`; **Hand count** = `len(probe.hand_cards)` vs annotated `hand_count`; **Key cards** = exact multiset match of normalised `probe.hand_cards` vs annotated `hand_cards` only for records with `hand_cards_complete=true` (recall/precision are mean per-image ratios).

## Notes

- Ground truth comes only from data/annotations/annotations.jsonl written by a human (annotated_by == 'human').
- Latency is client wall-clock per HTTP request against a warm llama-server; P95 budget 2500 ms per §7.4.
- Coordinates are mapped from model 0..1000 space to original crop pixels with round((x/1000)*(W_c-1)); no 32-align rounding.
- Extra latency-only repeats are excluded from recognition samples.
