# Vision Gate (OpenCV/HSV-style, numpy-only) Offline Evaluation

- Run ID: `vision_gate_opencv_20261218_v1`
- Generated: 2026-12-18T20:53:17+08:00
- Dataset: 43 frames, 43 human-annotated
- Annotation SHA256 unchanged: `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3` (match expected: True)
- Metric normalization: identical `normalize_color` / `normalize_scene` / `_definite` semantics as `phase1/report.py`.
- Scope: 100% offline, read-only over existing data; no game interaction, no API call, no protected file modified.

## Strict-metric equality table

| Metric | Accuracy | Scored n | Notes |
|:--|--:|--:|:--|
| Effective color exact | **100.0%** (41/41) | 41 | 2 `unknown` round_end records excluded exactly as report.py |
| UI scene exact | **79.1%** (34/43) | 43 | 9 single-frame differences documented below |
| Binary operable gate exact | **100.0%** (43/43) | 43 | GT operable = gt_action_kind in P/UP/PC/UPC/C/D |

### Gate confusion (predicted operable vs. GT actionability)

| TP | TN | FP | FN |
|--:|--:|--:|--:|
| 9 | 34 | 0 | 0 |

## Effective colour low-margin cases (overfit risk monitor)

| Image | GT | Pred | Margin ratio | Scores (R/Y/G/B) |
|:--|:--|:--|--:|:--|
| uno_duo_g35 | B | B | 1.066 | 40/60/3257/3473 |
| uno_duo_g14 | R | R | 1.130 | 4101/688/3629/0 |
| uno_duo_g31 | B | B | 1.308 | 40/1482/3298/4313 |
| uno_duo_g16 | R | R | 1.407 | 9651/6857/0/0 |
| uno_duo_g01 | G | G | 1.441 | 0/53/4332/3006 |

## Scene confusion matrix (GT rows x predicted cols)

| GT \ Pred | animation | challenge_prompt | draw_result | normal | other | plus2_stack | round_end | uno_two_cards |
|:--|--:|--:|--:|--:|--:|--:|--:|--:|
| animation | 10 |  |  | 6 |  |  |  |  |
| challenge_prompt |  | 2 |  |  |  |  |  |  |
| draw_result |  |  | 3 |  |  |  |  |  |
| normal |  |  |  | 15 |  |  |  |  |
| other |  |  |  |  | 2 |  |  |  |
| plus2_stack |  |  |  | 1 |  |  |  |  |
| round_end |  |  |  |  |  |  | 2 |  |
| uno_two_cards |  |  |  | 2 |  |  |  |  |

## Single-frame scene mismatches (all 9)

| Image | GT scene | Pred scene | GT operable | Pred operable | Explanation / debounce |
|:--|:--|:--|:--|:--|:--|
| uno_duo_g02 | animation | normal | False | False | animation transition frame: single-frame HSV looks like normal; ring_self=false so gate stays N; add 2-3 frame stability/debounce in live loop. |
| uno_duo_g03 | uno_two_cards | normal | False | False | semantic GT label uno_two_cards (hand has 2 cards) is not visually distinct from normal; gate operable=false (correct); label needs game context not single-frame pixels. |
| uno_duo_g05 | uno_two_cards | normal | True | True | semantic GT label uno_two_cards (hand has 2 cards); gate operable=true and GT action D; visual cue is normal playfield; label needs game context. |
| uno_duo_g15 | animation | normal | False | False | animation transition frame: single-frame HSV looks like normal; ring_self=false so gate stays N; add multi-frame debounce. |
| uno_duo_g18 | animation | normal | False | False | animation transition frame: single-frame HSV looks like normal; ring_self=false so gate stays N; add multi-frame debounce. |
| uno_duo_g19 | plus2_stack | normal | True | True | semantic GT label plus2_stack (top is +2) is a game-state rule label, not a distinct visual scene; gate operable=true and GT action D. |
| uno_duo_g26 | animation | normal | False | False | animation transition frame: single-frame HSV looks like normal; ring_self=false so gate stays N; add multi-frame debounce. |
| uno_duo_g32 | animation | normal | False | False | animation transition frame: single-frame HSV looks like normal; ring_self=false so gate stays N; add multi-frame debounce. |
| uno_duo_g39 | animation | normal | False | False | animation transition frame: single-frame HSV looks like normal; ring_self=false so gate stays N; add multi-frame debounce. |

Live-loop guidance: require the operable verdict to hold for N consecutive frames (suggested 2-3 frames ≈ 2-3 frames latency) before acting, and additionally hold a 'last stable scene' debounce around animation transitions; never emit a click from a single transition frame.

## Latency (per 1706x960 frame, single process, warm masks)

| Phase | N | P50 ms | P95 ms | P99 ms | Max ms | Mean ms |
|:--|--:|--:|--:|--:|--:|--:|
| CV compute (pass 1, after decode) | 43 | 26.8 | 29.0 | 29.2 | 29.2 | 26.9 |
| CV compute (pass 2, pure RGB) | 43 | 26.9 | 28.5 | 29.2 | 29.6 | 27.0 |
| PNG decode (Pillow) | 43 | 33.4 | 34.3 | 36.2 | 37.4 | 33.2 |
| Total path (decode + compute) | 43 | 60.2 | 62.7 | 63.2 | 63.4 | 60.1 |

Budget target: CV compute < 30 ms/frame. Pass 1 P95 pass = **True**, pass 2 P95 pass = **True**. Decode is outside the gate compute budget and can be overlapped or taken from a shared screen buffer in the live loop.

## ROI validation for dual-track vision

- `top_card` ROI (x,y,w,h px): `[600, 280, 620, 400]`
- `hand` ROI (x,y,w,h px): `[430, 575, 980, 385]`
- Human clickable card boxes checked: 10; covered by hand ROI: 10 (all_covered=True).

## Limitations and anti-overfitting notes

- All thresholds are calibrated in-sample on 43 frames; a held-out capture batch is required before trusting 100% colour accuracy operationally.
- Effective colour accuracy 41/41 excludes 2 records whose GT effective_color is unknown (g33,g34); predicted colour on those frames is still emitted and should be gated by scene/round_end.
- Strict scene accuracy 34/43; six animation transition frames momentarily look normal at single-frame level. Gate still returns operable=false on them (ring_self=false), and live control must add 2-3 frame stability/debounce.
- Three semantic scene labels (uno_two_cards x2, plus2_stack x1) are not visually distinguishable from normal in a single frame; they require hand-count/top-card context rather than extra HSV thresholds.
- colour_select heuristic has zero positive samples in the 43-frame set and is therefore unvalidated; only trigger C when the four-swatch dialog is clearly present and consider confidence gating.
- Do not tune more thresholds on these 43 frames; collect additional full-game captures across brightness/device states for out-of-sample validation.
