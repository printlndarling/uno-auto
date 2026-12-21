# UNO Engine Oracle Offline Backtest

- Run ID: `uno_engine_oracle_20261218_v1`
- Generated: 2026-12-18T21:01:07+08:00
- Dataset: 43 human annotations; 36 complete GT actions; 7 partial (`gt_action_kind=None`)
- Annotation SHA256 unchanged: `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3` (match expected: True)
- Input: structured GT state (Oracle). This measures rule/policy correctness given perfect perception, not end-to-end vision.
- Output: strict v1.50 protocol parsed by `phase1.protocol.parse_action`; scored by `phase1.report.evaluate_row`.

## Strict action metrics (same口径 as phase1/report.py)

| Metric | Value | Scored n |
|:--|--:|--:|
| Protocol compliance | 100.0% | 43 |
| Action type accuracy | **97.2%** (35/36) | 36 |
| Color accuracy | n/a | 0 |
| Coord hit rate | **100.0%** | 6 |

`color_scored=0` because no complete GT record has `gt_action_kind` in `PC/UPC/C` (explanation, not a failure).

### Per-GT-kind agreement

| GT kind | n | Agree |
|:--|--:|--:|
| D | 3 | 2 |
| N | 27 | 27 |
| P | 6 | 6 |

Predicted kind distribution (complete 36): `{"N": 28, "D": 2, "P": 6}`

## Every disagreement (exhaustive)

### `uno_duo_g09` — annotation_rule_ambiguity

- GT action: `D`; engine output: `N` (`N`), reason `missing_clickable_box`
- Problems: action_kind: GT=D engine=N
- Summary: GT=D says 黄9 is not legal on top 红9, but both carry number 9; standard rule 2 allows same-number cross-colour play.
- Detail: Engine legal_cards=['黄9'] because top 红9 and hand 黄9 share number 9 (phase1 prompt rule 2: 同色、同数字或同类型). The human annotation note claims '黄9颜色/数字均不匹配', which contradicts the recorded top card 红9 and hand 黄9. Because GT chose D, no clickable box was annotated for any hand card, so the engine refuses to fabricate coordinates and safely emits N (reason=missing_clickable_box).
- GT top=`红9`, effective_color=`R`, hand=`['黄9', '绿1', '绿禁止']`
- Engine legal_cards: `['黄9']`
- GT notes: 己方头像外圈有红色计时圈（顺时针进度约在表盘6点位置，带星光）→当前轮到己方（用户确认）；顶牌红9、有效色红；己方手牌黄9/绿1/绿禁止均不满足同色、同数字或同类型（黄9颜色/数字均不匹配，绿1颜色/数字均不匹配，绿禁止为功能牌但顶牌是数字牌）。无合法出牌，按规则4/8应主动揭牌D；本回合不出牌，无需先喊UNO。
- Rule-only outcome: Engine would select 黄9 (hand has 3 cards -> normal P, not UP); coordinates unavailable because GT D record has no clickable box.
- Recommended action: Do not edit frozen GT/protocol; adjudicate the rule wording/annotation separately with a human. Keep engine conservative on missing clickable boxes.

## Decision reason breakdown

| Reason | n |
|:--|--:|
| `not_self_turn:unknown` | 10 |
| `not_self_turn:opponent` | 10 |
| `not_self_turn:teammate` | 5 |
| `default_preference` | 5 |
| `unsupported_scene:animation` | 4 |
| `unsupported_scene:draw_result` | 3 |
| `unsupported_scene:challenge_prompt` | 2 |
| `no_legal_play_draw` | 1 |
| `missing_clickable_box` | 1 |
| `plus2_stack_no_draw2` | 1 |
| `same_color_all_out` | 1 |

## Latency

Pure-Python decision time on structured state: P50 0.0000 ms, P95 0.0000 ms, max 0.1000 ms.

## Notes

- The engine intentionally emits `N` rather than fabricating coordinates when a legally playable card lacks a clickable box (safety-first; relevant to the g09 GT/rule ambiguity).
- All other 35 complete records agree on action kind; all 6 coordinate actions land inside a human clickable box.
