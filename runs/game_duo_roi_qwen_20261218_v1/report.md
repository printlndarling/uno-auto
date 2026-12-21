# Track-B: ROI-Cropped Local Qwen3-VL-4B Card Recognition

- Run ID: `game_duo_roi_qwen_20261218_v1`
- Window: 2026-12-18T20:56:34+08:00 -> 2026-12-18T20:57:29+08:00
- Server: `http://127.0.0.1:8080` (read-only, existing process); model `qwen3-vl-4b-instruct-q4_k_m`
- Dataset: 43 images, 86 image-requests (top-card ROI + hand ROI)
- Annotation SHA256 unchanged: `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3` (match expected: True)
- Prompt scope: **card recognition only**; no turn gating, no legality/rule reasoning, no action output.
- ROI crops: top_card `[600, 280, 620, 400]`, hand `[430, 575, 980, 385]`; upscaled to 1024 long edge with `phase1.imageops.prepare`.

## Verdict

**NO-GO** — can ROI cropping rescue local Qwen3-VL-4B?

- Top card strict accuracy: **41.7%** (15/36; all-GT denominator 41.7%, unparsed counted wrong)
- Hand exact (key cards): **72.5%** (29/40; all-GT denominator 72.5%)
- Hand count: **87.8%** (36/41; all-GT denominator 87.8%)
- Rationale: Compare against historical full-image Qwen3-VL-4B tuned: top card 19.4% (7/36), key hand exact 2.5% (1/40). If ROI cropping does not lift top card to >=60% and key hand exact to >=30% (still far below DeepSeek tuned 90%), do not rely on local 4B as the card recognizer.

## Strict metrics (same normalization/definite口径 as phase1/report.py probe)

| Metric | Strict acc. (scored n) | All-GT denominator |
|:--|--:|--:|
| Top card exact (parse rate 100.0%) | **41.7%** (15/36) | 41.7% (36) |
| Hand count (parse rate 100.0%) | **87.8%** (36/41) | 87.8% (41) |
| Key hand exact multiset | **72.5%** (29/40) | 72.5% (40) |
| Key hand mean recall / precision | 91.4% / 94.0% | - |

Strict column counts only parsed responses, matching `_probe_metrics_rows` in `phase1/report.py`; the all-GT column additionally counts parse failures as wrong so a low parse rate cannot inflate accuracy.

### Key-hand exact by hand-count bucket (all-GT denominator)

| Bucket | n | Exact | Hand count ok |
|:--|--:|--:|--:|
| 10-14 | 1 | 0/1 | 0/1 |
| 7-9 | 2 | 0/2 | 0/2 |
| >14 | 1 | 0/1 | 0/1 |
| ≤6 | 36 | 29/36 | 35/36 |

## Latency (wall ms per request, local server, warm)

| Arm | N | P50 ms | P95 ms | P99 ms | Max ms | Mean ms |
|:--|--:|--:|--:|--:|--:|--:|
| Top-card ROI request | 43 | 533.1 | 564.1 | 567.5 | 567.6 | 537.1 |
| Hand ROI request | 43 | 527.4 | 645.1 | 850.8 | 882.1 | 526.6 |
| Combined per image (top+hand sequential) | 43 | 1060.1 | 1188.7 | 1393.6 | 1430.7 | 1063.7 |

## Top-card errors on scored GT

