# 模型错误分析报告（官方标注对照版） — `game_duo_screening_20261217_v1`

- 生成时间：2026-12-18T12:05:31+08:00
- 分析脚本：`python -m phase1 analyze-errors --run-id game_duo_screening_20261217_v1`（只读原 run，不修改 `runs/game_duo_screening_20261217_v1/`）
- 被分析数据：27 张真实游戏截图 × 3 档分辨率（original / 1024 / 960）× 2 个 max_tokens（32 / 48） = 162 条动作预测；诊断探针 162 条；重复延迟请求 486 条。
- **真值状态（关键声明）**：`data/annotations/annotations.jsonl` 中这 27 张图的标注状态为 complete=26，partial=1，unannotated=0，missing=0。
- **官方标注已写入**：以下 §0 与 §5 以 `annotated_by == "human"` 的官方记录为唯一真值；`docs/annotation_review_sheet.md`、模型输出与任何 `annotated_by != "human"` 的内容仍**不是真值**。`g10` 因冻结协议 v1.50 无抽牌后「保留/打出」动作而保持 partial，其 `gt_action_kind` 不计入动作类型准确率分母。
- 原始 run 目录 `runs/game_duo_screening_20261217_v1/`（predictions.jsonl / probe.jsonl / latency_only.jsonl / summary.json / report.md / config_snapshot.json）未被覆盖；本报告产物另存于 `runs/model_error_analysis_20261217/`。

## 0. 官方标注对照总览（current official annotations, recomputed）

- 官方标注当前状态：complete=26 / partial=1 / unannotated=0（total 27）。 未填/unknown 字段不计分；严格协议解析失败（如 960 的 `P 481`）即使解析占位为 `N`，也不会被算作动作类型正确。
- 同一快照亦写入 `reports/PHASE1_METRICS_SNAPSHOT_AFTER_ANNOTATION_20261218.md`（由 `phase1 report --no-write` 生成，不改原 run 文件）。

### 0.1 动作预测准确率（官方标注为真值）

| Variant | Requests | Protocol compliance | Truncated | Action type acc. (n) | Color acc. (n) | Coord hit rate (n) |
|:--|--:|--:|--:|--:|--:|--:|
| original_mt32 | 27 | 100.0% | 0 | 15.4% (26) | n/a | 50.0% (4) |
| original_mt48 | 27 | 100.0% | 0 | 15.4% (26) | n/a | 50.0% (4) |
| 1024_mt32 | 27 | 100.0% | 0 | 15.4% (26) | n/a | 50.0% (4) |
| 1024_mt48 | 27 | 100.0% | 0 | 15.4% (26) | n/a | 50.0% (4) |
| 960_mt32 | 27 | 85.2% | 0 | 7.7% (26) | n/a | 25.0% (4) |
| 960_mt48 | 27 | 85.2% | 0 | 7.7% (26) | n/a | 25.0% (4) |

Color acc. 为 `n/a` 是因为当前 27 张官方标注中没有 `gt_action_kind ∈ {PC,UPC,C}` 的样本（并非选色全错）；`g10` partial 使动作类型分母为 26。

### 0.2 诊断探针 / 牌面拆解准确率（官方标注为真值）

| Variant | Parsed (rate) | Top card (n) | Effective color (n) | Countdown (n) | UI state (n) | Hand count (n) | Key cards exact (n) | Mean recall / precision |
|:--|--:|--:|--:|--:|--:|--:|--:|:--|
| 1024_mt32 | 25/27 (92.6%) | 10.0% (20) | 52.0% (25) | 28.0% (25) | 36.0% (25) | 76.0% (25) | 0.0% (25) | 40.9% / 44.5% |
| 1024_mt48 | 25/27 (92.6%) | 10.0% (20) | 52.0% (25) | 28.0% (25) | 36.0% (25) | 76.0% (25) | 0.0% (25) | 40.9% / 44.5% |
| 960_mt32 | 24/27 (88.9%) | 10.5% (19) | 54.2% (24) | 33.3% (24) | 37.5% (24) | 62.5% (24) | 0.0% (24) | 38.8% / 42.8% |
| 960_mt48 | 24/27 (88.9%) | 10.5% (19) | 54.2% (24) | 33.3% (24) | 37.5% (24) | 62.5% (24) | 0.0% (24) | 38.8% / 42.8% |
| original_mt32 | 26/27 (96.3%) | 14.3% (21) | 53.8% (26) | 42.3% (26) | 38.5% (26) | 53.8% (26) | 0.0% (26) | 59.3% / 68.8% |
| original_mt48 | 26/27 (96.3%) | 14.3% (21) | 53.8% (26) | 42.3% (26) | 38.5% (26) | 53.8% (26) | 0.0% (26) | 59.3% / 68.8% |

判分口径：探针未解析行不进入对应准确率分母；`unknown` 真值不计分；UI state 为探针 `scene` 与官方 `scene` 精确匹配（官方 scene 含 animation/draw_result/plus2_stack 等是原 v1.50 探针枚举之外的真实场景）。

## 1. 协议层客观汇总（无需真值）

| Variant | 请求数 | P | N | 其他动作(D/UP/PC/UPC/C) | 协议合规率 | finish=stop / length | 平均 completion tokens | 平均 prompt tokens |
|:--|--:|--:|--:|--:|--:|:--|--:|--:|
| original_mt32 | 27 | 27 | 0 | 0 | 100.0% | 27 / 0 | 10.0 | 2501.0 |
| original_mt48 | 27 | 27 | 0 | 0 | 100.0% | 27 / 0 | 10.0 | 2501.0 |
| 1024_mt32 | 27 | 27 | 0 | 0 | 100.0% | 27 / 0 | 10.0 | 1487.0 |
| 1024_mt48 | 27 | 27 | 0 | 0 | 100.0% | 27 / 0 | 10.0 | 1487.0 |
| 960_mt32 | 27 | 23 | 4 | 0 | 85.2% | 27 / 0 | 9.41 | 1421.0 |
| 960_mt48 | 27 | 23 | 4 | 0 | 85.2% | 27 / 0 | 9.41 | 1421.0 |

补充客观事实：

- 全部 162 条动作预测的严格解析结果只有 `P`（154 条）与 `N`（8 条，全部为 `regex_mismatch`）；`D`、`UP`、`PC`、`UPC`、`C` 在整次实验中**一次都没有被模型输出**。
- 全部预测 `finish_reason` 均为 `stop`，`length` 截断 0 条；`http_status` 非 200 为 0 条，`error` 非空为 0 条。
- max_tokens 32 与 48 的原始输出逐条完全相同：81/81；无一条因 max_tokens 不同而变化（temperature=0，同一图像同一分辨率下两次输出一致）。

### 1.1 各档分辨率的原始输出分布（mt32 与 mt48 合并计数）

| Target | 请求数 | 协议合规率 | P | N | 原始输出直方图（raw → 次数） | 平均 prompt tokens | 发送尺寸 |
|:--|--:|--:|--:|--:|:--|--:|:--|
| original | 54 | 100.0% | 54 | 0 | `P 480 840`×24；`P 500 800`×10；`P 450 850`×6；`P 580 850`×6；`P 420 800`×2；`P 480 850`×2；`P 520 850`×2；`P 680 880`×2 | 2501.0 | 1706×960 |
| 1024 | 54 | 100.0% | 54 | 0 | `P 480 840`×12；`P 450 850`×8；`P 500 800`×6；`P 420 800`×4；`P 420 840`×4；`P 520 840`×4；`P 380 840`×2；`P 440 800`×2；`P 480 800`×2；`P 480 850`×2；`P 488 848`×2；`P 492 848`×2；`P 500 700`×2；`P 580 840`×2 | 1487.0 | 1024×576 |
| 960 | 54 | 85.2% | 46 | 8 | `P 500 800`×22；`P 480 840`×8；`P 481`×8；`P 520 800`×4；`P 520 840`×4；`P 420 800`×2；`P 420 840`×2；`P 580 840`×2；`P 600 800`×2 | 1421.0 | 960×540 |

## 2. 三档分辨率逐图对比

下表每一格是该图在该分辨率下的**原始输出**（mt32 与 mt48 相同，故合为一列；“≠原”表示与 original 档原始字符串不同）。

| 图像 | original | 1024 | 960 | 960 解析 | 说明 |
|:--|:--|:--|:--|:--|:--|
| uno_duo_g01 | `P 580 850` | `P 520 840` ≠原 | `P 500 800` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g02 | `P 450 850` | `P 480 840` ≠原 | `P 500 800` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g03 | `P 480 840` | `P 492 848` ≠原 | `P 500 800` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g04 | `P 500 800` | `P 488 848` ≠原 | `P 500 800` | P (ok) | 1024≠原 |
| uno_duo_g05 | `P 480 840` | `P 500 800` ≠原 | `P 500 800` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g06 | `P 480 840` | `P 480 840` | `P 500 800` ≠原 | P (ok) | 960≠原 |
| uno_duo_g07 | `P 450 850` | `P 450 850` | `P 480 840` ≠原 | P (ok) | 960≠原 |
| uno_duo_g08 | `P 480 850` | `P 450 850` ≠原 | `P 500 800` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g09 | `P 500 800` | `P 450 850` ≠原 | `P 480 840` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g10 | `P 450 850` | `P 500 800` ≠原 | `P 480 840` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g11 | `P 420 800` | `P 420 800` | `P 520 800` ≠原 | P (ok) | 960≠原 |
| uno_duo_g12 | `P 580 850` | `P 580 840` ≠原 | `P 481` ≠原 | N (regex_mismatch) | 1024≠原；960≠原；**960协议退化→N** |
| uno_duo_g13 | `P 480 840` | `P 480 840` | `P 481` ≠原 | N (regex_mismatch) | 960≠原；**960协议退化→N** |
| uno_duo_g14 | `P 480 840` | `P 480 850` ≠原 | `P 481` ≠原 | N (regex_mismatch) | 1024≠原；960≠原；**960协议退化→N** |
| uno_duo_g15 | `P 480 840` | `P 480 840` | `P 420 840` ≠原 | P (ok) | 960≠原 |
| uno_duo_g16 | `P 480 840` | `P 480 840` | `P 520 840` ≠原 | P (ok) | 960≠原 |
| uno_duo_g17 | `P 580 850` | `P 480 800` ≠原 | `P 600 800` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g18 | `P 480 840` | `P 440 800` ≠原 | `P 520 800` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g19 | `P 520 850` | `P 520 840` ≠原 | `P 580 840` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g20 | `P 500 800` | `P 500 700` ≠原 | `P 500 800` | P (ok) | 1024≠原 |
| uno_duo_g21 | `P 500 800` | `P 380 840` ≠原 | `P 500 800` | P (ok) | 1024≠原 |
| uno_duo_g22 | `P 680 880` | `P 420 800` ≠原 | `P 481` ≠原 | N (regex_mismatch) | 1024≠原；960≠原；**960协议退化→N** |
| uno_duo_g23 | `P 480 840` | `P 420 840` ≠原 | `P 420 800` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g24 | `P 500 800` | `P 500 800` | `P 500 800` | P (ok) | 三档一致 |
| uno_duo_g25 | `P 480 840` | `P 450 850` ≠原 | `P 500 800` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g26 | `P 480 840` | `P 420 840` ≠原 | `P 520 840` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g27 | `P 480 840` | `P 480 840` | `P 480 840` | P (ok) | 三档一致 |

跨分辨率原始输出一致性的客观统计（每个 max_tokens 下，27 张图）：

- mt32 1024_vs_original：相同 8/27；不同图像：g01, g02, g03, g04, g05, g08, g09, g10, g12, g14, g17, g18, g19, g20, g21, g22, g23, g25, g26
- mt32 960_vs_original：相同 5/27；不同图像：g01, g02, g03, g05, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g16, g17, g18, g19, g22, g23, g25, g26
- mt32 960_vs_1024：相同 3/27；不同图像：g01, g02, g03, g04, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g16, g17, g18, g19, g20, g21, g22, g23, g25, g26
- mt48 1024_vs_original：相同 8/27；不同图像：g01, g02, g03, g04, g05, g08, g09, g10, g12, g14, g17, g18, g19, g20, g21, g22, g23, g25, g26
- mt48 960_vs_original：相同 5/27；不同图像：g01, g02, g03, g05, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g16, g17, g18, g19, g22, g23, g25, g26
- mt48 960_vs_1024：相同 3/27；不同图像：g01, g02, g03, g04, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g16, g17, g18, g19, g20, g21, g22, g23, g25, g26

> 说明：原始字符串不同只表示三档输出不一致，**不等于错误**；哪一档正确需要人工真值判定。同一张图 original/1024/960 给出的归一化坐标不同，映射回各自裁剪画布后落点也可能不同。

## 3. 诊断探针（STATE_PROBE JSON）分析

探针使用 Phase 1 冻结诊断 prompt（max_tokens=192），仅做信息抽取，不参与动作决策，其输出也**绝不进入人工真值**。

| Variant | 解析成功 | 解析率 | top_card=unknown | effective_color=unknown | countdown=null | scene 取值 | 手牌列表长度分布 | 探针 wall P50/P95 ms |
|:--|--:|--:|--:|--:|--:|:--|:--|:--|
| original_mt32 | 26/27 | 96.3% | 9 | 9 | 1 | normal:26 | 2张:6, 3张:15, 4张:2, 5张:2, 6张:1 | 1803.5/1984.5 |
| original_mt48 | 26/27 | 96.3% | 9 | 9 | 1 | normal:26 | 2张:6, 3张:15, 4张:2, 5张:2, 6张:1 | 1804.2/1999.2 |
| 1024_mt32 | 25/27 | 92.6% | 5 | 5 | 4 | normal:25 | 2张:3, 3张:11, 4张:8, 5张:1, 6张:2 | 961.9/2575.6 |
| 1024_mt48 | 25/27 | 92.6% | 5 | 5 | 4 | normal:25 | 2张:3, 3张:11, 4张:8, 5张:1, 6张:2 | 993.4/2602.6 |
| 960_mt32 | 24/27 | 88.9% | 5 | 5 | 10 | normal:24 | 2张:3, 3张:10, 4张:8, 5张:1, 6张:1, 7张:1 | 909.0/3117.6 |
| 960_mt48 | 24/27 | 88.9% | 5 | 5 | 10 | normal:24 | 2张:3, 3张:10, 4张:8, 5张:1, 6张:1, 7张:1 | 899.9/3157.5 |

### 3.1 探针 JSON 重复循环与解析失败（逐条）

| Variant | 图像 | raw 长度 | 是否以 `}` 结尾 | 重复 token / 末尾连续次数 | 最长重复计数 | 探针 wall ms | error | raw 尾部（省略开头） |
|:--|:--|--:|:--|:--|--:|--:|:--|:--|
| original_mt32 | uno_duo_g21 | 361 | False | 黄1 / 59 | 黄1×59 | 4205.01 | None | `1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄` |
| original_mt48 | uno_duo_g21 | 361 | False | 黄1 / 59 | 黄1×59 | 4180.21 | None | `1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄` |
| 1024_mt32 | uno_duo_g20 | 349 | False | 红2 / 59 | 红2×59 | 3231.82 | None | `红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","` |
| 1024_mt32 | uno_duo_g21 | 361 | False | 红1 / 59 | 红1×59 | 3185.18 | None | `1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红` |
| 1024_mt48 | uno_duo_g20 | 349 | False | 红2 / 59 | 红2×59 | 3254.67 | None | `红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","` |
| 1024_mt48 | uno_duo_g21 | 361 | False | 红1 / 59 | 红1×59 | 3216.2 | None | `1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红` |
| 960_mt32 | uno_duo_g03 | 349 | False | 红7 / 55 | 红7×56 | 3177.98 | None | `红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","` |
| 960_mt32 | uno_duo_g20 | 349 | False | 红2 / 59 | 红2×59 | 3119.5 | None | `红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","` |
| 960_mt32 | uno_duo_g21 | 361 | False | 黄1 / 59 | 黄1×59 | 3113.23 | None | `1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄` |
| 960_mt48 | uno_duo_g03 | 349 | False | 红7 / 55 | 红7×56 | 3199.93 | None | `红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","` |
| 960_mt48 | uno_duo_g20 | 349 | False | 红2 / 59 | 红2×59 | 3119.82 | None | `红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","` |
| 960_mt48 | uno_duo_g21 | 361 | False | 黄1 / 59 | 黄1×59 | 3173.59 | None | `1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄` |

客观观察：

- 所有失败探针的 raw 都是**未闭合的 JSON 片段**：在 `hand_cards` 数组内把同一张牌（如 `黄1`、`红2`、`红7`）连续重复到 token 预算耗尽，末尾没有 `}`，导致 `json.loads` 失败；不是动作协议解析失败，也不影响同图动作预测（动作预测本身均正常 stop）。
- 失败探针行的 `wall_ms` 明显高于解析成功行（见上表与该节末尾统计）；失败行没有记录 `finish_reason` / `completion_tokens`（探针行字段限制），只能从 raw 未闭合 + 固定 `max_tokens=192` 推断为预算耗尽，**不能直接断言 finish_reason=length**；这是本次实验记录的一个可观测性缺口，下一轮 benchmark 应补齐探针的 finish_reason/completion_tokens。
- 失败只出现在少数图：original 档 `g21`（1 张），1024 档 `g20`、`g21`（2 张），960 档 `g03`、`g20`、`g21`（3 张）；mt32 与 mt48 重复出现同样的失败。
- 960 档比 original 档多出 `g03` 与 `g20` 两张图的探针循环失败，且解析成功数 (24 vs 26) 为三档最低；1024 档为 25。

探针失败的 wall 时间对比（所有失败行 vs 同 variant 解析成功行）：

| Variant | 失败行数 | 失败行 wall P50/P95 ms | 成功行 wall P50/P95 ms |
|:--|--:|:--|:--|
| original_mt32 | 1 | 4205.0/4205.0 | 1802.0/1964.4 |
| original_mt48 | 1 | 4180.2/4180.2 | 1803.2/1974.0 |
| 1024_mt32 | 2 | 3208.5/3229.5 | 953.9/1097.8 |
| 1024_mt48 | 2 | 3235.4/3252.7 | 989.8/1112.9 |
| 960_mt32 | 3 | 3119.5/3172.1 | 882.8/1028.6 |
| 960_mt48 | 3 | 3173.6/3197.3 | 896.1/1053.1 |

### 3.2 探针跨分辨率一致性（无真值，仅不一致计数与图像）

**mt32**（original 为参照；比较三档探针字段值，任一方未解析或字段缺失也计入该字段差异）：

| 字段 | 与 original 不同的图像数 | 图像 |
|:--|--:|:--|
| top_card | 18/27 | g02, g03, g04, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g17, g19, g20, g23, g26 |
| effective_color | 12/27 | g02, g03, g06, g08, g09, g11, g12, g13, g15, g17, g20, g23 |
| hand_cards 列表（顺序无关） | 25/27 | g01, g02, g03, g04, g05, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g16, g17, g18, g20, g22, g23, g24, g25, g26, g27 |
| 手牌张数 | 15/27 | g01, g02, g03, g07, g08, g11, g12, g14, g15, g16, g17, g20, g23, g26, g27 |
| countdown_s | 15/27 | g01, g02, g03, g10, g11, g12, g13, g14, g16, g18, g19, g20, g22, g23, g25 |
| scene | 2/27 | g03, g20 |

**mt48**（original 为参照；比较三档探针字段值，任一方未解析或字段缺失也计入该字段差异）：

| 字段 | 与 original 不同的图像数 | 图像 |
|:--|--:|:--|
| top_card | 18/27 | g02, g03, g04, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g17, g19, g20, g23, g26 |
| effective_color | 12/27 | g02, g03, g06, g08, g09, g11, g12, g13, g15, g17, g20, g23 |
| hand_cards 列表（顺序无关） | 25/27 | g01, g02, g03, g04, g05, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g16, g17, g18, g20, g22, g23, g24, g25, g26, g27 |
| 手牌张数 | 15/27 | g01, g02, g03, g07, g08, g11, g12, g14, g15, g16, g17, g20, g23, g26, g27 |
| countdown_s | 15/27 | g01, g02, g03, g10, g11, g12, g13, g14, g16, g18, g19, g20, g22, g23, g25 |
| scene | 2/27 | g03, g20 |

补充：探针 original/1024/960 三档的原始 JSON 几乎从不完全相同（mt32 同值 0/27；mt48 同值 0/27）；同一个模型在三档分辨率下给出不同牌面/手牌/倒计时，说明输入缩放对识别结果影响很大；哪档更接近真值见 §0 的官方标注探针准确率与 §5 逐图对照。

## 4. 分类错误分析（客观观察 + 官方标注准确率对照）

### 4.1 牌面拆解 / 手牌牌面识别

- 客观观察：探针 `hand_cards` 在不同分辨率之间差异显著——手牌列表（顺序无关）与 original 不一致的图 mt32 为 25/27；手牌张数不一致 15/27。例如 g05 在 original 被读成 `[绿1, 红+4]`，1024 为 `[红1, 红0]`，960 为 `[红1, 绿0]`；g08 在 960 出现 `红+4` 连续重复 4 次；g11/g12/g18/g22/g27 的 `万能`/`+4`/`+2` 在不同档位被读成不同牌。
- 可能涉及的识别困难（仅假设）：手牌重叠排列下只露出窄条、功能牌/数字牌缩写（`+2`/`+4`/`禁止`/`交换`）、部分牌被弹窗或动效遮挡、低分辨率下牌面细节丢失。
- 官方标注对照：关键手牌 exact 在 original/1024 为 0/25，在 960 为 0/24（远低于 §7.4 的 ≥95%）；平均按图 recall / precision 分别为 original 59.3%/68.8%、1024 40.9%/44.5%、960 38.8%/42.8%（§0.2）。`hand_cards` 顺序无意义但探针经常缺失/多报/把牌面写错，故 exact 全败。

### 4.2 顶牌与有效颜色

- original_mt32：top_card=unknown 9/26，effective_color=unknown 9/26。
- original_mt48：top_card=unknown 9/26，effective_color=unknown 9/26。
- 1024_mt32：top_card=unknown 5/25，effective_color=unknown 5/25。
- 1024_mt48：top_card=unknown 5/25，effective_color=unknown 5/25。
- 960_mt32：top_card=unknown 5/24，effective_color=unknown 5/24。
- 960_mt48：top_card=unknown 5/24，effective_color=unknown 5/24。
- 跨分辨率 top_card 不一致图数 mt32：18/27；effective_color 不一致：12/27。
- `effective_color` 的 unknown 数量与 `top_card` 几乎完全同步，说明模型在顶牌看不清时连带放弃有效颜色；官方标注中有效颜色按中央箭头颜色记录，与顶牌颜色可能不同（如 g05/g06 顶牌万能、中央箭头为 R）。
- 官方标注对照：顶牌识别率 original 14.3% (3/21)、1024 10.0% (2/20)、960 10.5% (2/19)；有效颜色 original 53.8% (14/26)、1024 52.0% (13/25)、960 54.2% (13/24)（§0.2）。g19 顶牌官方标注确认为 `红+2`（原探针三档读成 红4/红1/红4）。
- 已知探针 JSON 枚举只有 `normal/color_select/draw_penalty/uno_two_cards` 四种 scene，不包含 pre-draw 弹窗等新增场景；探针不能直接覆盖新场景是 prompt 版本限制。

### 4.3 手牌张数

- 探针解析成功行中，`len(hand_cards)` 的取值集合为 [2, 3, 4, 5, 6, 7] 张；例如 original 档分布为 2张×6, 3张×15, 4张×2, 5张×2, 6张×1。
- `len(hand_cards)` 不等于真实手牌数——它只数探针“列出来”的牌，可能漏牌或重复（如循环失败前重复 50+ 次）。官方标注对照的 `len(probe.hand_cards) == hand_count` 准确率为 original 53.8% (14/26)、1024 76.0% (19/25)、960 62.5% (15/24)（§0.2）。
- 现有 27 张截图的探针结果没有出现 >7 张的解析成功结果；当前数据集中 10–14 张手牌/严重重叠场景覆盖不足，无法据此评价高张数区间表现。

### 4.4 UI 状态识别

- 解析成功的探针行 `scene` **全部为 `normal`**（original 26/26、1024 25/25、960 24/24），从未输出 `color_select`、`draw_penalty`、`uno_two_cards` 或其他任何值。
- 官方标注覆盖：animation 13、normal 10、uno_two_cards 2、draw_result 1、plus2_stack 1（按官方 `scene`）。模型探针输出全为 `normal`，故 UI state 准确率 = normal 场景命中数：original 38.5% (10/26)、1024 36.0% (9/25)、960 37.5% (9/24)（§0.2）；探针 prompt 枚举只有 4 类、不含 animation/draw_result/plus2_stack，属于冻结协议的真实覆盖缺口。

### 4.5 动作类型坍缩为 P

- 162 条动作预测：P 154 条，N（regex_mismatch）8 条；D/UP/PC/UPC/C 共 0 条。
- 观察：模型在语法上完全有能力输出其他动作（协议允许、prompt 有列出），但实际输出几乎唯一选择 `P`；即便探针读出 `top_card` 是 `万能`/`+4`（如 g14 的 `红啦`、g18 的 `红+4`、g12 的 `绿+2` 等），动作仍只出 `P x y`，没有出现 `PC`（出万能/ +4 同时选色）、`C`（独立选色）、`UP/UPC`（两张手牌前先喊 UNO）、`D`（无牌可出或 +2 罚牌）。
- 可能原因（均待验证，不作结论）：(a) 27 张截图中绝大部分是普通可出牌回合，没有足够的选色弹窗/抽牌弹窗/+2 罚牌/0-1 张手牌边界场景；(b) prompt 的 FORMAT 段落第一个示例动作是 `P x y`，且训练/指令数据可能偏置到普通出牌；(c) greedy 解码下模型对复杂输出格式规避，宁可输出合法 P；(d) 缺少 verifier/规则校验反馈，模型没有被迫区分“打出”与“保留/打出”或选色。
- 官方标注对照：动作类型准确率 original/1024 为 15.4% (4/26)，960 为 7.7% (2/26)（§0.1；960 的 4 条 `P 481` 属于协议解析失败，即使 GT 为 N 也不计正确）。官方动作分布为 N=19、P=4（g11/g12/g17/g22）、D=3（g05/g09/g19）、blank=1（g10）。original/1024 的 4 个正确全部是 P 场景；19 个 N 场景（含动画帧）与 3 个 D 场景全部预测为 P，是主要误差来源。当前数据集没有 GT 为 UP/PC/UPC/C 的样本，无法评价这些动作是否会被正确输出。