| Image | GT | Pred | Raw response |
|:--|:--|:--|:--|
| uno_duo_g01 | 万能+4 | 绿万能+4 | `{"top_card":"绿万能+4"}` |
| uno_duo_g03 | 蓝Reverse | 蓝万能 | `{"top_card":"蓝万能"}` |
| uno_duo_g05 | 万能 | unknown | `{"top_card":"unknown"}` |
| uno_duo_g06 | 万能 | unknown | `{"top_card":"unknown"}` |
| uno_duo_g10 | 红9 | 黑万能+4 | `{"top_card":"黑万能+4"}` |
| uno_duo_g11 | 黄禁止 | 黄万能 | `{"top_card":"黄万能"}` |
| uno_duo_g15 | 万能+4 | 红+4 | `{"top_card":"红+4"}` |
| uno_duo_g16 | 万能+4 | 红万能+4 | `{"top_card":"红万能+4"}` |
| uno_duo_g17 | 红9 | 红10 | `{"top_card":"红10"}` |
| uno_duo_g18 | 红8 | 红9 | `{"top_card":"红9"}` |
| uno_duo_g26 | 万能+4 | 红9 | `{"top_card":"红9"}` |
| uno_duo_g27 | 红+2 | 红9 | `{"top_card":"红9"}` |
| uno_duo_g29 | 蓝8 | 蓝7 | `{"top_card":"蓝7"}` |
| uno_duo_g30 | 万能+4 | unknown | `{"top_card":"unknown"}` |
| uno_duo_g31 | 万能+4 | 红9 | `{"top_card":"红9"}` |
| uno_duo_g35 | 万能（变色牌） | 蓝万能 | `{"top_card":"蓝万能"}` |
| uno_duo_g36 | 绿1/绿6/绿+2/绿色同色全出牌（并排展示，尚未落入弃牌堆） | 绿万能 | `{"top_card":"绿万能"}` |
| uno_duo_g37 | unknown（同色全出动画中：绿色同色全出牌与绿+2等飞向弃牌堆） | 绿+2 | `{"top_card":"绿+2"}` |
| uno_duo_g40 | 绿Reverse/绿9/绿色同色全出牌（并排展示，尚未落入弃牌堆） | 绿9 | `{"top_card":"绿9"}` |
| uno_duo_g41 | 绿色同色全出牌（同色全出落堆后顶牌） | 绿9 | `{"top_card":"绿9"}` |
| uno_duo_g42 | 万能+4 | 黄+4 | `{"top_card":"黄+4"}` |

## Key-hand exact errors (all-GT denominator)

| Image | GT count | Pred count | GT cards | Pred cards |
|:--|--:|--:|:--|:--|
| uno_duo_g11 | 7 | 6 | 万能, 红4, 红8, 黄1, 绿7, 绿禁止, 绿Reverse | ['红4', '红8', '黄1', '绿7', '绿Reverse', '绿+2'] |
| uno_duo_g22 | 5 | 5 | 万能, 红4, 红8, 黄1, 绿Reverse | ['红4', '红8', '黄1', '绿Reverse', '黑万能'] |
| uno_duo_g30 | 9 | 6 | 万能, 红5, 绿0, 绿禁止, 蓝5, 蓝9, 蓝+2, 蓝禁止, 蓝Reverse | ['黄0', '红5', '绿0', '蓝0', '蓝9', '蓝+2'] |
| uno_duo_g31 | 15 | 11 | 万能, 红2, 红5, 黄3, 黄4, 绿0, 绿1, 绿8, 绿禁止, 蓝5, 蓝8, 蓝9, 蓝+2, 蓝禁止, 蓝Reverse | ['黑2', '红5', '黄3', '黄4', '绿0', '绿1', '绿8', '蓝5', '蓝8', '蓝+2', '蓝Reverse'] |
| uno_duo_g32 | 13 | 12 | 万能, 红2, 红5, 黄3, 绿0, 绿1, 绿8, 绿禁止, 蓝5, 蓝8, 蓝9, 蓝禁止, 蓝Reverse | ['红2', '红5', '黄3', '绿0', '绿1', '绿8', '绿0', '蓝5', '蓝8', '蓝9', '蓝0', '蓝+2'] |
| uno_duo_g36 | 4 | 4 | 万能, 红禁止, 黄3, 蓝5 | ['万能', '红0', '黄3', '蓝5'] |
| uno_duo_g37 | 4 | 4 | 万能, 红禁止, 黄3, 蓝5 | ['红0', '黄3', '蓝5', '万能'] |
| uno_duo_g38 | 6 | 6 | 红禁止, 黄3, 黄4, 蓝3, 蓝8, 蓝+2 | ['红0', '黄3', '黄4', '蓝3', '蓝8', '蓝+2'] |
| uno_duo_g39 | 5 | 3 | 红禁止, 黄3, 蓝3, 蓝8, 蓝+2 | ['红禁止', '黄3', '蓝+2'] |
| uno_duo_g41 | 5 | 5 | 红禁止, 黄3, 蓝3, 蓝8, 蓝+2 | ['红0', '黄3', '蓝3', '蓝8', '蓝+2'] |
| uno_duo_g42 | 2 | 2 | 红禁止, 黄3 | ['红0', '黄3'] |

## Image-prep / server notes

- Prep: phase1.imageops.prepare(target='1024', crop=ROI, allow_upscale=True, resample='lanczos', fmt='png')
- Warmup requests (excluded from scored rows): [{"arm": "top_card", "wall_ms": 562.2, "http_status": 200, "error": null}, {"arm": "hand", "wall_ms": 626.92, "http_status": 200, "error": null}]
- Server was already online and was used read-only; no service start/stop/config change and no external paid API call was made.