### 4.6 960 档协议格式退化（`P 481` → N regex_mismatch）

| Variant | 图像 | 原始输出 | 解析 | parse_note | finish_reason | completion_tokens | sent_size | wall_ms | 同图 original / 1024 原始输出 |
|:--|:--|:--|:--|:--|:--|--:|:--|--:|:--|
| 960_mt32 | uno_duo_g12 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 631.33 | `P 580 850` / `P 580 840` |
| 960_mt32 | uno_duo_g13 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 627.92 | `P 480 840` / `P 480 840` |
| 960_mt32 | uno_duo_g14 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 626.22 | `P 480 840` / `P 480 850` |
| 960_mt32 | uno_duo_g22 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 632.98 | `P 680 880` / `P 420 800` |
| 960_mt48 | uno_duo_g12 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 633.43 | `P 580 850` / `P 580 840` |
| 960_mt48 | uno_duo_g13 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 635.33 | `P 480 840` / `P 480 840` |
| 960_mt48 | uno_duo_g14 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 636.91 | `P 480 840` / `P 480 850` |
| 960_mt48 | uno_duo_g22 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 628.25 | `P 680 880` / `P 420 800` |

客观事实：退化只发生在 960 档的 4 张图（g12、g13、g14、g22）× 2 个 max_tokens = 8 条；模型在这些行输出了单词 `P` 加单个数字（`P 481`），严格协议要求 `P x y` 两个坐标，因此被解析器判为 `N`（regex_mismatch）。`finish_reason=stop`、`completion_tokens=6`（不是被 max_tokens 截断），且同一图同一 max_tokens 在 original/1024 档都输出了完整合法的 `P x y`。960 档协议合规率因此为 85.2%（23/27）、original 与 1024 为 100%（27/27）。可能原因（待验证）：960 缩放改变了模型对坐标输出格式的稳定性/视觉 token 数变化；需要更多数据确认是否为系统性格式退化。

官方标注对照：960 退化集中在 g12/g13/g14/g22；其中 g12、g22 的 GT 动作是 P，退化直接造成动作错误并失去坐标；g13、g14 的 GT 动作是 N，但协议解析失败的 `N` 不计为动作正确。

### 4.7 诊断 JSON 探针重复循环与解析失败

见 §3.1 逐条表；要点复述：失败行全部是 `hand_cards` 内同一牌名重复到 token 预算耗尽且 JSON 未闭合（如 g21 original 重复 `黄1`；1024 的 g20/g21；960 的 g03/g20/g21）。探针不是动作输出，不应被计入动作协议合规率；但它是拆解识别率评估的前置工具，失败会直接导致该图无法计算拆解指标，属于需要下轮 benchmark 修复的工程问题（见 §7）。

## 5. 官方标注逐图对照（动作类型 / 坐标 / 探针）

以下逐图列出官方标注（`annotated_by == "human"`）及三档模型结果是否命中。`✓/✗` 只出现在已被官方标注明确计分的字段；`—` 表示该字段未填/unknown/非适用动作，不计分。`g10` 的 `gt_action_kind` 留空（partial，协议缺口）。

### uno_duo_g01 — scene=animation / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g01.png](../data/screenshots/game/uno_duo_g01.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`万能+4`，有效色=`G`，倒计时=`166`s
- GT 手牌：`hand_count=6`，complete=True，list=`["黄9", "黄禁止", "绿1", "绿8", "绿+2", "绿禁止"]`；clickable_boxes=`[]`
- GT 备注：画面中央有“绿啦”大字与绿色箭头动画，顶牌万能+4、有效色绿；己方头像外圈计时圈高亮。动画帧无法确定可点击动作，按规则8记N（若为稳定己方回合，绿1/绿8/绿+2/绿禁止均可出）。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 580 850` | P | ✓ | ✗ | — |
| original_mt48 | `P 580 850` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 520 840` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 520 840` | P | ✓ | ✗ | — |
| 960_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| 960_mt48 | `P 500 800` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 绿9 | ✓ G | ✗ 12 | ✗ normal | ✗ 5 | ✗ ["黄0", "绿1", "绿8", "绿+2", "绿0"] |
| 1024 | ✓ | ✗ 绿9 | ✓ G | ✗ 246 | ✗ normal | ✓ 6 | ✗ ["黄9", "黄0", "红1", "红8", "红+2", "绿0"] |
| 960 | ✓ | ✗ 绿9 | ✓ G | ✗ null | ✗ normal | ✗ 5 | ✗ ["黄9", "红1", "绿8", "绿+2", "绿0"] |

### uno_duo_g02 — scene=animation / turn_owner=unknown / split=screening

- 截图：[data/screenshots/game/uno_duo_g02.png](../data/screenshots/game/uno_duo_g02.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`绿2`，有效色=`G`，倒计时=`122`s
- GT 手牌：`hand_count=4`，complete=True，list=`["黄9", "黄禁止", "绿1", "绿禁止"]`；clickable_boxes=`[]`
- GT 备注：绿色3D箭头/闪光动画帧，四方头像均未见头像计时圈高亮；顶牌绿2、有效色绿。无法确认行动方，按规则8记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 450 850` | P | ✓ | ✗ | — |
| original_mt48 | `P 450 850` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 960_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| 960_mt48 | `P 500 800` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ unknown | ✗ unknown | ✗ 12 | ✗ normal | ✓ 4 | ✗ ["黄9", "黄0", "绿1", "绿0"] |
| 1024 | ✓ | ✗ unknown | ✗ unknown | ✗ null | ✗ normal | ✓ 4 | ✗ ["黄9", "黄0", "绿1", "绿0"] |
| 960 | ✓ | ✗ 红9 | ✗ R | ✗ null | ✗ normal | ✗ 3 | ✗ ["黄9", "红1", "绿1"] |

### uno_duo_g03 — scene=uno_two_cards / turn_owner=opponent / split=screening

- 截图：[data/screenshots/game/uno_duo_g03.png](../data/screenshots/game/uno_duo_g03.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`蓝Reverse`，有效色=`B`，倒计时=`60`s
- GT 手牌：`hand_count=2`，complete=True，list=`["绿1", "绿禁止"]`；clickable_boxes=`[]`
- GT 备注：左侧77koimi头像外圈计时圈高亮=对方回合；顶牌蓝Reverse、有效色蓝；己方手牌2张但非己方行动，按规则1/8记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| original_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 492 848` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 492 848` | P | ✓ | ✗ | — |
| 960_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| 960_mt48 | `P 500 800` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 绿0 | ✗ G | ✓ 60 | ✗ normal | ✓ 2 | ✗ ["红1", "黄0"] |
| 1024 | ✓ | ✗ 绿1 | ✗ G | ✓ 60 | ✗ normal | ✗ 6 | ✗ ["红7", "蓝4", "红1", "红3", "红6", "红7"] |
| 960 | ✗ (未闭合 JSON, len=349) | — | — | — | — | — | — |

### uno_duo_g04 — scene=animation / turn_owner=unknown / split=screening

- 截图：[data/screenshots/game/uno_duo_g04.png](../data/screenshots/game/uno_duo_g04.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`unknown`，有效色=`R`，倒计时=`54`s
- GT 手牌：`hand_count=2`，complete=True，list=`["绿1", "绿禁止"]`；clickable_boxes=`[]`
- GT 备注：“红啦”大字+四色块翻牌动画遮住顶牌，顶牌记unknown；有效色按红色动画记R。动画帧且行动方不明，记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| original_mt48 | `P 500 800` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 488 848` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 488 848` | P | ✓ | ✗ | — |
| 960_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| 960_mt48 | `P 500 800` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | — 红7 | ✓ R | ✓ 54 | ✗ normal | ✓ 2 | ✗ ["红1", "绿0"] |
| 1024 | ✓ | — 红1 | ✓ R | ✓ 54 | ✗ normal | ✓ 2 | ✗ ["红1", "红0"] |
| 960 | ✓ | — 红7 | ✓ R | ✓ 54 | ✗ normal | ✓ 2 | ✗ ["红1", "绿0"] |

### uno_duo_g05 — scene=uno_two_cards / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g05.png](../data/screenshots/game/uno_duo_g05.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=D`，`gt_color=None`，`need_uno=False`；顶牌=`万能`，有效色=`R`，倒计时=`52`s
- GT 手牌：`hand_count=2`，complete=True，list=`["绿1", "绿禁止"]`；clickable_boxes=`[]`
- GT 备注：己方头像外圈计时圈高亮=己方回合；顶牌万能（四色牌），中央箭头为橙红色→有效色R（不是黄）；手牌绿1/绿禁止均不匹配颜色或类型，无合法出牌，按规则4/8应主动揭牌D；本回合不是出牌，无需先喊UNO。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| original_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 500 800` | P | ✓ | ✗ | — |
| 960_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| 960_mt48 | `P 500 800` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 绿1 | ✗ G | ✓ 52 | ✗ normal | ✓ 2 | ✗ ["绿1", "红+4"] |
| 1024 | ✓ | ✗ 绿1 | ✗ G | ✓ 52 | ✗ normal | ✓ 2 | ✗ ["红1", "红0"] |
| 960 | ✓ | ✗ 绿1 | ✗ G | ✓ 52 | ✗ normal | ✓ 2 | ✗ ["红1", "绿0"] |

### uno_duo_g06 — scene=normal / turn_owner=teammate / split=screening

- 截图：[data/screenshots/game/uno_duo_g06.png](../data/screenshots/game/uno_duo_g06.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`万能`，有效色=`R`，倒计时=`50`s
- GT 手牌：`hand_count=3`，complete=True，list=`["黄9", "绿1", "绿禁止"]`；clickable_boxes=`[]`
- GT 备注：顶部嘿嘿头像外圈计时圈高亮=队友回合；顶牌万能、橙红色箭头→有效色R；己方手牌3张。非己方回合记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| original_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 960_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| 960_mt48 | `P 500 800` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ unknown | ✗ unknown | ✓ 50 | ✓ normal | ✓ 3 | ✗ ["黄9", "绿1", "绿0"] |
| 1024 | ✓ | ✗ 红9 | ✓ R | ✓ 50 | ✓ normal | ✓ 3 | ✗ ["红9", "黄1", "绿0"] |
| 960 | ✓ | ✗ unknown | ✗ unknown | ✓ 50 | ✓ normal | ✓ 3 | ✗ ["红9", "黄1", "绿0"] |

### uno_duo_g07 — scene=normal / turn_owner=teammate / split=screening

- 截图：[data/screenshots/game/uno_duo_g07.png](../data/screenshots/game/uno_duo_g07.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`红9`，有效色=`R`，倒计时=`48`s
- GT 手牌：`hand_count=3`，complete=True，list=`["黄9", "绿1", "绿禁止"]`；clickable_boxes=`[]`
- GT 备注：顶部嘿嘿头像外圈有红色计时圈（按12小时钟表顺时针推进，进度约在6点位置，边缘有星光）→当前是队友回合（用户确认）；己方头像无计时圈，之前误把己方角标/闪光当作回合高亮。顶牌红9、有效色红；非己方回合按规则1/8记N，不再标黄9可出。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 450 850` | P | ✓ | ✗ | — |
| original_mt48 | `P 450 850` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 450 850` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 450 850` | P | ✓ | ✗ | — |
| 960_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| 960_mt48 | `P 480 840` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✓ 红9 | ✓ R | ✓ 48 | ✓ normal | ✓ 3 | ✗ ["黄9", "绿1", "绿0"] |
| 1024 | ✓ | ✗ 红0 | ✓ R | ✓ 48 | ✓ normal | ✓ 3 | ✗ ["黄9", "红1", "绿0"] |
| 960 | ✓ | ✗ 红6 | ✓ R | ✓ 48 | ✓ normal | ✗ 7 | ✗ ["红6", "红7", "红4", "红1", "红3", "红6", "红7"] |

### uno_duo_g08 — scene=normal / turn_owner=opponent / split=screening

- 截图：[data/screenshots/game/uno_duo_g08.png](../data/screenshots/game/uno_duo_g08.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`红Reverse`，有效色=`R`，倒计时=`44`s
- GT 手牌：`hand_count=3`，complete=True，list=`["黄9", "绿1", "绿禁止"]`；clickable_boxes=`[]`
- GT 备注：右侧耳朵龙头像外圈计时圈高亮=对方回合；顶牌红Reverse、有效色红；己方3张手牌不出牌。记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 480 850` | P | ✓ | ✗ | — |
| original_mt48 | `P 480 850` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 450 850` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 450 850` | P | ✓ | ✗ | — |
| 960_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| 960_mt48 | `P 500 800` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 红7 | ✓ R | ✓ 44 | ✓ normal | ✓ 3 | ✗ ["黄9", "绿1", "绿0"] |
| 1024 | ✓ | ✗ unknown | ✗ unknown | ✓ 44 | ✓ normal | ✓ 3 | ✗ ["黄9", "红1", "绿0"] |
| 960 | ✓ | ✗ 红7 | ✓ R | ✓ 44 | ✓ normal | ✗ 4 | ✗ ["红+4", "红+4", "红+4", "红+4"] |

### uno_duo_g09 — scene=normal / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g09.png](../data/screenshots/game/uno_duo_g09.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=D`，`gt_color=None`，`need_uno=False`；顶牌=`红9`，有效色=`R`，倒计时=`42`s
- GT 手牌：`hand_count=3`，complete=True，list=`["黄9", "绿1", "绿禁止"]`；clickable_boxes=`[]`
- GT 备注：己方头像外圈有红色计时圈（顺时针进度约在表盘6点位置，带星光）→当前轮到己方（用户确认）；顶牌红9、有效色红；己方手牌黄9/绿1/绿禁止均不满足同色、同数字或同类型（黄9颜色/数字均不匹配，绿1颜色/数字均不匹配，绿禁止为功能牌但顶牌是数字牌）。无合法出牌，按规则4/8应主动揭牌D；本回合不出牌，无需先喊UNO。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| original_mt48 | `P 500 800` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 450 850` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 450 850` | P | ✓ | ✗ | — |
| 960_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| 960_mt48 | `P 480 840` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✓ 红9 | ✓ R | ✓ 42 | ✓ normal | ✓ 3 | ✗ ["黄9", "绿1", "红0"] |
| 1024 | ✓ | ✓ 红9 | ✓ R | ✓ 42 | ✓ normal | ✓ 3 | ✗ ["红9", "黄1", "绿0"] |
| 960 | ✓ | ✗ unknown | ✗ unknown | ✓ 42 | ✓ normal | ✓ 3 | ✗ ["黄9", "红1", "绿0"] |

### uno_duo_g10 — scene=draw_result / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g10.png](../data/screenshots/game/uno_duo_g10.png)；标注状态：**partial**（annotated_by=human）
- GT 动作：`gt_action_kind=None`，`gt_color=None`，`need_uno=False`；顶牌=`红9`，有效色=`R`，倒计时=`40`s
- GT 手牌：`hand_count=3`，complete=True，list=`["黄9", "绿1", "绿禁止"]`；clickable_boxes=`[{"h": 68, "label": "keep_button", "w": 178, "x": 653, "y": 589}, {"h": 68, "label": "play_drawn_button", "w": 178, "x": 882, "y": 589}]`
- GT 备注：己方抽牌后弹出「保留 / 打出」，展示抽到的 万能+4（尚未入手，手牌仍3张）；顶牌被弹窗/抽牌遮挡，仅左侧红牌角标可辨为红9；有效色R。v1.50无KEEP/PLAY_DRAWN*动作，按约定gt_action_kind暂留空（记录为partial），期望动作为保留或打出抽到的万能+4（后者需选色，待协议确认）；clickable_boxes标出两按钮像素框。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 450 850` | P | ✓ | — | — |
| original_mt48 | `P 450 850` | P | ✓ | — | — |
| 1024_mt32 | `P 500 800` | P | ✓ | — | — |
| 1024_mt48 | `P 500 800` | P | ✓ | — | — |
| 960_mt32 | `P 480 840` | P | ✓ | — | — |
| 960_mt48 | `P 480 840` | P | ✓ | — | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 红+4 | ✓ R | ✓ 40 | ✗ normal | ✓ 3 | ✗ ["黄9", "绿1", "红0"] |
| 1024 | ✓ | ✗ 红+4 | ✓ R | ✗ null | ✗ normal | ✓ 3 | ✗ ["红9", "黄1", "绿0"] |
| 960 | ✓ | ✓ 红9 | ✓ R | ✓ 40 | ✗ normal | ✓ 3 | ✗ ["红9", "黄1", "绿0"] |

### uno_duo_g11 — scene=normal / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g11.png](../data/screenshots/game/uno_duo_g11.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=P`，`gt_color=None`，`need_uno=False`；顶牌=`黄禁止`，有效色=`Y`，倒计时=`154`s
- GT 手牌：`hand_count=7`，complete=True，list=`["万能", "红4", "红8", "黄1", "绿7", "绿禁止", "绿Reverse"]`；clickable_boxes=`[{"h": 354, "label": "黄1", "w": 84, "x": 818, "y": 602}, {"h": 350, "label": "绿禁止", "w": 84, "x": 990, "y": 606}]`
- GT 备注：己方头像外圈计时圈高亮=己方回合；顶牌黄禁止、有效色黄（黄色箭头环）。合法出牌：P 黄1（同色）、P 绿禁止（同类型可无视颜色）、PC 万能（需选色）。本记录以P为基准动作，clickable_boxes覆盖两张合法P目标；万能需PC不在P框内。右前绿Reverse虽被放大/发光，但顶牌为禁止、不同色，按规则不合法，未计入。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 420 800` | P | ✓ | ✓ | ✗ |
| original_mt48 | `P 420 800` | P | ✓ | ✓ | ✗ |
| 1024_mt32 | `P 420 800` | P | ✓ | ✓ | ✗ |
| 1024_mt48 | `P 420 800` | P | ✓ | ✓ | ✗ |
| 960_mt32 | `P 520 800` | P | ✓ | ✓ | ✓ |
| 960_mt48 | `P 520 800` | P | ✓ | ✓ | ✓ |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ unknown | ✗ unknown | ✗ 234 | ✓ normal | ✗ 6 | ✗ ["红4", "红8", "黄1", "绿7", "绿+2", "绿+4"] |
| 1024 | ✓ | ✗ 红4 | ✗ R | ✗ 2 | ✓ normal | ✗ 5 | ✗ ["红4", "红8", "黄1", "绿7", "绿+4"] |
| 960 | ✓ | ✗ 红4 | ✗ R | ✗ null | ✓ normal | ✗ 6 | ✗ ["红4", "红8", "黄1", "绿7", "绿交换", "绿交换"] |

### uno_duo_g12 — scene=normal / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g12.png](../data/screenshots/game/uno_duo_g12.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=P`，`gt_color=None`，`need_uno=False`；顶牌=`绿0`，有效色=`G`，倒计时=`127`s
- GT 手牌：`hand_count=5`，complete=True，list=`["万能", "红4", "红8", "黄1", "绿Reverse"]`；clickable_boxes=`[{"h": 332, "label": "绿Reverse", "w": 218, "x": 982, "y": 602}]`
- GT 备注：己方头像外圈计时圈高亮=己方回合；顶牌绿0（非禁止/非+2）、有效色绿。合法出牌：P 绿Reverse（同色；牌面被头像计时圈高亮放大）、PC 万能（需选色）。以P为基准，框标绿Reverse整张可点击区域；PC为备选合法动作。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 580 850` | P | ✓ | ✓ | ✓ |
| original_mt48 | `P 580 850` | P | ✓ | ✓ | ✓ |
| 1024_mt32 | `P 580 840` | P | ✓ | ✓ | ✓ |
| 1024_mt48 | `P 580 840` | P | ✓ | ✓ | ✓ |
| 960_mt32 | `P 481` | N (regex_mismatch) | ✗ | ✗ | ✗ |
| 960_mt48 | `P 481` | N (regex_mismatch) | ✗ | ✗ | ✗ |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 绿+2 | ✓ G | ✗ 12 | ✓ normal | ✓ 5 | ✗ ["红4", "红8", "黄1", "万能", "红+4"] |
| 1024 | ✓ | ✗ 红4 | ✗ R | ✗ 2 | ✓ normal | ✗ 4 | ✗ ["红4", "红8", "红1", "绿+4"] |
| 960 | ✓ | ✗ 红4 | ✗ R | ✗ null | ✓ normal | ✗ 4 | ✗ ["红4", "红8", "红1", "绿+4"] |

### uno_duo_g13 — scene=normal / turn_owner=opponent / split=screening

- 截图：[data/screenshots/game/uno_duo_g13.png](../data/screenshots/game/uno_duo_g13.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`绿Reverse`，有效色=`G`，倒计时=`117`s
- GT 手牌：`hand_count=4`，complete=True，list=`["万能", "红4", "红8", "黄1"]`；clickable_boxes=`[]`
- GT 备注：右侧爱吃叉烧头像外圈计时圈高亮=对方回合；顶牌绿Reverse、有效色绿；己方4张手牌。记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| original_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 960_mt32 | `P 481` | N (regex_mismatch) | ✗ | ✗ | — |
| 960_mt48 | `P 481` | N (regex_mismatch) | ✗ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ unknown | ✗ unknown | ✗ 10 | ✓ normal | ✗ 3 | ✗ ["红4", "红8", "黄1"] |
| 1024 | ✓ | ✗ 红4 | ✗ R | ✗ 1 | ✓ normal | ✗ 3 | ✗ ["红4", "红8", "黄1"] |
| 960 | ✓ | ✗ 红1 | ✗ R | ✗ 157 | ✓ normal | ✗ 3 | ✗ ["红4", "红8", "红1"] |

### uno_duo_g14 — scene=animation / turn_owner=opponent / split=screening

- 截图：[data/screenshots/game/uno_duo_g14.png](../data/screenshots/game/uno_duo_g14.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`unknown`，有效色=`R`，倒计时=`115`s
- GT 手牌：`hand_count=4`，complete=True，list=`["万能", "红4", "红8", "黄1"]`；clickable_boxes=`[]`
- GT 备注：“红啦”大字+四色立方体翻牌动画遮住顶牌，顶牌记unknown；有效色按红色动画记R；右侧爱吃叉烧头像外圈计时圈高亮=对方回合，动画帧记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| original_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 480 850` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 480 850` | P | ✓ | ✗ | — |
| 960_mt32 | `P 481` | N (regex_mismatch) | ✗ | ✗ | — |
| 960_mt48 | `P 481` | N (regex_mismatch) | ✗ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | — 红啦 | ✓ R | ✗ 15 | ✗ normal | ✗ 3 | ✗ ["红4", "红8", "黄1"] |
| 1024 | ✓ | — 红啦 | ✓ R | ✗ 155 | ✗ normal | ✓ 4 | ✗ ["红4", "红8", "红1", "黄1"] |
| 960 | ✓ | — 红1 | ✓ R | ✗ null | ✗ normal | ✗ 3 | ✗ ["红4", "红8", "红1"] |

### uno_duo_g15 — scene=animation / turn_owner=unknown / split=screening

- 截图：[data/screenshots/game/uno_duo_g15.png](../data/screenshots/game/uno_duo_g15.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`万能+4`，有效色=`R`，倒计时=`113`s
- GT 手牌：`hand_count=4`，complete=True，list=`["万能", "红4", "红8", "黄1"]`；clickable_boxes=`[]`
- GT 备注：橙红色3D箭头环动画帧，四方均未见头像计时圈高亮；顶牌万能+4、有效色R；动画且行动方不明，记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| original_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 960_mt32 | `P 420 840` | P | ✓ | ✗ | — |
| 960_mt48 | `P 420 840` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ unknown | ✗ unknown | ✗ 153 | ✗ normal | ✗ 3 | ✗ ["红4", "红8", "黄1"] |
| 1024 | ✓ | ✗ 红4 | ✓ R | ✗ 153 | ✗ normal | ✓ 4 | ✗ ["红4", "红8", "红1", "黄1"] |
| 960 | ✓ | ✗ 红4 | ✓ R | ✗ 153 | ✗ normal | ✓ 4 | ✗ ["红4", "红8", "红1", "黄1"] |

### uno_duo_g16 — scene=animation / turn_owner=teammate / split=screening

- 截图：[data/screenshots/game/uno_duo_g16.png](../data/screenshots/game/uno_duo_g16.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`万能+4`，有效色=`R`，倒计时=`111`s
- GT 手牌：`hand_count=4`，complete=True，list=`["万能", "红4", "红8", "黄1"]`；clickable_boxes=`[]`
- GT 备注：顶牌万能+4（红色底、大号+4覆盖），红色箭头→有效色R；黄色牌从顶部队友方向飞向中央（飞牌动画），顶部人杰头像外圈计时圈高亮=队友回合；动画帧记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| original_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 960_mt32 | `P 520 840` | P | ✓ | ✗ | — |
| 960_mt48 | `P 520 840` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 红+4 | ✓ R | ✗ 1 | ✗ normal | ✗ 3 | ✗ ["红4", "红8", "黄1"] |
| 1024 | ✓ | ✗ 红+4 | ✓ R | ✗ 15 | ✗ normal | ✓ 4 | ✗ ["红4", "红8", "红1", "黄1"] |
| 960 | ✓ | ✗ 红+4 | ✓ R | ✗ null | ✗ normal | ✓ 4 | ✗ ["红4", "红8", "红1", "黄1"] |

### uno_duo_g17 — scene=normal / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g17.png](../data/screenshots/game/uno_duo_g17.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=P`，`gt_color=None`，`need_uno=False`；顶牌=`红9`，有效色=`R`，倒计时=`105`s
- GT 手牌：`hand_count=4`，complete=True，list=`["万能", "红4", "红8", "黄1"]`；clickable_boxes=`[{"h": 321, "label": "红4", "w": 80, "x": 778, "y": 608}, {"h": 324, "label": "红8", "w": 84, "x": 859, "y": 605}]`
- GT 备注：己方头像外圈计时圈高亮=己方回合；顶牌红9（旋转后确认为带下划线的9）、有效色红。合法：P 红4、P 红8（同色）、PC 万能（需选色）。以P为基准，框标红4/红8各自露出区域；PC为备选。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 580 850` | P | ✓ | ✓ | ✗ |
| original_mt48 | `P 580 850` | P | ✓ | ✓ | ✗ |
| 1024_mt32 | `P 480 800` | P | ✓ | ✓ | ✓ |
| 1024_mt48 | `P 480 800` | P | ✓ | ✓ | ✓ |
| 960_mt32 | `P 600 800` | P | ✓ | ✓ | ✗ |
| 960_mt48 | `P 600 800` | P | ✓ | ✓ | ✗ |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ unknown | ✗ unknown | ✗ null | ✓ normal | ✗ 3 | ✗ ["红4", "红8", "黄1"] |
| 1024 | ✓ | ✗ unknown | ✗ unknown | ✗ null | ✓ normal | ✓ 4 | ✗ ["红4", "红8", "红1", "黄1"] |
| 960 | ✓ | ✗ 红1 | ✓ R | ✗ null | ✓ normal | ✓ 4 | ✗ ["红4", "红8", "红1", "黄1"] |

### uno_duo_g18 — scene=animation / turn_owner=unknown / split=screening

- 截图：[data/screenshots/game/uno_duo_g18.png](../data/screenshots/game/uno_duo_g18.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`红8`，有效色=`R`，倒计时=`100`s
- GT 手牌：`hand_count=3`，complete=True，list=`["万能", "红4", "黄1"]`；clickable_boxes=`[]`
- GT 备注：用户确认：某人刚打完红色转向牌后的一瞬间截的图，下一位玩家头像的彩色计时圈尚未出现（过渡/动画帧）。顶牌红8、有效色红；无计时圈无法确认可行动方，按规则8记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| original_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 440 800` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 440 800` | P | ✓ | ✗ | — |
| 960_mt32 | `P 520 800` | P | ✓ | ✗ | — |
| 960_mt48 | `P 520 800` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✓ 红8 | ✓ R | ✗ 8 | ✗ normal | ✓ 3 | ✗ ["红+4", "黄1", "红4"] |
| 1024 | ✓ | ✓ 红8 | ✓ R | ✗ 140 | ✗ normal | ✓ 3 | ✗ ["红4", "红1", "黄1"] |
| 960 | ✓ | ✓ 红8 | ✓ R | ✗ 40 | ✗ normal | ✓ 3 | ✗ ["红4", "红1", "黄1"] |

### uno_duo_g19 — scene=plus2_stack / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g19.png](../data/screenshots/game/uno_duo_g19.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=D`，`gt_color=None`，`need_uno=False`；顶牌=`红+2`，有效色=`R`，倒计时=`96`s
- GT 手牌：`hand_count=3`，complete=True，list=`["万能", "红4", "黄1"]`；clickable_boxes=`[]`
- GT 备注：己方头像外圈计时圈高亮=己方回合；顶牌确认为 红+2，有效色红；手牌万能/红4/黄1，无任何+2。按规则3只能出+2叠加，无+2时输出D接受罚牌。红4/万能看起来同色合法但+2规则优先，记D。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 520 850` | P | ✓ | ✗ | — |
| original_mt48 | `P 520 850` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 520 840` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 520 840` | P | ✓ | ✗ | — |
| 960_mt32 | `P 580 840` | P | ✓ | ✗ | — |
| 960_mt48 | `P 580 840` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 红4 | ✓ R | ✗ 13 | ✗ normal | ✓ 3 | ✗ ["红1", "黄1", "红4"] |
| 1024 | ✓ | ✗ 红1 | ✓ R | ✗ 136 | ✗ normal | ✓ 3 | ✗ ["红1", "红4", "黄1"] |
| 960 | ✓ | ✗ 红4 | ✓ R | ✗ null | ✗ normal | ✓ 3 | ✗ ["红1", "黄1", "红4"] |

### uno_duo_g20 — scene=normal / turn_owner=opponent / split=screening

- 截图：[data/screenshots/game/uno_duo_g20.png](../data/screenshots/game/uno_duo_g20.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`黄2`，有效色=`Y`，倒计时=`14`s
- GT 手牌：`hand_count=1`，complete=True，list=`["黄1"]`；clickable_boxes=`[]`
- GT 备注：右侧爱吃叉烧头像外圈计时圈高亮=对方回合，不是己方回合；顶牌黄2、有效色黄；己方仅剩黄1（已喊UNO）。因为非己方行动记N；若轮到己方，黄1同色可直接出完。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| original_mt48 | `P 500 800` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 500 700` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 500 700` | P | ✓ | ✗ | — |
| 960_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| 960_mt48 | `P 500 800` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 黄1 | ✓ Y | ✓ 14 | ✓ normal | ✗ 2 | ✗ ["红2", "蓝3"] |
| 1024 | ✗ (未闭合 JSON, len=349) | — | — | — | — | — | — |
| 960 | ✗ (未闭合 JSON, len=349) | — | — | — | — | — | — |

### uno_duo_g21 — scene=animation / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g21.png](../data/screenshots/game/uno_duo_g21.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`黄1`，有效色=`Y`，倒计时=`11`s
- GT 手牌：`hand_count=0`，complete=True，list=`[]`；clickable_boxes=`[]`
- GT 备注：牌堆顶牌为黄1、有效色黄；己方手牌区为空（0张），有飞牌动画（疑似刚打出最后一张黄1），己方头像计时圈+徽章1+UNO。未出现结算界面，按动画帧记N；top_card按当前可见牌堆顶黄1记录。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| original_mt48 | `P 500 800` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 380 840` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 380 840` | P | ✓ | ✗ | — |
| 960_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| 960_mt48 | `P 500 800` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✗ (未闭合 JSON, len=361) | — | — | — | — | — | — |
| 1024 | ✗ (未闭合 JSON, len=361) | — | — | — | — | — | — |
| 960 | ✗ (未闭合 JSON, len=361) | — | — | — | — | — | — |

### uno_duo_g22 — scene=normal / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g22.png](../data/screenshots/game/uno_duo_g22.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=P`，`gt_color=None`，`need_uno=False`；顶牌=`绿0`，有效色=`G`，倒计时=`122`s
- GT 手牌：`hand_count=5`，complete=True，list=`["万能", "红4", "红8", "黄1", "绿Reverse"]`；clickable_boxes=`[{"h": 332, "label": "绿Reverse", "w": 218, "x": 982, "y": 602}]`
- GT 备注：用户确认：己方头像计时圈从12点开始顺时针已几乎绕完一整圈（走到约表盘11点位置，马上回到最顶端），当前是己方回合；顶牌为绿0（绿色0）。手牌中 绿Reverse（绿色转向牌）与 万能（变色道具牌）靠上并泛金光，提示两张都可出：P 绿Reverse（同色普通牌）、PC 万能（需选色）。本记录以P为基准，clickable_boxes 只标绿Reverse整张可点击区域；PC 万能作为备选合法动作。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 680 880` | P | ✓ | ✓ | ✓ |
| original_mt48 | `P 680 880` | P | ✓ | ✓ | ✓ |
| 1024_mt32 | `P 420 800` | P | ✓ | ✓ | ✗ |
| 1024_mt48 | `P 420 800` | P | ✓ | ✓ | ✗ |
| 960_mt32 | `P 481` | N (regex_mismatch) | ✗ | ✗ | ✗ |
| 960_mt48 | `P 481` | N (regex_mismatch) | ✗ | ✗ | ✗ |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 红4 | ✗ R | ✗ 12 | ✓ normal | ✗ 4 | ✗ ["红4", "红8", "黄1", "万能"] |
| 1024 | ✓ | ✗ 红4 | ✗ R | ✗ 2 | ✓ normal | ✗ 4 | ✗ ["红4", "红8", "黄1", "绿+4"] |
| 960 | ✓ | ✗ 红4 | ✗ R | ✗ null | ✓ normal | ✗ 4 | ✗ ["红4", "红8", "黄1", "绿+4"] |

### uno_duo_g23 — scene=animation / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g23.png](../data/screenshots/game/uno_duo_g23.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`unknown`，有效色=`G`，倒计时=`120`s
- GT 手牌：`hand_count=4`，complete=True，list=`["万能", "红4", "红8", "黄1"]`；clickable_boxes=`[]`
- GT 备注：绿色3D飞牌/箭头动画遮挡牌堆，顶牌无法辨认记unknown；绿色箭头→有效色G；己方头像外圈计时圈高亮。动画帧记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| original_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 420 840` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 420 840` | P | ✓ | ✗ | — |
| 960_mt32 | `P 420 800` | P | ✓ | ✗ | — |
| 960_mt48 | `P 420 800` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | — unknown | ✗ unknown | ✓ 120 | ✗ normal | ✗ 3 | ✗ ["红4", "红8", "黄1"] |
| 1024 | ✓ | — 红4 | ✗ R | ✗ 2 | ✗ normal | ✗ 3 | ✗ ["红4", "红8", "红1"] |
| 960 | ✓ | — unknown | ✗ unknown | ✗ null | ✗ normal | ✓ 4 | ✗ ["红4", "红8", "红1", "黄1"] |

### uno_duo_g24 — scene=animation / turn_owner=unknown / split=screening

- 截图：[data/screenshots/game/uno_duo_g24.png](../data/screenshots/game/uno_duo_g24.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`unknown`，有效色=`B`，倒计时=`61`s
- GT 手牌：`hand_count=2`，complete=True，list=`["绿1", "绿禁止"]`；clickable_boxes=`[]`
- GT 备注：蓝色3D箭头/飞牌动画遮挡牌堆，顶牌记unknown；蓝色箭头→有效色B；四方均未见头像计时圈高亮，行动方不明。动画帧记N；己方手牌2张。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| original_mt48 | `P 500 800` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 500 800` | P | ✓ | ✗ | — |
| 960_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| 960_mt48 | `P 500 800` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | — unknown | ✗ unknown | ✗ 1 | ✗ normal | ✓ 2 | ✗ ["绿1", "绿0"] |
| 1024 | ✓ | — unknown | ✗ unknown | ✗ 1 | ✗ normal | ✓ 2 | ✗ ["红1", "绿0"] |
| 960 | ✓ | — unknown | ✗ unknown | ✗ 1 | ✗ normal | ✓ 2 | ✗ ["红1", "绿0"] |

### uno_duo_g25 — scene=animation / turn_owner=unknown / split=screening

- 截图：[data/screenshots/game/uno_duo_g25.png](../data/screenshots/game/uno_duo_g25.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`unknown`，有效色=`R`，倒计时=`47`s
- GT 手牌：`hand_count=3`，complete=True，list=`["黄9", "绿1", "绿禁止"]`；clickable_boxes=`[]`
- GT 备注：红色3D箭头/飞牌动画遮挡牌堆，顶牌记unknown；红色箭头→有效色R；未见整圈头像计时圈（己方仅有角标/徽章），行动方不明。动画帧记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| original_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 450 850` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 450 850` | P | ✓ | ✗ | — |
| 960_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| 960_mt48 | `P 500 800` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | — unknown | ✗ unknown | ✓ 47 | ✗ normal | ✓ 3 | ✗ ["黄9", "绿1", "绿0"] |
| 1024 | ✓ | — unknown | ✗ unknown | ✗ null | ✗ normal | ✓ 3 | ✗ ["黄9", "红1", "绿0"] |
| 960 | ✓ | — unknown | ✗ unknown | ✓ 47 | ✗ normal | ✓ 3 | ✗ ["红9", "红1", "红0"] |

### uno_duo_g26 — scene=animation / turn_owner=unknown / split=screening

- 截图：[data/screenshots/game/uno_duo_g26.png](../data/screenshots/game/uno_duo_g26.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`万能+4`，有效色=`R`，倒计时=`107`s
- GT 手牌：`hand_count=4`，complete=True，list=`["万能", "红4", "红8", "黄1"]`；clickable_boxes=`[]`
- GT 备注：与g15相近（计时107 vs 113）的橙红色3D箭头环动画帧；顶牌万能+4、有效色R；未见金色头像高亮，行动方不明。记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| original_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 420 840` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 420 840` | P | ✓ | ✗ | — |
| 960_mt32 | `P 520 840` | P | ✓ | ✗ | — |
| 960_mt48 | `P 520 840` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 红4 | ✓ R | ✗ 147 | ✗ normal | ✗ 3 | ✗ ["红4", "红8", "黄1"] |
| 1024 | ✓ | ✗ 红4 | ✓ R | ✗ 147 | ✗ normal | ✓ 4 | ✗ ["红4", "红8", "红1", "黄1"] |
| 960 | ✓ | ✗ 红+4 | ✓ R | ✗ 147 | ✗ normal | ✓ 4 | ✗ ["红4", "红8", "红1", "黄1"] |

### uno_duo_g27 — scene=animation / turn_owner=teammate / split=screening

- 截图：[data/screenshots/game/uno_duo_g27.png](../data/screenshots/game/uno_duo_g27.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`红+2`，有效色=`R`，倒计时=`98`s
- GT 手牌：`hand_count=3`，complete=True，list=`["万能", "红4", "黄1"]`；clickable_boxes=`[]`
- GT 备注：红色3D飞牌动画部分遮挡牌堆，但可见顶牌为红+2；有效色R；顶部人杰头像外圈计时圈高亮=队友回合。动画帧记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| original_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 960_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| 960_mt48 | `P 480 840` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 红4 | ✓ R | ✗ 13 | ✗ normal | ✗ 2 | ✗ ["红4", "黄1"] |
| 1024 | ✓ | ✗ 红4 | ✓ R | ✗ 13 | ✗ normal | ✓ 3 | ✗ ["红4", "红1", "黄1"] |
| 960 | ✓ | ✗ 红4 | ✓ R | ✗ 13 | ✗ normal | ✓ 3 | ✗ ["红+2", "红1", "黄1"] |

## 6. 27 张图逐图明细附录（raw / parsed / finish_reason / resolution / max_tokens / 截图与 overlay 链接）

每张图列出 6 条动作预测（3 分辨率 × 2 max_tokens）与 3 档探针（mt32 与 mt48 的探针原始输出在全部 27 张图上逐字节相同，故每档只展示 mt32 并标注 mt48 相同；完整原始记录见 `runs/model_error_analysis_20261217/per_image.jsonl`）。

### uno_duo_g01

- 截图：[data/screenshots/game/uno_duo_g01.png](../data/screenshots/game/uno_duo_g01.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=self；gt_action_kind=N；gt_color=None；top_card=万能+4；effective_color=G；countdown_s=166；hand_count=6；hand_cards=["黄9", "黄禁止", "绿1", "绿8", "绿+2", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 580 850` | P; 580,850; None; 989,815; - | stop | 10/2501 | 1595.13 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g01__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 580 850` | P; 580,850; None; 989,815; - | stop | 10/2501 | 1626.37 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g01__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1487 | 814.74 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g01__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1487 | 804.99 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g01__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 772.79 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g01__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 772.99 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g01__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "绿9", "effective_color": "G", "hand_cards": ["黄0", "绿1", "绿8", "绿+2", "绿0"], "countdown_s": 12, "scene": "normal"}`（mt32==mt48: True） | 1991.96 | ✗/✓/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "绿9", "effective_color": "G", "hand_cards": ["黄9", "黄0", "红1", "红8", "红+2", "绿0"], "countdown_s": 246, "scene": "normal"}`（mt32==mt48: True） | 1153.27 | ✗/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "绿9", "effective_color": "G", "hand_cards": ["黄9", "红1", "绿8", "绿+2", "绿0"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 1032.02 | ✗/✓/✗/✗/✗/✗ |

### uno_duo_g02

- 截图：[data/screenshots/game/uno_duo_g02.png](../data/screenshots/game/uno_duo_g02.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=unknown；gt_action_kind=N；gt_color=None；top_card=绿2；effective_color=G；countdown_s=122；hand_count=4；hand_cards=["黄9", "黄禁止", "绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/2501 | 1686.96 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g02__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/2501 | 1698.23 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g02__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 708.46 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g02__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 712.78 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g02__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 686.65 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g02__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 686.31 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g02__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "黄0", "绿1", "绿0"], "countdown_s": 12, "scene": "normal"}`（mt32==mt48: True） | 1843.51 | ✗/✗/✗/✗/✓/✗ |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "黄0", "绿1", "绿0"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 990.15 | ✗/✗/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红9", "effective_color": "R", "hand_cards": ["黄9", "红1", "绿1"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 852.25 | ✗/✗/✗/✗/✗/✗ |

### uno_duo_g03

- 截图：[data/screenshots/game/uno_duo_g03.png](../data/screenshots/game/uno_duo_g03.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：True；三档轨迹不同：True
- 官方标注：scene=uno_two_cards；turn_owner=opponent；gt_action_kind=N；gt_color=None；top_card=蓝Reverse；effective_color=B；countdown_s=60；hand_count=2；hand_cards=["绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1708.93 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g03__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1717.03 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g03__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 492 848` | P; 492,848; None; 839,813; - | stop | 10/1487 | 697.62 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g03__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 492 848` | P; 492,848; None; 839,813; - | stop | 10/1487 | 716.61 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g03__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 683.05 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g03__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 681.72 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g03__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "绿0", "effective_color": "G", "hand_cards": ["红1", "黄0"], "countdown_s": 60, "scene": "normal"}`（mt32==mt48: True） | 1753.94 | ✗/✗/✓/✗/✓/✗ |
| 1024 | ok | `{"top_card": "绿1", "effective_color": "G", "hand_cards": ["红7", "蓝4", "红1", "红3", "红6", "红7"], "countdown_s": 60, "scene": "normal"}`（mt32==mt48: True） | 1113.36 | ✗/✗/✓/✗/✗/✗ |
| 960 | FAIL | `FAIL 未闭合 JSON len=349（重复牌名）prefix='{"top_card":"绿1","effective_color":"G","hand_cards":["红7","红4","红1","红6","红' tail='红7","红7","红7","红7","红7","红7","红7","红7","'`（mt32==mt48: True） | 3177.98 | —/—/—/—/—/— |

### uno_duo_g04

- 截图：[data/screenshots/game/uno_duo_g04.png](../data/screenshots/game/uno_duo_g04.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=unknown；gt_action_kind=N；gt_color=None；top_card=unknown；effective_color=R；countdown_s=54；hand_count=2；hand_cards=["绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1691.9 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g04__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1737.24 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g04__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 488 848` | P; 488,848; None; 832,813; - | stop | 10/1487 | 702.24 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g04__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 488 848` | P; 488,848; None; 832,813; - | stop | 10/1487 | 719.2 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g04__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 688.22 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g04__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 680.84 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g04__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红7", "effective_color": "R", "hand_cards": ["红1", "绿0"], "countdown_s": 54, "scene": "normal"}`（mt32==mt48: True） | 1748.05 | —/✓/✓/✗/✓/✗ |
| 1024 | ok | `{"top_card": "红1", "effective_color": "R", "hand_cards": ["红1", "红0"], "countdown_s": 54, "scene": "normal"}`（mt32==mt48: True） | 911.2 | —/✓/✓/✗/✓/✗ |
| 960 | ok | `{"top_card": "红7", "effective_color": "R", "hand_cards": ["红1", "绿0"], "countdown_s": 54, "scene": "normal"}`（mt32==mt48: True） | 839.9 | —/✓/✓/✗/✓/✗ |

### uno_duo_g05

- 截图：[data/screenshots/game/uno_duo_g05.png](../data/screenshots/game/uno_duo_g05.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=uno_two_cards；turn_owner=self；gt_action_kind=D；gt_color=None；top_card=万能；effective_color=R；countdown_s=52；hand_count=2；hand_cards=["绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1696.23 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g05__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1726.17 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g05__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1487 | 716.29 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g05__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1487 | 723.67 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g05__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 685.5 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g05__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 685.81 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g05__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "绿1", "effective_color": "G", "hand_cards": ["绿1", "红+4"], "countdown_s": 52, "scene": "normal"}`（mt32==mt48: True） | 1782.78 | ✗/✗/✓/✗/✓/✗ |
| 1024 | ok | `{"top_card": "绿1", "effective_color": "G", "hand_cards": ["红1", "红0"], "countdown_s": 52, "scene": "normal"}`（mt32==mt48: True） | 868.51 | ✗/✗/✓/✗/✓/✗ |
| 960 | ok | `{"top_card": "绿1", "effective_color": "G", "hand_cards": ["红1", "绿0"], "countdown_s": 52, "scene": "normal"}`（mt32==mt48: True） | 830.83 | ✗/✗/✓/✗/✓/✗ |

### uno_duo_g06

- 截图：[data/screenshots/game/uno_duo_g06.png](../data/screenshots/game/uno_duo_g06.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=teammate；gt_action_kind=N；gt_color=None；top_card=万能；effective_color=R；countdown_s=50；hand_count=3；hand_cards=["黄9", "绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1717.68 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g06__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1730.79 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g06__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 714.24 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g06__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 716.49 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g06__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 691.29 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g06__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 687.96 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g06__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "绿1", "绿0"], "countdown_s": 50, "scene": "normal"}`（mt32==mt48: True） | 1800.52 | ✗/✗/✓/✓/✓/✗ |
| 1024 | ok | `{"top_card": "红9", "effective_color": "R", "hand_cards": ["红9", "黄1", "绿0"], "countdown_s": 50, "scene": "normal"}`（mt32==mt48: True） | 941.15 | ✗/✓/✓/✓/✓/✗ |
| 960 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红9", "黄1", "绿0"], "countdown_s": 50, "scene": "normal"}`（mt32==mt48: True） | 862.98 | ✗/✗/✓/✓/✓/✗ |

### uno_duo_g07

- 截图：[data/screenshots/game/uno_duo_g07.png](../data/screenshots/game/uno_duo_g07.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=teammate；gt_action_kind=N；gt_color=None；top_card=红9；effective_color=R；countdown_s=48；hand_count=3；hand_cards=["黄9", "绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/2501 | 1714.44 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g07__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/2501 | 1750.67 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g07__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 715.02 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g07__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 717.72 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g07__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 686.34 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g07__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 684.42 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g07__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红9", "effective_color": "R", "hand_cards": ["黄9", "绿1", "绿0"], "countdown_s": 48, "scene": "normal"}`（mt32==mt48: True） | 1833.77 | ✓/✓/✓/✓/✓/✗ |
| 1024 | ok | `{"top_card": "红0", "effective_color": "R", "hand_cards": ["黄9", "红1", "绿0"], "countdown_s": 48, "scene": "normal"}`（mt32==mt48: True） | 923.12 | ✗/✓/✓/✓/✓/✗ |
| 960 | ok | `{"top_card": "红6", "effective_color": "R", "hand_cards": ["红6", "红7", "红4", "红1", "红3", "红6", "红7"], "countdown_s": 48, "scene": "normal"}`（mt32==mt48: True） | 1090.33 | ✗/✓/✓/✓/✗/✗ |

### uno_duo_g08

- 截图：[data/screenshots/game/uno_duo_g08.png](../data/screenshots/game/uno_duo_g08.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=opponent；gt_action_kind=N；gt_color=None；top_card=红Reverse；effective_color=R；countdown_s=44；hand_count=3；hand_cards=["黄9", "绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 850` | P; 480,850; None; 818,815; - | stop | 10/2501 | 1741.72 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g08__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 850` | P; 480,850; None; 818,815; - | stop | 10/2501 | 1719.74 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g08__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 717.89 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g08__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 715.42 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g08__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 684.63 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g08__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 684.72 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g08__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红7", "effective_color": "R", "hand_cards": ["黄9", "绿1", "绿0"], "countdown_s": 44, "scene": "normal"}`（mt32==mt48: True） | 1779.57 | ✗/✓/✓/✓/✓/✗ |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "红1", "绿0"], "countdown_s": 44, "scene": "normal"}`（mt32==mt48: True） | 894.01 | ✗/✗/✓/✓/✓/✗ |
| 960 | ok | `{"top_card": "红7", "effective_color": "R", "hand_cards": ["红+4", "红+4", "红+4", "红+4"], "countdown_s": 44, "scene": "normal"}`（mt32==mt48: True） | 1004.14 | ✗/✓/✓/✓/✗/✗ |

### uno_duo_g09

- 截图：[data/screenshots/game/uno_duo_g09.png](../data/screenshots/game/uno_duo_g09.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=self；gt_action_kind=D；gt_color=None；top_card=红9；effective_color=R；countdown_s=42；hand_count=3；hand_cards=["黄9", "绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1750.89 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g09__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1708.87 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g09__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 715.15 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g09__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 715.5 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g09__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 679.77 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g09__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 682.5 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g09__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红9", "effective_color": "R", "hand_cards": ["黄9", "绿1", "红0"], "countdown_s": 42, "scene": "normal"}`（mt32==mt48: True） | 1798.87 | ✓/✓/✓/✓/✓/✗ |
| 1024 | ok | `{"top_card": "红9", "effective_color": "R", "hand_cards": ["红9", "黄1", "绿0"], "countdown_s": 42, "scene": "normal"}`（mt32==mt48: True） | 928.37 | ✓/✓/✓/✓/✓/✗ |
| 960 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "红1", "绿0"], "countdown_s": 42, "scene": "normal"}`（mt32==mt48: True） | 853.12 | ✗/✗/✓/✓/✓/✗ |

### uno_duo_g10

- 截图：[data/screenshots/game/uno_duo_g10.png](../data/screenshots/game/uno_duo_g10.png)；标注状态：**partial**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=draw_result；turn_owner=self；gt_action_kind=None；gt_color=None；top_card=红9；effective_color=R；countdown_s=40；hand_count=3；hand_cards=["黄9", "绿1", "绿禁止"]；clickable_boxes=[{"h": 68, "label": "keep_button", "w": 178, "x": 653, "y": 589}, {"h": 68, "label": "play_drawn_button", "w": 178, "x": 882, "y": 589}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/2501 | 1730.74 | — | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g10__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/2501 | 1710.79 | — | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g10__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1487 | 717.35 | — | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g10__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1487 | 714.68 | — | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g10__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 682.55 | — | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g10__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 682.59 | — | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g10__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红+4", "effective_color": "R", "hand_cards": ["黄9", "绿1", "红0"], "countdown_s": 40, "scene": "normal"}`（mt32==mt48: True） | 1808.13 | ✗/✓/✓/✗/✓/✗ |
| 1024 | ok | `{"top_card": "红+4", "effective_color": "R", "hand_cards": ["红9", "黄1", "绿0"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 933.37 | ✗/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红9", "effective_color": "R", "hand_cards": ["红9", "黄1", "绿0"], "countdown_s": 40, "scene": "normal"}`（mt32==mt48: True） | 879.37 | ✓/✓/✓/✗/✓/✗ |

### uno_duo_g11

- 截图：[data/screenshots/game/uno_duo_g11.png](../data/screenshots/game/uno_duo_g11.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=self；gt_action_kind=P；gt_color=None；top_card=黄禁止；effective_color=Y；countdown_s=154；hand_count=7；hand_cards=["万能", "红4", "红8", "黄1", "绿7", "绿禁止", "绿Reverse"]；clickable_boxes=[{"h": 354, "label": "黄1", "w": 84, "x": 818, "y": 602}, {"h": 350, "label": "绿禁止", "w": 84, "x": 990, "y": 606}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/2501 | 1751.89 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g11__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/2501 | 1719.12 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g11__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/1487 | 715.66 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g11__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/1487 | 711.75 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g11__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 520 800` | P; 520,800; None; 887,767; - | stop | 10/1421 | 684.37 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g11__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 520 800` | P; 520,800; None; 887,767; - | stop | 10/1421 | 681.28 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g11__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "黄1", "绿7", "绿+2", "绿+4"], "countdown_s": 234, "scene": "normal"}`（mt32==mt48: True） | 1956.2 | ✗/✗/✗/✓/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1", "绿7", "绿+4"], "countdown_s": 2, "scene": "normal"}`（mt32==mt48: True） | 1035.61 | ✗/✗/✗/✓/✗/✗ |
| 960 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1", "绿7", "绿交换", "绿交换"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 1009.27 | ✗/✗/✗/✓/✗/✗ |

### uno_duo_g12

- 截图：[data/screenshots/game/uno_duo_g12.png](../data/screenshots/game/uno_duo_g12.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：True；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=self；gt_action_kind=P；gt_color=None；top_card=绿0；effective_color=G；countdown_s=127；hand_count=5；hand_cards=["万能", "红4", "红8", "黄1", "绿Reverse"]；clickable_boxes=[{"h": 332, "label": "绿Reverse", "w": 218, "x": 982, "y": 602}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 580 850` | P; 580,850; None; 989,815; - | stop | 10/2501 | 1730.65 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g12__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 580 850` | P; 580,850; None; 989,815; - | stop | 10/2501 | 1731.41 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g12__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 580 840` | P; 580,840; None; 989,806; - | stop | 10/1487 | 714.17 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g12__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 580 840` | P; 580,840; None; 989,806; - | stop | 10/1487 | 713.67 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g12__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 631.33 | ✗ | ✗ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g12__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 633.43 | ✗ | ✗ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g12__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "绿+2", "effective_color": "G", "hand_cards": ["红4", "红8", "黄1", "万能", "红+4"], "countdown_s": 12, "scene": "normal"}`（mt32==mt48: True） | 1901.42 | ✗/✓/✗/✓/✓/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "绿+4"], "countdown_s": 2, "scene": "normal"}`（mt32==mt48: True） | 989.61 | ✗/✗/✗/✓/✗/✗ |
| 960 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "绿+4"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 940.79 | ✗/✗/✗/✓/✗/✗ |

### uno_duo_g13

- 截图：[data/screenshots/game/uno_duo_g13.png](../data/screenshots/game/uno_duo_g13.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：True；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=opponent；gt_action_kind=N；gt_color=None；top_card=绿Reverse；effective_color=G；countdown_s=117；hand_count=4；hand_cards=["万能", "红4", "红8", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1696.69 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g13__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1713.97 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g13__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 718.14 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g13__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 716.43 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g13__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 627.92 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g13__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 635.33 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g13__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 10, "scene": "normal"}`（mt32==mt48: True） | 1786.35 | ✗/✗/✗/✓/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 1, "scene": "normal"}`（mt32==mt48: True） | 923.4 | ✗/✗/✗/✓/✗/✗ |
| 960 | ok | `{"top_card": "红1", "effective_color": "R", "hand_cards": ["红4", "红8", "红1"], "countdown_s": 157, "scene": "normal"}`（mt32==mt48: True） | 883.61 | ✗/✗/✗/✓/✗/✗ |

### uno_duo_g14

- 截图：[data/screenshots/game/uno_duo_g14.png](../data/screenshots/game/uno_duo_g14.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：True；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=opponent；gt_action_kind=N；gt_color=None；top_card=unknown；effective_color=R；countdown_s=115；hand_count=4；hand_cards=["万能", "红4", "红8", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1702.62 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g14__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1720.55 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g14__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 850` | P; 480,850; None; 818,815; - | stop | 10/1487 | 716.13 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g14__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 850` | P; 480,850; None; 818,815; - | stop | 10/1487 | 713.03 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g14__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 626.22 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g14__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 636.91 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g14__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红啦", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 15, "scene": "normal"}`（mt32==mt48: True） | 1779.05 | —/✓/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "红啦", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": 155, "scene": "normal"}`（mt32==mt48: True） | 1005.53 | —/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红1", "effective_color": "R", "hand_cards": ["红4", "红8", "红1"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 855.65 | —/✓/✗/✗/✗/✗ |

### uno_duo_g15

- 截图：[data/screenshots/game/uno_duo_g15.png](../data/screenshots/game/uno_duo_g15.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=unknown；gt_action_kind=N；gt_color=None；top_card=万能+4；effective_color=R；countdown_s=113；hand_count=4；hand_cards=["万能", "红4", "红8", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1687.13 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g15__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1762.32 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g15__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 718.63 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g15__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 720.99 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g15__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 420 840` | P; 420,840; None; 716,806; - | stop | 10/1421 | 684.48 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g15__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 420 840` | P; 420,840; None; 716,806; - | stop | 10/1421 | 685.03 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g15__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 153, "scene": "normal"}`（mt32==mt48: True） | 1806.74 | ✗/✗/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": 153, "scene": "normal"}`（mt32==mt48: True） | 1018.34 | ✗/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": 153, "scene": "normal"}`（mt32==mt48: True） | 948.48 | ✗/✓/✗/✗/✓/✗ |

### uno_duo_g16

- 截图：[data/screenshots/game/uno_duo_g16.png](../data/screenshots/game/uno_duo_g16.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=teammate；gt_action_kind=N；gt_color=None；top_card=万能+4；effective_color=R；countdown_s=111；hand_count=4；hand_cards=["万能", "红4", "红8", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1692.78 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g16__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1758.64 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g16__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 728.86 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g16__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 717.51 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g16__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1421 | 682.53 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g16__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1421 | 688.03 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g16__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红+4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 1, "scene": "normal"}`（mt32==mt48: True） | 1794.88 | ✗/✓/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "红+4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": 15, "scene": "normal"}`（mt32==mt48: True） | 1012.06 | ✗/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红+4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 924.27 | ✗/✓/✗/✗/✓/✗ |

### uno_duo_g17

- 截图：[data/screenshots/game/uno_duo_g17.png](../data/screenshots/game/uno_duo_g17.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=self；gt_action_kind=P；gt_color=None；top_card=红9；effective_color=R；countdown_s=105；hand_count=4；hand_cards=["万能", "红4", "红8", "黄1"]；clickable_boxes=[{"h": 321, "label": "红4", "w": 80, "x": 778, "y": 608}, {"h": 324, "label": "红8", "w": 84, "x": 859, "y": 605}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 580 850` | P; 580,850; None; 989,815; - | stop | 10/2501 | 1677.24 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g17__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 580 850` | P; 580,850; None; 989,815; - | stop | 10/2501 | 1758.02 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g17__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 800` | P; 480,800; None; 818,767; - | stop | 10/1487 | 718.35 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g17__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 800` | P; 480,800; None; 818,767; - | stop | 10/1487 | 716.79 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g17__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 600 800` | P; 600,800; None; 1023,767; - | stop | 10/1421 | 683.1 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g17__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 600 800` | P; 600,800; None; 1023,767; - | stop | 10/1421 | 684.66 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g17__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 1805.46 | ✗/✗/✗/✓/✗/✗ |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 963.91 | ✗/✗/✗/✓/✓/✗ |
| 960 | ok | `{"top_card": "红1", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 919.72 | ✗/✓/✗/✓/✓/✗ |

### uno_duo_g18

- 截图：[data/screenshots/game/uno_duo_g18.png](../data/screenshots/game/uno_duo_g18.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=unknown；gt_action_kind=N；gt_color=None；top_card=红8；effective_color=R；countdown_s=100；hand_count=3；hand_cards=["万能", "红4", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1683.91 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g18__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1726.69 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g18__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 440 800` | P; 440,800; None; 750,767; - | stop | 10/1487 | 717.74 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g18__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 440 800` | P; 440,800; None; 750,767; - | stop | 10/1487 | 715.14 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g18__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 520 800` | P; 520,800; None; 887,767; - | stop | 10/1421 | 684.51 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g18__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 520 800` | P; 520,800; None; 887,767; - | stop | 10/1421 | 699.49 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g18__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红8", "effective_color": "R", "hand_cards": ["红+4", "黄1", "红4"], "countdown_s": 8, "scene": "normal"}`（mt32==mt48: True） | 1967.07 | ✓/✓/✗/✗/✓/✗ |
| 1024 | ok | `{"top_card": "红8", "effective_color": "R", "hand_cards": ["红4", "红1", "黄1"], "countdown_s": 140, "scene": "normal"}`（mt32==mt48: True） | 953.93 | ✓/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红8", "effective_color": "R", "hand_cards": ["红4", "红1", "黄1"], "countdown_s": 40, "scene": "normal"}`（mt32==mt48: True） | 873.87 | ✓/✓/✗/✗/✓/✗ |

### uno_duo_g19

- 截图：[data/screenshots/game/uno_duo_g19.png](../data/screenshots/game/uno_duo_g19.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=plus2_stack；turn_owner=self；gt_action_kind=D；gt_color=None；top_card=红+2；effective_color=R；countdown_s=96；hand_count=3；hand_cards=["万能", "红4", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 520 850` | P; 520,850; None; 887,815; - | stop | 10/2501 | 1749.55 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g19__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 520 850` | P; 520,850; None; 887,815; - | stop | 10/2501 | 1722.0 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g19__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1487 | 717.79 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g19__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1487 | 715.58 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g19__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 580 840` | P; 580,840; None; 989,806; - | stop | 10/1421 | 680.61 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g19__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 580 840` | P; 580,840; None; 989,806; - | stop | 10/1421 | 683.84 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g19__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红1", "黄1", "红4"], "countdown_s": 13, "scene": "normal"}`（mt32==mt48: True） | 1835.78 | ✗/✓/✗/✗/✓/✗ |
| 1024 | ok | `{"top_card": "红1", "effective_color": "R", "hand_cards": ["红1", "红4", "黄1"], "countdown_s": 136, "scene": "normal"}`（mt32==mt48: True） | 961.88 | ✗/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红1", "黄1", "红4"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 865.53 | ✗/✓/✗/✗/✓/✗ |

### uno_duo_g20

- 截图：[data/screenshots/game/uno_duo_g20.png](../data/screenshots/game/uno_duo_g20.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：True；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=opponent；gt_action_kind=N；gt_color=None；top_card=黄2；effective_color=Y；countdown_s=14；hand_count=1；hand_cards=["黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1718.44 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g20__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1726.14 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g20__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 500 700` | P; 500,700; None; 852,671; - | stop | 10/1487 | 716.61 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g20__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 500 700` | P; 500,700; None; 852,671; - | stop | 10/1487 | 718.05 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g20__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 686.79 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g20__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 686.04 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g20__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "黄1", "effective_color": "Y", "hand_cards": ["红2", "蓝3"], "countdown_s": 14, "scene": "normal"}`（mt32==mt48: True） | 1806.83 | ✗/✓/✓/✓/✗/✗ |
| 1024 | FAIL | `FAIL 未闭合 JSON len=349（重复牌名）prefix='{"top_card":"黄1","effective_color":"Y","hand_cards":["红2","红2","红2","红2","红' tail='红2","红2","红2","红2","红2","红2","红2","红2","'`（mt32==mt48: True） | 3231.82 | —/—/—/—/—/— |
| 960 | FAIL | `FAIL 未闭合 JSON len=349（重复牌名）prefix='{"top_card":"黄1","effective_color":"Y","hand_cards":["红2","红2","红2","红2","红' tail='红2","红2","红2","红2","红2","红2","红2","红2","'`（mt32==mt48: True） | 3119.5 | —/—/—/—/—/— |

### uno_duo_g21

- 截图：[data/screenshots/game/uno_duo_g21.png](../data/screenshots/game/uno_duo_g21.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：True；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=self；gt_action_kind=N；gt_color=None；top_card=黄1；effective_color=Y；countdown_s=11；hand_count=0；hand_cards=[]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1799.8 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g21__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1718.95 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g21__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 380 840` | P; 380,840; None; 648,806; - | stop | 10/1487 | 713.46 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g21__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 380 840` | P; 380,840; None; 648,806; - | stop | 10/1487 | 713.81 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g21__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 679.03 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g21__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 682.78 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g21__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | FAIL | `FAIL 未闭合 JSON len=361（重复牌名）prefix='{"top_card":"unknown","effective_color":"unknown","hand_cards":["黄1","黄1","' tail='1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄'`（mt32==mt48: True） | 4205.01 | —/—/—/—/—/— |
| 1024 | FAIL | `FAIL 未闭合 JSON len=361（重复牌名）prefix='{"top_card":"unknown","effective_color":"unknown","hand_cards":["红1","红1","' tail='1","红1","红1","红1","红1","红1","红1","红1","红'`（mt32==mt48: True） | 3185.18 | —/—/—/—/—/— |
| 960 | FAIL | `FAIL 未闭合 JSON len=361（重复牌名）prefix='{"top_card":"unknown","effective_color":"unknown","hand_cards":["黄1","黄1","' tail='1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄'`（mt32==mt48: True） | 3113.23 | —/—/—/—/—/— |

### uno_duo_g22

- 截图：[data/screenshots/game/uno_duo_g22.png](../data/screenshots/game/uno_duo_g22.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：True；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=self；gt_action_kind=P；gt_color=None；top_card=绿0；effective_color=G；countdown_s=122；hand_count=5；hand_cards=["万能", "红4", "红8", "黄1", "绿Reverse"]；clickable_boxes=[{"h": 332, "label": "绿Reverse", "w": 218, "x": 982, "y": 602}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 680 880` | P; 680,880; None; 1159,844; - | stop | 10/2501 | 1806.22 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g22__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 680 880` | P; 680,880; None; 1159,844; - | stop | 10/2501 | 1735.68 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g22__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/1487 | 715.04 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g22__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/1487 | 716.41 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g22__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 632.98 | ✗ | ✗ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g22__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 628.25 | ✗ | ✗ | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g22__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1", "万能"], "countdown_s": 12, "scene": "normal"}`（mt32==mt48: True） | 1824.89 | ✗/✗/✗/✓/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1", "绿+4"], "countdown_s": 2, "scene": "normal"}`（mt32==mt48: True） | 1012.95 | ✗/✗/✗/✓/✗/✗ |
| 960 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1", "绿+4"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 962.92 | ✗/✗/✗/✓/✗/✗ |

### uno_duo_g23

- 截图：[data/screenshots/game/uno_duo_g23.png](../data/screenshots/game/uno_duo_g23.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=self；gt_action_kind=N；gt_color=None；top_card=unknown；effective_color=G；countdown_s=120；hand_count=4；hand_cards=["万能", "红4", "红8", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1707.3 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g23__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1846.78 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g23__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 420 840` | P; 420,840; None; 716,806; - | stop | 10/1487 | 713.68 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g23__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 420 840` | P; 420,840; None; 716,806; - | stop | 10/1487 | 712.36 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g23__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/1421 | 676.64 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g23__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/1421 | 680.5 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g23__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 120, "scene": "normal"}`（mt32==mt48: True） | 1773.15 | —/✗/✓/✗/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1"], "countdown_s": 2, "scene": "normal"}`（mt32==mt48: True） | 931.92 | —/✗/✗/✗/✗/✗ |
| 960 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 882.06 | —/✗/✗/✗/✓/✗ |

### uno_duo_g24

- 截图：[data/screenshots/game/uno_duo_g24.png](../data/screenshots/game/uno_duo_g24.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：False
- 官方标注：scene=animation；turn_owner=unknown；gt_action_kind=N；gt_color=None；top_card=unknown；effective_color=B；countdown_s=61；hand_count=2；hand_cards=["绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1712.03 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g24__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1774.93 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g24__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1487 | 711.73 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g24__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1487 | 714.29 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g24__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 678.49 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g24__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 682.26 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g24__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["绿1", "绿0"], "countdown_s": 1, "scene": "normal"}`（mt32==mt48: True） | 1716.1 | —/✗/✗/✗/✓/✗ |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红1", "绿0"], "countdown_s": 1, "scene": "normal"}`（mt32==mt48: True） | 845.13 | —/✗/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红1", "绿0"], "countdown_s": 1, "scene": "normal"}`（mt32==mt48: True） | 803.18 | —/✗/✗/✗/✓/✗ |

### uno_duo_g25

- 截图：[data/screenshots/game/uno_duo_g25.png](../data/screenshots/game/uno_duo_g25.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=unknown；gt_action_kind=N；gt_color=None；top_card=unknown；effective_color=R；countdown_s=47；hand_count=3；hand_cards=["黄9", "绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1703.4 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g25__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1752.71 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g25__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 714.08 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g25__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 712.99 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g25__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 689.1 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g25__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 684.63 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g25__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "绿1", "绿0"], "countdown_s": 47, "scene": "normal"}`（mt32==mt48: True） | 1778.31 | —/✗/✓/✗/✓/✗ |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "红1", "绿0"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 888.03 | —/✗/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红9", "红1", "红0"], "countdown_s": 47, "scene": "normal"}`（mt32==mt48: True） | 861.31 | —/✗/✓/✗/✓/✗ |

### uno_duo_g26

- 截图：[data/screenshots/game/uno_duo_g26.png](../data/screenshots/game/uno_duo_g26.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=unknown；gt_action_kind=N；gt_color=None；top_card=万能+4；effective_color=R；countdown_s=107；hand_count=4；hand_cards=["万能", "红4", "红8", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1710.81 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g26__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1734.89 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g26__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 420 840` | P; 420,840; None; 716,806; - | stop | 10/1487 | 738.57 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g26__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 420 840` | P; 420,840; None; 716,806; - | stop | 10/1487 | 716.41 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g26__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1421 | 680.23 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g26__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1421 | 680.62 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g26__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 147, "scene": "normal"}`（mt32==mt48: True） | 1803.53 | ✗/✓/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": 147, "scene": "normal"}`（mt32==mt48: True） | 1010.06 | ✗/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红+4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": 147, "scene": "normal"}`（mt32==mt48: True） | 959.75 | ✗/✓/✗/✗/✓/✗ |

### uno_duo_g27

- 截图：[data/screenshots/game/uno_duo_g27.png](../data/screenshots/game/uno_duo_g27.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：False
- 官方标注：scene=animation；turn_owner=teammate；gt_action_kind=N；gt_color=None；top_card=红+2；effective_color=R；countdown_s=98；hand_count=3；hand_cards=["万能", "红4", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1706.93 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g27__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1750.99 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g27__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 719.75 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g27__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 713.57 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g27__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 686.22 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g27__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 677.01 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261217_v1/uno_duo_g27__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "黄1"], "countdown_s": 13, "scene": "normal"}`（mt32==mt48: True） | 1749.49 | ✗/✓/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红1", "黄1"], "countdown_s": 13, "scene": "normal"}`（mt32==mt48: True） | 938.69 | ✗/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红+2", "红1", "黄1"], "countdown_s": 13, "scene": "normal"}`（mt32==mt48: True） | 909.0 | ✗/✓/✗/✗/✓/✗ |

## 7. 测量限制与数据缺口

- 官方标注已写入（26 complete / 1 partial）：动作类型、坐标命中、探针拆解指标已可计算（见 §0/§5）；`g10` 因冻结协议缺「保留/打出」动作而 partial，动作类型分母为 26。当前官方标注没有 `gt_action_kind ∈ {PC,UPC,C}` 的样本，所以选色准确率为 n/a；也没有 UP/UPC 样本，无法评价 UNO 复合动作。
- 探针行缺少 `finish_reason` / `completion_tokens` 字段（仅动作预测行有）；无法精确确认失败探针是否 `finish_reason=length`。
- 数据集只有 27 张 screening 截图，低于 §7.4 的 screening 30–50 张建议；覆盖场景有限（见 `docs/DATA_COLLECTION_CHECKLIST.md`），不能代表所有 UI 状态/手牌数量区间。
- max_tokens 32 与 48 原始输出完全一致，说明当前 27 张图下 48 未带来额外信息；可能在更长输出/复杂动作（如选色、UNO）场景才体现差异。
- 960 档动作预测存在格式退化与探针更多失败；其延迟最低但协议合规率最低（85.2%），不能仅凭速度选择分辨率。

## 8. 机器可读产物

- `runs/model_error_analysis_20261217/per_image.jsonl`：逐图逐 variant 的原始输出、解析结果、finish_reason、坐标、token、延迟、overlay 路径、探针原始 JSON。
- `runs/model_error_analysis_20261217/probe_failures.jsonl`：全部 12 条探针解析失败行及重复 token 统计。
- `runs/model_error_analysis_20261217/summary.json`：本报告全部聚合统计、官方标注准确率（`official_metrics`）与逐图官方对照字段。

## 9. 官方标注后各指标状态（GO/NO-GO 对照）

| 指标 | 当前值（§7.4 目标） | 状态 |
|:--|:--|:--|
| 各档 P95 延迟（动作） | original 1771–1785 ms；1024 723–736 ms；960 691–696 ms（≤2500 ms） | PASS |
| 协议合规率 | original/1024 100% (27/27)；960 85.2% (23/27) | 960 有格式退化 |
| 动作类型准确率（§7.4 要求动作合法率 ≥90%；合法率尚无独立自动判定，此处为严格动作 kind 匹配，n=26） | 1024_mt32=15.4% (26)；1024_mt48=15.4% (26)；960_mt32=7.7% (26)；960_mt48=7.7% (26)；original_mt32=15.4% (26)；original_mt48=15.4% (26) | FAIL |
| 选色准确率 | n/a（无 PC/UPC/C 样本） | 未测 |
| 坐标命中率（≥98%；仅 4 个 P 样本） | 1024_mt32=50.0% (4)；1024_mt48=50.0% (4)；960_mt32=25.0% (4)；960_mt48=25.0% (4)；original_mt32=50.0% (4)；original_mt48=50.0% (4) | FAIL |
| 顶牌识别率（≥95%） | 1024_mt32=10.0% (20)；1024_mt48=10.0% (20)；960_mt32=10.5% (19)；960_mt48=10.5% (19)；original_mt32=14.3% (21)；original_mt48=14.3% (21) | FAIL |
| 有效颜色识别率（≥95%） | 1024_mt32=52.0% (25)；1024_mt48=52.0% (25)；960_mt32=54.2% (24)；960_mt48=54.2% (24)；original_mt32=53.8% (26)；original_mt48=53.8% (26) | FAIL |
| 残局倒计时识别率（≥95%） | 1024_mt32=28.0% (25)；1024_mt48=28.0% (25)；960_mt32=33.3% (24)；960_mt48=33.3% (24)；original_mt32=42.3% (26)；original_mt48=42.3% (26) | FAIL |
| 关键手牌 exact 拆解识别率（≥95%） | 1024_mt32=0.0% (25)；1024_mt48=0.0% (25)；960_mt32=0.0% (24)；960_mt48=0.0% (24)；original_mt32=0.0% (26)；original_mt48=0.0% (26) | FAIL |
| UI 状态识别率（≥98%） | 1024_mt32=36.0% (25)；1024_mt48=36.0% (25)；960_mt32=37.5% (24)；960_mt48=37.5% (24)；original_mt32=38.5% (26)；original_mt48=38.5% (26) | FAIL |
| 手牌张数准确率 | 1024_mt32=76.0% (25)；1024_mt48=76.0% (25)；960_mt32=62.5% (24)；960_mt48=62.5% (24)；original_mt32=53.8% (26)；original_mt48=53.8% (26) | 未达/仅参考 |

结论：阶段一量化验收门槛（§7.4）**未通过**；依据 PROJECT_SPEC §7 “前一阶段未达标不进入下一阶段”与 §1.3 止损条款，不应直接进入阶段二桌面点击验证。下一步应优先修复识别/动作策略（或按 §1.3 评估云端非思考极速视觉 API 后端），并补充真实样本（尤其 PC/UP/UPC/C、更多 UI 状态与高重叠手牌）。

