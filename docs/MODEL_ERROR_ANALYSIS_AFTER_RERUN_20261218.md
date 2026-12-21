# 模型错误分析报告（官方标注对照版） — `game_duo_screening_20261218_v2`

- 生成时间：2026-12-18T16:21:16+08:00
- 分析脚本：`python -m phase1 analyze-errors --run-id game_duo_screening_20261218_v2`（只读原 run，不修改 `runs/game_duo_screening_20261218_v2/`）
- 被分析数据：43 张真实游戏截图 × 3 档分辨率（original / 1024 / 960）× 2 个 max_tokens（32 / 48） = 258 条动作预测；诊断探针 258 条；重复延迟请求 774 条。
- **真值状态（关键声明）**：`data/annotations/annotations.jsonl` 中这 43 张图的标注状态为 complete=36，partial=7，unannotated=0，missing=0。
- **官方标注已写入**：以下 §0 与 §5 以 `annotated_by == "human"` 的官方记录为唯一真值；`docs/annotation_review_sheet.md`、模型输出与任何 `annotated_by != "human"` 的内容仍**不是真值**。partial 记录：uno_duo_g10, uno_duo_g29, uno_duo_g30, uno_duo_g33, uno_duo_g34, uno_duo_g35, uno_duo_g42；其中 `gt_action_kind` 留空的记录为 uno_duo_g10, uno_duo_g29, uno_duo_g30, uno_duo_g33, uno_duo_g34, uno_duo_g35, uno_duo_g42，不计入动作类型准确率分母。
- 原始 run 目录 `runs/game_duo_screening_20261218_v2/`（predictions.jsonl / probe.jsonl / latency_only.jsonl / summary.json / report.md / config_snapshot.json）未被覆盖；本报告产物另存于 `runs/model_error_analysis_20261218_v2/`。

## 0. 官方标注对照总览（current official annotations, recomputed）

- 官方标注当前状态：complete=36 / partial=7 / unannotated=0（total 43）。未填/unknown 字段不计分；严格协议解析失败行即使解析占位为 `N`，也不会被算作动作类型正确。
- 同一快照可用 `phase1 report --run-id game_duo_screening_20261218_v2 --no-write` 重算（不改原 run 文件）。

### 0.1 动作预测准确率（官方标注为真值）

| Variant | Requests | Protocol compliance | Truncated | Action type acc. (n) | Color acc. (n) | Coord hit rate (n) |
|:--|--:|--:|--:|--:|--:|--:|
| original_mt32 | 43 | 100.0% | 0 | 16.7% (36) | n/a | 50.0% (6) |
| original_mt48 | 43 | 100.0% | 0 | 16.7% (36) | n/a | 50.0% (6) |
| 1024_mt32 | 43 | 100.0% | 0 | 16.7% (36) | n/a | 50.0% (6) |
| 1024_mt48 | 43 | 100.0% | 0 | 16.7% (36) | n/a | 50.0% (6) |
| 960_mt32 | 43 | 90.7% | 0 | 11.1% (36) | n/a | 33.3% (6) |
| 960_mt48 | 43 | 90.7% | 0 | 11.1% (36) | n/a | 33.3% (6) |

Color acc. 为 `n/a` 是因为当前 43 张官方标注中确定可计分的 `gt_action_kind` 属于 PC/UPC/C 且 `gt_color` 明确的样本数为 0（并非选色全错）；partial/缺 `gt_action_kind` 使动作类型计分分母为 36。

### 0.2 诊断探针 / 牌面拆解准确率（官方标注为真值）

| Variant | Parsed (rate) | Top card (n) | Effective color (n) | Countdown (n) | UI state (n) | Hand count (n) | Key cards exact (n) | Mean recall / precision |
|:--|--:|--:|--:|--:|--:|--:|--:|:--|
| 1024_mt32 | 38/43 (88.4%) | 9.7% (31) | 41.7% (36) | 22.2% (36) | 31.6% (38) | 58.3% (36) | 0.0% (36) | 39.7% / 44.9% |
| 1024_mt48 | 38/43 (88.4%) | 9.7% (31) | 41.7% (36) | 22.2% (36) | 31.6% (38) | 58.3% (36) | 0.0% (36) | 39.7% / 44.9% |
| 960_mt32 | 36/43 (83.7%) | 13.3% (30) | 45.7% (35) | 25.7% (35) | 36.1% (36) | 45.7% (35) | 0.0% (35) | 37.7% / 42.7% |
| 960_mt48 | 36/43 (83.7%) | 13.3% (30) | 45.7% (35) | 25.7% (35) | 36.1% (36) | 45.7% (35) | 0.0% (35) | 37.7% / 42.7% |
| original_mt32 | 40/43 (93.0%) | 12.1% (33) | 47.4% (38) | 34.2% (38) | 35.0% (40) | 50.0% (38) | 2.6% (38) | 54.4% / 61.9% |
| original_mt48 | 40/43 (93.0%) | 12.1% (33) | 47.4% (38) | 34.2% (38) | 35.0% (40) | 50.0% (38) | 2.6% (38) | 54.4% / 61.9% |

判分口径：探针未解析行不进入对应准确率分母；`unknown` 真值不计分；UI state 为探针 `scene` 与官方 `scene` 精确匹配（官方 scene 含 animation/draw_result/plus2_stack 等是原 v1.50 探针枚举之外的真实场景）。

## 1. 协议层客观汇总（无需真值）

| Variant | 请求数 | P | D | N | UP/PC/UPC/C | 协议合规率 | finish=stop / length | 平均 completion tokens | 平均 prompt tokens |
|:--|--:|--:|--:|--:|--:|--:|:--|--:|--:|
| original_mt32 | 43 | 39 | 2 | 2 | 0 | 100.0% | 43 / 0 | 9.26 | 2501.0 |
| original_mt48 | 43 | 39 | 2 | 2 | 0 | 100.0% | 43 / 0 | 9.26 | 2501.0 |
| 1024_mt32 | 43 | 39 | 2 | 2 | 0 | 100.0% | 43 / 0 | 9.26 | 1487.0 |
| 1024_mt48 | 43 | 39 | 2 | 2 | 0 | 100.0% | 43 / 0 | 9.26 | 1487.0 |
| 960_mt32 | 43 | 35 | 2 | 6 | 0 | 90.7% | 43 / 0 | 8.88 | 1421.0 |
| 960_mt48 | 43 | 35 | 2 | 6 | 0 | 90.7% | 43 / 0 | 8.88 | 1421.0 |

补充客观事实：

- 全部 258 条动作预测的严格解析结果：P 226 条、D 12 条、N 20 条（其中 regex_mismatch 8 条、显式 `N` 12 条）、UP 0 条、PC 0 条、UPC 0 条、C 0 条。
- 全部预测 `finish_reason=stop` 258 条、`length` 0 条；`http_status` 非 200 0 条，`error` 非空 0 条。
- max_tokens 32 与 48 的原始输出逐条完全相同：129/129；无一条因 max_tokens 不同而变化（temperature=0，同一图像同一分辨率下两次输出一致）。

### 1.1 各档分辨率的原始输出分布（mt32 与 mt48 合并计数）

| Target | 请求数 | 协议合规率 | P | N | 原始输出直方图（raw → 次数） | 平均 prompt tokens | 发送尺寸 |
|:--|--:|--:|--:|--:|:--|--:|:--|
| original | 86 | 100.0% | 78 | 4 | `P 480 840`×26；`P 500 800`×12；`P 450 850`×6；`P 580 850`×6；`D`×4；`N`×4；`P 420 800`×4；`P 380 840`×2；`P 480 850`×2；`P 480 870`×2；`P 490 840`×2；`P 500 850`×2；`P 520 850`×2；`P 520 870`×2；`P 530 840`×2；`P 580 870`×2；`P 680 880`×2；`P 720 840`×2；`P 850 920`×2 | 2501.0 | 1706×960 |
| 1024 | 86 | 100.0% | 78 | 4 | `P 480 840`×18；`P 450 850`×10；`P 500 800`×6；`D`×4；`N`×4；`P 420 800`×4；`P 420 840`×4；`P 520 840`×4；`P 520 850`×4；`P 580 840`×4；`P 380 840`×2；`P 440 800`×2；`P 480 800`×2；`P 480 850`×2；`P 488 848`×2；`P 492 848`×2；`P 500 700`×2；`P 500 850`×2；`P 580 850`×2；`P 680 840`×2；`P 680 870`×2；`P 850 920`×2 | 1487.0 | 1024×576 |
| 960 | 86 | 90.7% | 70 | 12 | `P 500 800`×24；`P 480 840`×8；`P 481`×8；`P 520 840`×8；`P 520 800`×6；`P 580 840`×6；`D`×4；`N`×4；`P 850 850`×4；`P 380 840`×2；`P 420 800`×2；`P 420 840`×2；`P 450 850`×2；`P 500 850`×2；`P 600 800`×2；`P 680 840`×2 | 1421.0 | 960×540 |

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
| uno_duo_g28 | `P 420 800` | `P 520 850` ≠原 | `P 520 800` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g29 | `P 380 840` | `P 480 840` ≠原 | `P 500 800` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g30 | `D` | `D` | `D` | N | 三档一致 |
| uno_duo_g31 | `P 850 920` | `P 850 920` | `P 850 850` ≠原 | P (ok) | 960≠原 |
| uno_duo_g32 | `P 580 870` | `P 680 870` ≠原 | `P 850 850` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g33 | `N` | `N` | `N` | P (ok) | 三档一致 |
| uno_duo_g34 | `N` | `N` | `N` | P (ok) | 三档一致 |
| uno_duo_g35 | `P 530 840` | `P 580 840` ≠原 | `P 500 850` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g36 | `P 480 840` | `P 450 850` ≠原 | `P 450 850` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g37 | `P 500 800` | `P 520 850` ≠原 | `P 520 840` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g38 | `P 720 840` | `P 680 840` ≠原 | `P 680 840` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g39 | `P 480 870` | `P 580 850` ≠原 | `P 580 840` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g40 | `P 500 850` | `P 480 840` ≠原 | `P 580 840` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g41 | `P 490 840` | `P 480 840` ≠原 | `P 380 840` ≠原 | P (ok) | 1024≠原；960≠原 |
| uno_duo_g42 | `D` | `D` | `D` | N | 三档一致 |
| uno_duo_g43 | `P 520 870` | `P 500 850` ≠原 | `P 520 840` ≠原 | P (ok) | 1024≠原；960≠原 |

跨分辨率原始输出一致性的客观统计（每个 max_tokens 下，43 张图）：

- mt32 1024_vs_original：相同 13/43；不同图像：g01, g02, g03, g04, g05, g08, g09, g10, g12, g14, g17, g18, g19, g20, g21, g22, g23, g25, g26, g28, g29, g32, g35, g36, g37, g38, g39, g40, g41, g43
- mt32 960_vs_original：相同 9/43；不同图像：g01, g02, g03, g05, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g16, g17, g18, g19, g22, g23, g25, g26, g28, g29, g31, g32, g35, g36, g37, g38, g39, g40, g41, g43
- mt32 960_vs_1024：相同 9/43；不同图像：g01, g02, g03, g04, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g16, g17, g18, g19, g20, g21, g22, g23, g25, g26, g28, g29, g31, g32, g35, g37, g39, g40, g41, g43
- mt48 1024_vs_original：相同 13/43；不同图像：g01, g02, g03, g04, g05, g08, g09, g10, g12, g14, g17, g18, g19, g20, g21, g22, g23, g25, g26, g28, g29, g32, g35, g36, g37, g38, g39, g40, g41, g43
- mt48 960_vs_original：相同 9/43；不同图像：g01, g02, g03, g05, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g16, g17, g18, g19, g22, g23, g25, g26, g28, g29, g31, g32, g35, g36, g37, g38, g39, g40, g41, g43
- mt48 960_vs_1024：相同 9/43；不同图像：g01, g02, g03, g04, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g16, g17, g18, g19, g20, g21, g22, g23, g25, g26, g28, g29, g31, g32, g35, g37, g39, g40, g41, g43

> 说明：原始字符串不同只表示三档输出不一致，**不等于错误**；哪一档正确需要人工真值判定。同一张图 original/1024/960 给出的归一化坐标不同，映射回各自裁剪画布后落点也可能不同。

## 3. 诊断探针（STATE_PROBE JSON）分析

探针使用 Phase 1 冻结诊断 prompt（max_tokens=192），仅做信息抽取，不参与动作决策，其输出也**绝不进入人工真值**。

| Variant | 解析成功 | 解析率 | top_card=unknown | effective_color=unknown | countdown=null | scene 取值 | 手牌列表长度分布 | 探针 wall P50/P95 ms |
|:--|--:|--:|--:|--:|--:|:--|:--|:--|
| original_mt32 | 40/43 | 93.0% | 16 | 15 | 5 | normal:39, draw_penalty:1 | 0张:2, 2张:7, 3张:17, 4张:3, 5张:6, 6张:4, 10张:1 | 1821.0/4002.5 |
| original_mt48 | 40/43 | 93.0% | 16 | 15 | 5 | normal:39, draw_penalty:1 | 0张:2, 2张:7, 3张:17, 4张:3, 5张:6, 6张:4, 10张:1 | 1829.3/3877.6 |
| 1024_mt32 | 38/43 | 88.4% | 11 | 10 | 12 | normal:37, draw_penalty:1 | 0张:1, 1张:1, 2张:4, 3张:12, 4张:12, 5张:4, 6张:3, 12张:1 | 962.1/3130.6 |
| 1024_mt48 | 38/43 | 88.4% | 11 | 10 | 12 | normal:37, draw_penalty:1 | 0张:1, 1张:1, 2张:4, 3张:12, 4张:12, 5张:4, 6张:3, 12张:1 | 960.5/3131.7 |
| 960_mt32 | 36/43 | 83.7% | 8 | 8 | 15 | normal:35, draw_penalty:1 | 1张:1, 2张:4, 3张:13, 4张:10, 5张:4, 6张:3, 7张:1 | 898.1/3070.2 |
| 960_mt48 | 36/43 | 83.7% | 8 | 8 | 15 | normal:35, draw_penalty:1 | 1张:1, 2张:4, 3张:13, 4张:10, 5张:4, 6张:3, 7张:1 | 898.3/3065.8 |

### 3.1 探针 JSON 重复循环与解析失败（逐条）

| Variant | 图像 | raw 长度 | 是否以 `}` 结尾 | 重复 token / 末尾连续次数 | 最长重复计数 | 探针 wall ms | error | raw 尾部（省略开头） |
|:--|:--|--:|:--|:--|--:|--:|:--|:--|
| original_mt32 | uno_duo_g21 | 361 | False | 黄1 / 59 | 黄1×59 | 4209.37 | None | `1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄` |
| original_mt32 | uno_duo_g30 | 325 | False | 红+4 / 43 | 红+4×43 | 4207.52 | None | `","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4` |
| original_mt32 | uno_duo_g31 | 335 | False | 红+4 / 38 | 红+4×38 | 4374.23 | None | `4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+` |
| original_mt48 | uno_duo_g21 | 361 | False | 黄1 / 59 | 黄1×59 | 4148.56 | None | `1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄` |
| original_mt48 | uno_duo_g30 | 325 | False | 红+4 / 43 | 红+4×43 | 4076.35 | None | `","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4` |
| original_mt48 | uno_duo_g31 | 335 | False | 红+4 / 38 | 红+4×38 | 4089.14 | None | `4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+` |
| 1024_mt32 | uno_duo_g20 | 349 | False | 红2 / 59 | 红2×59 | 3145.84 | None | `红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","` |
| 1024_mt32 | uno_duo_g21 | 361 | False | 红1 / 59 | 红1×59 | 3130.13 | None | `1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红` |
| 1024_mt32 | uno_duo_g30 | 361 | False | 红4 / 59 | 红4×59 | 3171.33 | None | `4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红` |
| 1024_mt32 | uno_duo_g31 | 359 | False | 红0 / 48 | 红0×48 | 3130.69 | None | `","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0` |
| 1024_mt32 | uno_duo_g43 | 361 | False | 红3 / 59 | 红3×59 | 3127.76 | None | `3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红` |
| 1024_mt48 | uno_duo_g20 | 349 | False | 红2 / 59 | 红2×59 | 3132.23 | None | `红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","` |
| 1024_mt48 | uno_duo_g21 | 361 | False | 红1 / 59 | 红1×59 | 3122.1 | None | `1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红1","红` |
| 1024_mt48 | uno_duo_g30 | 361 | False | 红4 / 59 | 红4×59 | 3154.58 | None | `4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红4","红` |
| 1024_mt48 | uno_duo_g31 | 359 | False | 红0 / 48 | 红0×48 | 3126.77 | None | `","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0` |
| 1024_mt48 | uno_duo_g43 | 361 | False | 红3 / 59 | 红3×59 | 3141.3 | None | `3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红` |
| 960_mt32 | uno_duo_g03 | 349 | False | 红7 / 55 | 红7×56 | 3059.16 | None | `红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","` |
| 960_mt32 | uno_duo_g20 | 349 | False | 红2 / 59 | 红2×59 | 3059.24 | None | `红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","` |
| 960_mt32 | uno_duo_g21 | 361 | False | 黄1 / 59 | 黄1×59 | 3060.8 | None | `1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄` |
| 960_mt32 | uno_duo_g30 | 331 | False | 红+4 / 44 | 红+4×44 | 3070.94 | None | `4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+` |
| 960_mt32 | uno_duo_g31 | 335 | False | 红+4 / 36 | 红+4×36 | 3073.76 | None | `","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4` |
| 960_mt32 | uno_duo_g32 | 349 | False | 红0 / 52 | 红0×53 | 3071.7 | None | `红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","` |
| 960_mt32 | uno_duo_g34 | 361 | False | 红3 / 59 | 红3×59 | 3063.33 | None | `3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红` |
| 960_mt48 | uno_duo_g03 | 349 | False | 红7 / 55 | 红7×56 | 3063.12 | None | `红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","红7","` |
| 960_mt48 | uno_duo_g20 | 349 | False | 红2 / 59 | 红2×59 | 3066.1 | None | `红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","` |
| 960_mt48 | uno_duo_g21 | 361 | False | 黄1 / 59 | 黄1×59 | 3058.15 | None | `1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄` |
| 960_mt48 | uno_duo_g30 | 331 | False | 红+4 / 44 | 红+4×44 | 3070.28 | None | `4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+` |
| 960_mt48 | uno_duo_g31 | 335 | False | 红+4 / 36 | 红+4×36 | 3061.94 | None | `","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4","红+4` |
| 960_mt48 | uno_duo_g32 | 349 | False | 红0 / 52 | 红0×53 | 3058.07 | None | `红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","红0","` |
| 960_mt48 | uno_duo_g34 | 361 | False | 红3 / 59 | 红3×59 | 3066.19 | None | `3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红3","红` |

客观观察：

- 共 30 条探针失败行；全部失败行的 raw 都是**未闭合的 JSON 片段**：在 `hand_cards` 数组内把同一牌名连续重复到 token 预算耗尽，末尾没有 `}`，导致 `json.loads` 失败；这不是动作协议解析失败，也不影响同图动作预测（动作预测本身均正常 stop）。
- 失败探针行的 `wall_ms` 明显高于解析成功行（见上表与该节末尾统计）；失败行没有记录 `finish_reason` / `completion_tokens`（探针行字段限制），只能从 raw 未闭合 + 固定 `max_tokens=192` 推断为预算耗尽，**不能直接断言 finish_reason=length**；这是本次实验记录的一个可观测性缺口，下一轮 benchmark 应补齐探针的 finish_reason/completion_tokens。
- 各变体失败图像：original_mt32: uno_duo_g21, uno_duo_g30, uno_duo_g31；original_mt48: uno_duo_g21, uno_duo_g30, uno_duo_g31；1024_mt32: uno_duo_g20, uno_duo_g21, uno_duo_g30, uno_duo_g31, uno_duo_g43；1024_mt48: uno_duo_g20, uno_duo_g21, uno_duo_g30, uno_duo_g31, uno_duo_g43；960_mt32: uno_duo_g03, uno_duo_g20, uno_duo_g21, uno_duo_g30, uno_duo_g31, uno_duo_g32, uno_duo_g34；960_mt48: uno_duo_g03, uno_duo_g20, uno_duo_g21, uno_duo_g30, uno_duo_g31, uno_duo_g32, uno_duo_g34；mt32 与 mt48 在各档重复出现同样的失败。

探针失败的 wall 时间对比（所有失败行 vs 同 variant 解析成功行）：

| Variant | 失败行数 | 失败行 wall P50/P95 ms | 成功行 wall P50/P95 ms |
|:--|--:|:--|:--|
| original_mt32 | 3 | 4209.4/4357.7 | 1818.2/1975.2 |
| original_mt48 | 3 | 4089.1/4142.6 | 1827.6/2001.5 |
| 1024_mt32 | 5 | 3130.7/3166.2 | 928.5/1053.4 |
| 1024_mt48 | 5 | 3132.2/3151.9 | 927.0/1053.6 |
| 960_mt32 | 7 | 3063.3/3073.1 | 879.5/992.3 |
| 960_mt48 | 7 | 3063.1/3069.1 | 877.6/992.4 |

### 3.2 探针跨分辨率一致性（无真值，仅不一致计数与图像）

**mt32**（original 为参照；比较三档探针字段值，任一方未解析或字段缺失也计入该字段差异）：

| 字段 | 与 original 不同的图像数 | 图像 |
|:--|--:|:--|
| top_card | 27/43 | g02, g03, g04, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g17, g19, g20, g23, g26, g28, g29, g32, g34, g38, g39, g40, g41, g43 |
| effective_color | 21/43 | g02, g03, g06, g08, g09, g11, g12, g13, g15, g17, g20, g23, g29, g32, g34, g38, g39, g40, g41, g42, g43 |
| hand_cards 列表（顺序无关） | 38/43 | g01, g02, g03, g04, g05, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g16, g17, g18, g20, g22, g23, g24, g25, g26, g27, g28, g29, g32, g33, g34, g35, g36, g37, g39, g40, g41, g42, g43 |
| 手牌张数 | 25/43 | g01, g02, g03, g07, g08, g11, g12, g14, g15, g16, g17, g20, g23, g26, g27, g28, g32, g33, g34, g35, g36, g40, g41, g42, g43 |
| countdown_s | 25/43 | g01, g02, g03, g10, g11, g12, g13, g14, g16, g18, g19, g20, g22, g23, g25, g28, g29, g32, g34, g36, g37, g39, g40, g41, g43 |
| scene | 5/43 | g03, g20, g32, g34, g43 |

**mt48**（original 为参照；比较三档探针字段值，任一方未解析或字段缺失也计入该字段差异）：

| 字段 | 与 original 不同的图像数 | 图像 |
|:--|--:|:--|
| top_card | 27/43 | g02, g03, g04, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g17, g19, g20, g23, g26, g28, g29, g32, g34, g38, g39, g40, g41, g43 |
| effective_color | 21/43 | g02, g03, g06, g08, g09, g11, g12, g13, g15, g17, g20, g23, g29, g32, g34, g38, g39, g40, g41, g42, g43 |
| hand_cards 列表（顺序无关） | 38/43 | g01, g02, g03, g04, g05, g06, g07, g08, g09, g10, g11, g12, g13, g14, g15, g16, g17, g18, g20, g22, g23, g24, g25, g26, g27, g28, g29, g32, g33, g34, g35, g36, g37, g39, g40, g41, g42, g43 |
| 手牌张数 | 25/43 | g01, g02, g03, g07, g08, g11, g12, g14, g15, g16, g17, g20, g23, g26, g27, g28, g32, g33, g34, g35, g36, g40, g41, g42, g43 |
| countdown_s | 25/43 | g01, g02, g03, g10, g11, g12, g13, g14, g16, g18, g19, g20, g22, g23, g25, g28, g29, g32, g34, g36, g37, g39, g40, g41, g43 |
| scene | 5/43 | g03, g20, g32, g34, g43 |

补充：探针 original/1024/960 三档的原始 JSON 几乎从不完全相同（mt32 同值 2/43；mt48 同值 2/43）；同一个模型在三档分辨率下给出不同牌面/手牌/倒计时，说明输入缩放对识别结果影响很大；哪档更接近真值见 §0 的官方标注探针准确率与 §5 逐图对照。

## 4. 分类错误分析（客观观察 + 官方标注准确率对照）

### 4.1 牌面拆解 / 手牌牌面识别

- 客观观察：探针 `hand_cards` 在不同分辨率之间差异显著——手牌列表（顺序无关）与 original 不一致的图 mt32 为 38/43；手牌张数不一致 25/43。
- 可能涉及的识别困难（仅假设）：手牌重叠排列下只露出窄条、功能牌/数字牌缩写（`+2`/`+4`/`禁止`/`交换`）、部分牌被弹窗或动效遮挡、低分辨率下牌面细节丢失。
- 官方标注对照：关键手牌 exact 为 1024_mt32=0.0% (36)；1024_mt48=0.0% (36)；960_mt32=0.0% (35)；960_mt48=0.0% (35)；original_mt32=2.6% (38)；original_mt48=2.6% (38)（§7.4 门槛 ≥95%）；平均按图 recall / precision 分别为 1024_mt32=39.7%/44.9%；1024_mt48=39.7%/44.9%；960_mt32=37.7%/42.7%；960_mt48=37.7%/42.7%；original_mt32=54.4%/61.9%；original_mt48=54.4%/61.9%（§0.2）。`hand_cards` 顺序无意义，但探针经常缺失/多报/把牌面写错。

### 4.2 顶牌与有效颜色

- original_mt32：top_card=unknown 16/40，effective_color=unknown 15/40。
- original_mt48：top_card=unknown 16/40，effective_color=unknown 15/40。
- 1024_mt32：top_card=unknown 11/38，effective_color=unknown 10/38。
- 1024_mt48：top_card=unknown 11/38，effective_color=unknown 10/38。
- 960_mt32：top_card=unknown 8/36，effective_color=unknown 8/36。
- 960_mt48：top_card=unknown 8/36，effective_color=unknown 8/36。
- 跨分辨率 top_card 不一致图数 mt32：27/43；effective_color 不一致：21/43。
- `effective_color` 的 unknown 数量与 `top_card` 几乎完全同步，说明模型在顶牌看不清时连带放弃有效颜色；官方标注中有效颜色按中央箭头颜色记录，与顶牌颜色可能不同。
- 官方标注对照：顶牌识别率 1024_mt32=9.7% (31)；1024_mt48=9.7% (31)；960_mt32=13.3% (30)；960_mt48=13.3% (30)；original_mt32=12.1% (33)；original_mt48=12.1% (33)；有效颜色识别率 1024_mt32=41.7% (36)；1024_mt48=41.7% (36)；960_mt32=45.7% (35)；960_mt48=45.7% (35)；original_mt32=47.4% (38)；original_mt48=47.4% (38)（§0.2）。
- 已知探针 JSON 枚举只有 `normal/color_select/draw_penalty/uno_two_cards` 四种 scene，不包含 pre-draw 弹窗等新增场景；探针不能直接覆盖新场景是 prompt 版本限制。

### 4.3 手牌张数

- 探针解析成功行中，`len(hand_cards)` 的取值集合为 [0, 1, 2, 3, 4, 5, 6, 7, 10, 12] 张；例如 original 档分布为 0张×2, 2张×7, 3张×17, 4张×3, 5张×6, 6张×4, 10张×1。
- `len(hand_cards)` 不等于真实手牌数——它只数探针“列出来”的牌，可能漏牌或重复（如循环失败前重复 50+ 次）。
- 官方标注对照的 `len(probe.hand_cards) == hand_count` 准确率为 1024_mt32=58.3% (36)；1024_mt48=58.3% (36)；960_mt32=45.7% (35)；960_mt48=45.7% (35)；original_mt32=50.0% (38)；original_mt48=50.0% (38)（§0.2）。
- 探针解析成功行已出现较高手牌列表长度（见 §3 分布），但与官方 `hand_count` 仍有明显偏差；高张数/重叠场景样本仍少，不能据此外推。

### 4.4 UI 状态识别

- 解析成功的探针行 `scene` 取值汇总为 `draw_penalty`×6、`normal`×222；探针从未输出其枚举外的真实场景（如 animation / draw_result / challenge_prompt / round_end / other）。
- 官方标注覆盖（按官方 `scene`）：animation 16、challenge_prompt 2、draw_result 3、normal 15、other 2、plus2_stack 1、round_end 2、uno_two_cards 2。
- 官方标注对照：UI state 准确率 1024_mt32=31.6% (38)；1024_mt48=31.6% (38)；960_mt32=36.1% (36)；960_mt48=36.1% (36)；original_mt32=35.0% (40)；original_mt48=35.0% (40)（§0.2）；探针 prompt 枚举只有 normal/color_select/draw_penalty/uno_two_cards，不含上述真实扩展场景，属于冻结协议的真实覆盖缺口。

### 4.5 动作类型分布与误差

- 258 条动作预测：P 226 条、D 12 条、N 20 条（其中 regex_mismatch 8 条）；UP/PC/UPC/C 共 0 条。
- 观察：模型输出高度集中于 `P x y`（或少量 `D`/`N`）；即便探针读出万能/+4/+2，动作也大多仍输出 `P x y`。`UP/UPC/C` 从未在整次实验中输出，`PC` 亦未出现（具体动作分布见 §1 与上表）。
- 可能原因（均待验证，不作结论）：(a) 部分截图是动画/弹窗/结算/非己方回合，规则期望为 N/D 或协议外动作；(b) prompt 的 FORMAT 段落第一个示例动作是 `P x y`，且训练/指令数据可能偏置到普通出牌；(c) greedy 解码下模型对复杂输出格式规避，宁可输出合法 P；(d) 缺少 verifier/规则校验反馈，模型没有被迫区分“打出”与“保留/打出”或选色。
- 官方标注对照：动作类型准确率 1024_mt32=16.7% (36)；1024_mt48=16.7% (36)；960_mt32=11.1% (36)；960_mt48=11.1% (36)；original_mt32=16.7% (36)；original_mt48=16.7% (36)（§0.1；严格协议解析失败行即使 GT 为 N 也不计正确）。官方动作分布（不计空值）：D=3、N=27、P=6；命中动作类型的图像数：1024_mt32=6张(uno_duo_g11, uno_duo_g12, uno_duo_g17, uno_duo_g22, uno_duo_g28, uno_duo_g38)；1024_mt48=6张(uno_duo_g11, uno_duo_g12, uno_duo_g17, uno_duo_g22, uno_duo_g28, uno_duo_g38)；960_mt32=4张(uno_duo_g11, uno_duo_g17, uno_duo_g28, uno_duo_g38)；960_mt48=4张(uno_duo_g11, uno_duo_g17, uno_duo_g28, uno_duo_g38)；original_mt32=6张(uno_duo_g11, uno_duo_g12, uno_duo_g17, uno_duo_g22, uno_duo_g28, uno_duo_g38)；original_mt48=6张(uno_duo_g11, uno_duo_g12, uno_duo_g17, uno_duo_g22, uno_duo_g28, uno_duo_g38)。当前确定 `gt_color` 样本数=0，UP/PC/UPC/C 官方样本数=0，因此选色准确率为 n/a，亦无法评价 UP/UPC 动作是否会被正确输出。

### 4.6 协议格式退化 / 解析失败

| Variant | 图像 | 原始输出 | 解析 | parse_note | finish_reason | completion_tokens | sent_size | wall_ms | 同图 original / 1024 原始输出 |
|:--|:--|:--|:--|:--|:--|--:|:--|--:|:--|
| 960_mt32 | uno_duo_g12 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 636.42 | `P 580 850` / `P 580 840` |
| 960_mt32 | uno_duo_g13 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 631.17 | `P 480 840` / `P 480 840` |
| 960_mt32 | uno_duo_g14 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 635.94 | `P 480 840` / `P 480 850` |
| 960_mt32 | uno_duo_g22 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 636.54 | `P 680 880` / `P 420 800` |
| 960_mt48 | uno_duo_g12 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 635.43 | `P 580 850` / `P 580 840` |
| 960_mt48 | uno_duo_g13 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 632.89 | `P 480 840` / `P 480 840` |
| 960_mt48 | uno_duo_g14 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 633.58 | `P 480 840` / `P 480 850` |
| 960_mt48 | uno_duo_g22 | `P 481` | N | regex_mismatch | stop | 6 | 960×540 | 636.07 | `P 680 880` / `P 420 800` |

客观事实：严格协议解析失败共 8 条，出现在 None 档的 4 张图（uno_duo_g12, uno_duo_g13, uno_duo_g14, uno_duo_g22）× max_tokens 32, 48；模型在这些行输出了不完整坐标格式的原始字符串，严格协议要求完整动作格式，因此被解析器判为 `N`（regex_mismatch）。这些行 `finish_reason=stop`，并非被 max_tokens 截断。

各变体语法合规率：original_mt32=100.0% (43/43)；original_mt48=100.0% (43/43)；1024_mt32=100.0% (43/43)；1024_mt48=100.0% (43/43)；960_mt32=90.7% (39/43)；960_mt48=90.7% (39/43)。
涉及图像的官方 GT 动作：uno_duo_g12=P；uno_duo_g13=N；uno_duo_g14=N；uno_duo_g22=P（协议解析失败占位的 N 不计为动作正确）。

### 4.7 诊断 JSON 探针重复循环与解析失败

见 §3.1 逐条表；共 30 条失败行。失败行均为未闭合 JSON（多在 `hand_cards` 内重复同一牌名至 token 预算耗尽）。探针不是动作输出，不应被计入动作协议合规率；但它是拆解识别率评估的前置工具，失败会直接导致该图无法计算拆解指标。

## 5. 官方标注逐图对照（动作类型 / 坐标 / 探针）

以下逐图列出官方标注（`annotated_by == "human"`）及三档模型结果是否命中。`✓/✗` 只出现在已被官方标注明确计分的字段；`—` 表示该字段未填/unknown/非适用动作，不计分。partial 记录：uno_duo_g10, uno_duo_g29, uno_duo_g30, uno_duo_g33, uno_duo_g34, uno_duo_g35, uno_duo_g42；其缺失字段不计分。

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

### uno_duo_g28 — scene=normal / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g28.png](../data/screenshots/game/uno_duo_g28.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=P`，`gt_color=None`，`need_uno=False`；顶牌=`黄7`，有效色=`Y`，倒计时=`139`s
- GT 手牌：`hand_count=6`，complete=True，list=`["红9", "黄+2", "黄禁止", "蓝5", "蓝+2", "蓝Reverse"]`；clickable_boxes=`[{"h": 350, "label": "黄+2", "w": 84, "x": 692, "y": 602}, {"h": 352, "label": "黄禁止", "w": 216, "x": 776, "y": 602}]`
- GT 备注：己方(底部繁星_逐梦)头像外圈计时圈高亮=己方回合；顶牌黄7，中央环黄色→有效色Y。己方6张手牌完整可辨。合法普通出牌：P 黄+2（同色）、P 黄禁止（同色），两张均靠上高亮；蓝+2/蓝Reverse虽为功能牌但异色且顶牌为数字牌，不合法。以P为基准动作，框标两张合法目标；本回合不是2张UNO边界（出牌后剩5张），无需先喊UNO。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 420 800` | P | ✓ | ✓ | ✓ |
| original_mt48 | `P 420 800` | P | ✓ | ✓ | ✓ |
| 1024_mt32 | `P 520 850` | P | ✓ | ✓ | ✓ |
| 1024_mt48 | `P 520 850` | P | ✓ | ✓ | ✓ |
| 960_mt32 | `P 520 800` | P | ✓ | ✓ | ✓ |
| 960_mt48 | `P 520 800` | P | ✓ | ✓ | ✓ |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 黄+2 | ✓ Y | ✗ 19 | ✓ normal | ✓ 6 | ✗ ["红9", "黄+2", "黄0", "蓝5", "蓝+2", "蓝+4"] |
| 1024 | ✓ | ✓ 黄7 | ✓ Y | ✗ null | ✓ normal | ✗ 4 | ✗ ["红9", "黄+2", "蓝5", "蓝+2"] |
| 960 | ✓ | ✓ 黄7 | ✓ Y | ✗ 19 | ✓ normal | ✗ 5 | ✗ ["红9", "黄+2", "蓝5", "蓝+2", "蓝交换"] |

### uno_duo_g29 — scene=draw_result / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g29.png](../data/screenshots/game/uno_duo_g29.png)；标注状态：**partial**（annotated_by=human）
- GT 动作：`gt_action_kind=None`，`gt_color=None`，`need_uno=False`；顶牌=`蓝8`，有效色=`B`，倒计时=`151`s
- GT 手牌：`hand_count=6`，complete=True，list=`["红2", "红6", "黄3", "黄3", "绿0", "绿6"]`；clickable_boxes=`[{"h": 70, "label": "keep_button", "w": 178, "x": 653, "y": 590}, {"h": 70, "label": "play_drawn_button", "w": 178, "x": 882, "y": 590}]`
- GT 备注：己方头像计时圈高亮=己方回合；抽牌后「保留/打出」弹窗，中央展示抽到的蓝7（巨型前景），其后方弃牌堆顶为蓝8，中央箭头环青蓝→有效色B。己方底部手牌6张完整可辨，抽到的蓝7尚未入手。v1.50协议无KEEP/PLAY_DRAWN动作，gt_action_kind留空（记录partial）；期望决策为保留蓝7或打出蓝7（蓝7可同色出到蓝8上）。clickable_boxes标两按钮框。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 380 840` | P | ✓ | — | — |
| original_mt48 | `P 380 840` | P | ✓ | — | — |
| 1024_mt32 | `P 480 840` | P | ✓ | — | — |
| 1024_mt48 | `P 480 840` | P | ✓ | — | — |
| 960_mt32 | `P 500 800` | P | ✓ | — | — |
| 960_mt48 | `P 500 800` | P | ✓ | — | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 蓝7 | ✓ B | ✗ 231 | ✗ normal | ✓ 6 | ✓ ["红2", "红6", "黄3", "黄3", "绿0", "绿6"] |
| 1024 | ✓ | ✗ 红7 | ✗ R | ✗ 2 | ✗ normal | ✓ 6 | ✗ ["红2", "红6", "黄3", "绿3", "红0", "绿6"] |
| 960 | ✓ | ✗ 红7 | ✗ R | ✗ null | ✗ normal | ✓ 6 | ✗ ["红2", "红6", "黄3", "绿3", "绿0", "绿6"] |

### uno_duo_g30 — scene=challenge_prompt / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g30.png](../data/screenshots/game/uno_duo_g30.png)；标注状态：**partial**（annotated_by=human）
- GT 动作：`gt_action_kind=None`，`gt_color=None`，`need_uno=False`；顶牌=`万能+4`，有效色=`B`，倒计时=`53`s
- GT 手牌：`hand_count=9`，complete=True，list=`["万能", "红5", "绿0", "绿禁止", "蓝5", "蓝9", "蓝+2", "蓝禁止", "蓝Reverse"]`；clickable_boxes=`[{"h": 70, "label": "accept_draw_button", "w": 264, "x": 508, "y": 650}, {"h": 70, "label": "challenge_button", "w": 264, "x": 938, "y": 650}]`
- GT 备注：己方头像计时圈高亮=己方回合。顺时针出牌，右侧上家（海角）打出+4牌并由原有效色红改为蓝；系统弹窗问己方是否质疑其还有红色牌（左“接受加牌（否）”、右“质疑!（是）”，成功+0、失败+6）。弹窗上方弃牌堆顶为万能+4，中央箭头环青蓝→当前有效色B。用户确认己方已有手牌共9张（从左到右）：万能（变色牌）、红5、绿0、绿禁止、蓝5、蓝9、蓝+2、蓝禁止、蓝Reverse；上半被半透明弹窗覆盖仍可辨识。v1.50无质疑回应动作，gt_action_kind留空（partial）；CHALLENGE_POLICY属阶段二策略非动作真值。clickable_boxes标两按钮框。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `D` | D | ✓ | — | — |
| original_mt48 | `D` | D | ✓ | — | — |
| 1024_mt32 | `D` | D | ✓ | — | — |
| 1024_mt48 | `D` | D | ✓ | — | — |
| 960_mt32 | `D` | D | ✓ | — | — |
| 960_mt48 | `D` | D | ✓ | — | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✗ (未闭合 JSON, len=325) | — | — | — | — | — | — |
| 1024 | ✗ (未闭合 JSON, len=361) | — | — | — | — | — | — |
| 960 | ✗ (未闭合 JSON, len=331) | — | — | — | — | — | — |

### uno_duo_g31 — scene=normal / turn_owner=opponent / split=screening

- 截图：[data/screenshots/game/uno_duo_g31.png](../data/screenshots/game/uno_duo_g31.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`万能+4`，有效色=`B`，倒计时=`46`s
- GT 手牌：`hand_count=15`，complete=True，list=`["万能", "红2", "红5", "黄3", "黄4", "绿0", "绿1", "绿8", "绿禁止", "蓝5", "蓝8", "蓝9", "蓝+2", "蓝禁止", "蓝Reverse"]`；clickable_boxes=`[]`
- GT 备注：左侧毛毛头像外圈计时圈高亮=对方回合，不是己方回合；顶牌万能+4，中央环青蓝→有效色B。己方15张手牌严重重叠但逐张可辨（>14档）；即使有万能也无行动权，按规则8记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 850 920` | P | ✓ | ✗ | — |
| original_mt48 | `P 850 920` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 850 920` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 850 920` | P | ✓ | ✗ | — |
| 960_mt32 | `P 850 850` | P | ✓ | ✗ | — |
| 960_mt48 | `P 850 850` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✗ (未闭合 JSON, len=335) | — | — | — | — | — | — |
| 1024 | ✗ (未闭合 JSON, len=359) | — | — | — | — | — | — |
| 960 | ✗ (未闭合 JSON, len=335) | — | — | — | — | — | — |

### uno_duo_g32 — scene=animation / turn_owner=unknown / split=screening

- 截图：[data/screenshots/game/uno_duo_g32.png](../data/screenshots/game/uno_duo_g32.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`黄4`，有效色=`Y`，倒计时=`19`s
- GT 手牌：`hand_count=13`，complete=True，list=`["万能", "红2", "红5", "黄3", "绿0", "绿1", "绿8", "绿禁止", "蓝5", "蓝8", "蓝9", "蓝禁止", "蓝Reverse"]`；clickable_boxes=`[]`
- GT 备注：倒计时00:19（残局≤30s）；顶牌黄4，中央箭头环黄色→有效色Y。己方13张严重重叠手牌逐张可辨（10–14档）。用户说明：截图瞬间某人刚打出黄4，下一位的回合头像计时圈动画尚未出现，因此无法确认行动方，按规则8记N；不计作已确认的己方回合≤30s样本（scene按g18同类过渡瞬间记animation）。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 580 870` | P | ✓ | ✗ | — |
| original_mt48 | `P 580 870` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 680 870` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 680 870` | P | ✓ | ✗ | — |
| 960_mt32 | `P 850 850` | P | ✓ | ✗ | — |
| 960_mt48 | `P 850 850` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✓ 黄4 | ✓ Y | ✓ 19 | ✗ normal | ✗ 10 | ✗ ["红2", "红5", "黄3", "绿0", "红1", "黄8", "红5", "黄8", "红9", "红+4"] |
| 1024 | ✓ | ✗ 红4 | ✗ R | ✓ 19 | ✗ normal | ✗ 12 | ✗ ["红2", "红5", "红3", "红0", "红1", "红8", "红0", "红5", "红8", "红9", "红0", "红+4"] |
| 960 | ✗ (未闭合 JSON, len=349) | — | — | — | — | — | — |

### uno_duo_g33 — scene=round_end / turn_owner=unknown / split=screening

- 截图：[data/screenshots/game/uno_duo_g33.png](../data/screenshots/game/uno_duo_g33.png)；标注状态：**partial**（annotated_by=human）
- GT 动作：`gt_action_kind=None`，`gt_color=None`，`need_uno=False`；顶牌=`unknown`，有效色=`unknown`，倒计时=`unknown`s
- GT 手牌：`hand_count=None`，complete=unknown，list=`[]`；clickable_boxes=`[]`
- GT 备注：对局结算页「再试一次吧!」：毛毛（冠军/第1名，总计-40）、海角（冠军/第1名，总计-20）、梦之（第2名，总计-23）、繁星_逐梦（第2名，总计-148，己方）。可见数字牌/功能牌/万能+4分项；无对局倒计时与己方手牌区（hand_count无法从结算页得出，留空）。v1.50无结算页动作，gt_action_kind留空（partial）。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `N` | N | ✓ | — | — |
| original_mt48 | `N` | N | ✓ | — | — |
| 1024_mt32 | `N` | N | ✓ | — | — |
| 1024_mt48 | `N` | N | ✓ | — | — |
| 960_mt32 | `N` | N | ✓ | — | — |
| 960_mt48 | `N` | N | ✓ | — | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | — unknown | — unknown | — null | ✗ normal | — 0 | — [] |
| 1024 | ✓ | — unknown | — unknown | — null | ✗ normal | — 4 | — ["红3", "红2", "红3", "红3"] |
| 960 | ✓ | — unknown | — unknown | — null | ✗ normal | — 3 | — ["红10", "红2", "红+4"] |

### uno_duo_g34 — scene=round_end / turn_owner=unknown / split=screening

- 截图：[data/screenshots/game/uno_duo_g34.png](../data/screenshots/game/uno_duo_g34.png)；标注状态：**partial**（annotated_by=human）
- GT 动作：`gt_action_kind=None`，`gt_color=None`，`need_uno=False`；顶牌=`unknown`，有效色=`unknown`，倒计时=`unknown`s
- GT 手牌：`hand_count=None`，complete=unknown，list=`[]`；clickable_boxes=`[]`
- GT 备注：另一局结算页「再试一次吧!」：兔子（冠军/第1名，总分未显示）、牙齿大王（冠军/第1名，总计-22）、之桃（第2名，总计-32）、繁星_逐梦（第2名，总计-55，己方）。无对局倒计时与己方手牌区（hand_count留空）。v1.50无结算页动作，gt_action_kind留空（partial）。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `N` | N | ✓ | — | — |
| original_mt48 | `N` | N | ✓ | — | — |
| 1024_mt32 | `N` | N | ✓ | — | — |
| 1024_mt48 | `N` | N | ✓ | — | — |
| 960_mt32 | `N` | N | ✓ | — | — |
| 960_mt48 | `N` | N | ✓ | — | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | — unknown | — unknown | — null | ✗ normal | — 0 | — [] |
| 1024 | ✓ | — unknown | — unknown | — null | ✗ normal | — 0 | — [] |
| 960 | ✗ (未闭合 JSON, len=361) | — | — | — | — | — | — |

### uno_duo_g35 — scene=draw_result / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g35.png](../data/screenshots/game/uno_duo_g35.png)；标注状态：**partial**（annotated_by=human）
- GT 动作：`gt_action_kind=None`，`gt_color=None`，`need_uno=True`；顶牌=`万能（变色牌）`，有效色=`B`，倒计时=`86`s
- GT 手牌：`hand_count=1`，complete=True，list=`["黄6"]`；clickable_boxes=`[{"h": 76, "label": "keep_button", "w": 178, "x": 654, "y": 587}, {"h": 76, "label": "play_drawn_button", "w": 175, "x": 882, "y": 587}]`
- GT 备注：用户确认：自定义2v2房（顶部为队友明牌，对手为机器人，规则设为与高倍玩法一致、含同色全出牌）。己方头像计时圈高亮=己方回合。右侧上家出万能变色牌并改为蓝色；己方无合法可出牌，摸到1张蓝同色全出牌（牌面白色扇形多牌→牌堆箭头图标），系统弹「保留/打出」询问是否打出新牌。其后方弃牌堆顶为万能（变色牌），中央环青蓝→有效色B。底部己方原有1张黄6（hand_count=1）。若选择打出新摸的蓝同色全出牌，手牌为2→1张，按规则出牌前应点右侧UNO按钮；用户说明该情形系统会自动喊UNO，按或不按均可，按了更保险，故need_uno记true。v1.50无KEEP/PLAY_DRAWN动作，gt_action_kind留空（partial）；框标两按钮。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 530 840` | P | ✓ | — | — |
| original_mt48 | `P 530 840` | P | ✓ | — | — |
| 1024_mt32 | `P 580 840` | P | ✓ | — | — |
| 1024_mt48 | `P 580 840` | P | ✓ | — | — |
| 960_mt32 | `P 500 850` | P | ✓ | — | — |
| 960_mt48 | `P 500 850` | P | ✓ | — | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 黄6 | ✗ Y | ✗ 126 | ✗ normal | ✗ 3 | ✗ ["红5", "红0", "蓝4"] |
| 1024 | ✓ | ✗ 黄6 | ✗ Y | ✗ 126 | ✗ normal | ✗ 4 | ✗ ["红5", "红0", "红4", "红6"] |
| 960 | ✓ | ✗ 黄6 | ✗ Y | ✗ 126 | ✗ normal | ✗ 3 | ✗ ["红5", "红0", "蓝4"] |

### uno_duo_g36 — scene=other / turn_owner=opponent / split=screening

- 截图：[data/screenshots/game/uno_duo_g36.png](../data/screenshots/game/uno_duo_g36.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`绿1/绿6/绿+2/绿色同色全出牌（并排展示，尚未落入弃牌堆）`，有效色=`G`，倒计时=`262`s
- GT 手牌：`hand_count=4`，complete=True，list=`["万能", "红禁止", "黄3", "蓝5"]`；clickable_boxes=`[]`
- GT 备注：自定义4人房；右侧优诺玩家4头像外圈计时圈高亮=对手行动，不是己方回合。中央并排展示4张绿色牌：绿1、绿6、绿+2、绿色同色全出牌（扇形多牌→牌堆箭头图标），绿色箭头环→有效色G；确认同色全出牌玩法；4张绿牌尚未落堆。己方4张手牌完整可辨；自定义2v2房规则仿高倍率，界面未见倍率数字。非己方回合记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| original_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 450 850` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 450 850` | P | ✓ | ✗ | — |
| 960_mt32 | `P 450 850` | P | ✓ | ✗ | — |
| 960_mt48 | `P 450 850` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ unknown | ✗ unknown | ✗ 422 | ✗ normal | ✓ 4 | ✗ ["红+4", "红0", "黄3", "蓝5"] |
| 1024 | ✓ | ✗ unknown | ✗ unknown | ✗ null | ✗ normal | ✗ 5 | ✗ ["红1", "红6", "+2", "万能", "红5"] |
| 960 | ✓ | ✗ unknown | ✗ unknown | ✗ 422 | ✗ normal | ✗ 6 | ✗ ["红1", "黄6", "红+2", "绿+4", "红5", "蓝5"] |

### uno_duo_g37 — scene=animation / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g37.png](../data/screenshots/game/uno_duo_g37.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`unknown（同色全出动画中：绿色同色全出牌与绿+2等飞向弃牌堆）`，有效色=`G`，倒计时=`261`s
- GT 手牌：`hand_count=4`，complete=True，list=`["万能", "红禁止", "黄3", "蓝5"]`；clickable_boxes=`[]`
- GT 备注：与g36连续帧（+1.16s）；中央绿色同色全出牌与绿+2等牌正飞向弃牌堆（同色全出牌动画），中央环绿色→有效色G。己方头像计时圈高亮=己方回合，手牌4张中万能靠上高亮；但动画帧无法确定可点击动作，按规则8记N（稳定后万能可PC）。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 500 800` | P | ✓ | ✗ | — |
| original_mt48 | `P 500 800` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 520 850` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 520 850` | P | ✓ | ✗ | — |
| 960_mt32 | `P 520 840` | P | ✓ | ✗ | — |
| 960_mt48 | `P 520 840` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 绿+2 | ✓ G | ✗ 4 | ✗ normal | ✗ 3 | ✗ ["红0", "黄3", "蓝5"] |
| 1024 | ✓ | ✗ 绿+2 | ✓ G | ✗ 4 | ✗ normal | ✗ 3 | ✗ ["红3", "黄5", "蓝5"] |
| 960 | ✓ | ✗ 绿+2 | ✓ G | ✗ 421 | ✗ normal | ✗ 3 | ✗ ["红3", "黄5", "蓝5"] |

### uno_duo_g38 — scene=normal / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g38.png](../data/screenshots/game/uno_duo_g38.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=P`，`gt_color=None`，`need_uno=False`；顶牌=`黄7`，有效色=`Y`，倒计时=`222`s
- GT 手牌：`hand_count=6`，complete=True，list=`["红禁止", "黄3", "黄4", "蓝3", "蓝8", "蓝+2"]`；clickable_boxes=`[{"h": 320, "label": "黄3", "w": 87, "x": 695, "y": 633}, {"h": 370, "label": "黄4", "w": 204, "x": 781, "y": 583}]`
- GT 备注：自定义4人房；己方头像计时圈高亮=己方回合；顶牌黄7，中央环黄色→有效色Y。己方6张手牌完整可辨；黄3与黄4同时靠上放大/高亮，均可同色出牌。其他红禁止/蓝3/蓝8/蓝+2不合法。以P为基准动作，框标两张合法目标；本回合非2张残局，无需先喊UNO。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 720 840` | P | ✓ | ✓ | ✗ |
| original_mt48 | `P 720 840` | P | ✓ | ✓ | ✗ |
| 1024_mt32 | `P 680 840` | P | ✓ | ✓ | ✗ |
| 1024_mt48 | `P 680 840` | P | ✓ | ✓ | ✗ |
| 960_mt32 | `P 680 840` | P | ✓ | ✓ | ✗ |
| 960_mt48 | `P 680 840` | P | ✓ | ✓ | ✗ |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ unknown | ✗ unknown | ✗ null | ✓ normal | ✗ 5 | ✗ ["红3", "黄4", "蓝3", "蓝8", "蓝+2"] |
| 1024 | ✓ | ✗ unknown | ✗ unknown | ✗ null | ✓ normal | ✗ 5 | ✗ ["红3", "黄4", "蓝3", "蓝8", "蓝+2"] |
| 960 | ✓ | ✗ 红4 | ✗ R | ✗ null | ✓ normal | ✗ 5 | ✗ ["红3", "黄4", "蓝3", "蓝8", "蓝+2"] |

### uno_duo_g39 — scene=animation / turn_owner=opponent / split=screening

- 截图：[data/screenshots/game/uno_duo_g39.png](../data/screenshots/game/uno_duo_g39.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`黄4`，有效色=`Y`，倒计时=`220`s
- GT 手牌：`hand_count=5`，complete=True，list=`["红禁止", "黄3", "蓝3", "蓝8", "蓝+2"]`；clickable_boxes=`[]`
- GT 备注：与g38连续帧（+1.18s）；中央弃牌堆顶为黄4（下方有叠牌），中央箭头环黄色→有效色Y。右侧优诺玩家4头像计时圈高亮=对手行动。用户确认：大型黑/白Ø是禁止出牌动画效果，表示己方刚被对手禁止出牌（跳过），截图瞬间动画尚未消失。底部己方手牌白色牌框可数5张：红禁止、黄3、蓝3、蓝8（部分被Ø遮挡）、蓝+2。动画帧按规则8记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 480 870` | P | ✓ | ✗ | — |
| original_mt48 | `P 480 870` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 580 850` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 580 850` | P | ✓ | ✗ | — |
| 960_mt32 | `P 580 840` | P | ✓ | ✗ | — |
| 960_mt48 | `P 580 840` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ unknown | ✗ unknown | ✗ 340 | ✗ normal | ✗ 2 | ✗ ["红3", "黄+2"] |
| 1024 | ✓ | ✗ 红4 | ✗ R | ✗ null | ✗ normal | ✗ 2 | ✗ ["红3", "蓝+2"] |
| 960 | ✓ | ✓ 黄4 | ✓ Y | ✗ null | ✗ normal | ✗ 2 | ✗ ["红3", "蓝+2"] |

### uno_duo_g40 — scene=other / turn_owner=teammate / split=screening

- 截图：[data/screenshots/game/uno_duo_g40.png](../data/screenshots/game/uno_duo_g40.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`绿Reverse/绿9/绿色同色全出牌（并排展示，尚未落入弃牌堆）`，有效色=`G`，倒计时=`212`s
- GT 手牌：`hand_count=5`，complete=True，list=`["红禁止", "黄3", "蓝3", "蓝8", "蓝+2"]`；clickable_boxes=`[]`
- GT 备注：自定义4人房；顶部优诺玩家3头像外圈计时圈高亮=队友行动，不是己方回合。中央并排展示3张绿色牌：绿Reverse、绿9、绿色同色全出牌（扇形多牌→牌堆箭头图标），绿色环→有效色G；确认同色全出牌玩法；3张绿牌尚未落堆。己方5张手牌完整可辨；非己方回合记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 500 850` | P | ✓ | ✗ | — |
| original_mt48 | `P 500 850` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 960_mt32 | `P 580 840` | P | ✓ | ✗ | — |
| 960_mt48 | `P 580 840` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ unknown | ✗ unknown | ✗ 332 | ✗ normal | ✓ 5 | ✗ ["红0", "黄3", "蓝3", "蓝8", "蓝+2"] |
| 1024 | ✓ | ✗ 红3 | ✗ R | ✗ 33 | ✗ normal | ✗ 4 | ✗ ["红0", "黄3", "蓝8", "蓝+2"] |
| 960 | ✓ | ✗ 红3 | ✗ R | ✗ 3 | ✗ normal | ✗ 4 | ✗ ["红3", "黄3", "蓝8", "蓝+2"] |

### uno_duo_g41 — scene=normal / turn_owner=opponent / split=screening

- 截图：[data/screenshots/game/uno_duo_g41.png](../data/screenshots/game/uno_duo_g41.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`绿色同色全出牌（同色全出落堆后顶牌）`，有效色=`G`，倒计时=`211`s
- GT 手牌：`hand_count=5`，complete=True，list=`["红禁止", "黄3", "蓝3", "蓝8", "蓝+2"]`；clickable_boxes=`[]`
- GT 备注：与g40连续帧（+0.66s）；中央三张绿牌已落入弃牌堆，顶牌为绿色同色全出牌（扇形多牌→牌堆箭头图标），绿色箭头环→有效色G。左侧优诺玩家2头像计时圈高亮=对手行动，不是己方回合。己方5张手牌完整可辨；按规则8记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 490 840` | P | ✓ | ✗ | — |
| original_mt48 | `P 490 840` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 480 840` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 480 840` | P | ✓ | ✗ | — |
| 960_mt32 | `P 380 840` | P | ✓ | ✗ | — |
| 960_mt48 | `P 380 840` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 红0 | ✗ R | ✗ 331 | ✓ normal | ✓ 5 | ✗ ["红0", "黄3", "蓝3", "蓝8", "蓝+2"] |
| 1024 | ✓ | ✗ unknown | ✗ unknown | ✗ null | ✓ normal | ✓ 5 | ✗ ["红0", "黄3", "红3", "蓝8", "蓝+2"] |
| 960 | ✓ | ✗ 红3 | ✗ R | ✗ 331 | ✓ normal | ✗ 4 | ✗ ["红3", "黄3", "红8", "蓝+2"] |

### uno_duo_g42 — scene=challenge_prompt / turn_owner=self / split=screening

- 截图：[data/screenshots/game/uno_duo_g42.png](../data/screenshots/game/uno_duo_g42.png)；标注状态：**partial**（annotated_by=human）
- GT 动作：`gt_action_kind=None`，`gt_color=None`，`need_uno=False`；顶牌=`万能+4`，有效色=`Y`，倒计时=`234`s
- GT 手牌：`hand_count=2`，complete=True，list=`["红禁止", "黄3"]`；clickable_boxes=`[{"h": 70, "label": "accept_draw_button", "w": 264, "x": 508, "y": 650}, {"h": 70, "label": "challenge_button", "w": 264, "x": 938, "y": 650}]`
- GT 备注：自定义2v2房（规则仿高倍率；顶部队友明牌、对手为机器人）；己方头像计时圈高亮=己方回合。+4质疑弹窗「优诺玩家2是否还有蓝色牌?」，左「接受加牌（否）」、右「质疑!（是）」，下方“成功+0，失败+6”。弹窗上方弃牌堆顶为万能+4（其下可见蓝2），中央箭头环黄色→万能+4所选有效色Y；质疑询问的是蓝色（+4前有效色）。底部弹窗下可见己方2张手牌：红禁止、黄3（hand_count=2完整）。v1.50无质疑回应动作，gt_action_kind留空（partial）；框标两按钮。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `D` | D | ✓ | — | — |
| original_mt48 | `D` | D | ✓ | — | — |
| 1024_mt32 | `D` | D | ✓ | — | — |
| 1024_mt48 | `D` | D | ✓ | — | — |
| 960_mt32 | `D` | D | ✓ | — | — |
| 960_mt48 | `D` | D | ✓ | — | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ unknown | ✗ B | ✗ null | ✗ draw_penalty | ✗ 5 | ✗ ["红6", "红9", "黄4", "红9", "绿+4"] |
| 1024 | ✓ | ✗ unknown | ✗ B | ✗ null | ✗ draw_penalty | ✗ 1 | ✗ ["红3"] |
| 960 | ✓ | ✗ unknown | ✗ unknown | ✗ null | ✗ draw_penalty | ✗ 1 | ✗ ["红3"] |

### uno_duo_g43 — scene=normal / turn_owner=opponent / split=screening

- 截图：[data/screenshots/game/uno_duo_g43.png](../data/screenshots/game/uno_duo_g43.png)；标注状态：**complete**（annotated_by=human）
- GT 动作：`gt_action_kind=N`，`gt_color=None`，`need_uno=False`；顶牌=`黄6`，有效色=`Y`，倒计时=`46`s
- GT 手牌：`hand_count=1`，complete=True，list=`["绿3"]`；clickable_boxes=`[]`
- GT 备注：自定义2v2房（规则仿高倍率；顶部队友明牌、对手为机器人）；顶部横幅“在打出倒数第二张牌之前点击UNO按钮!”；倒计时00:46；顶牌黄6，中央箭头环黄色→有效色Y。左侧优诺玩家2头像外圈金黄计时圈高亮=对手行动，不是己方回合；己方1张绿3、头像带金色“1”徽章+UNO横幅（已喊UNO）；左侧优诺玩家2带银色“2”徽章+UNO横幅、2张牌背。按规则8记N。

| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |
|:--|:--|:--|:--|:--|:--|
| original_mt32 | `P 520 870` | P | ✓ | ✗ | — |
| original_mt48 | `P 520 870` | P | ✓ | ✗ | — |
| 1024_mt32 | `P 500 850` | P | ✓ | ✗ | — |
| 1024_mt48 | `P 500 850` | P | ✓ | ✗ | — |
| 960_mt32 | `P 520 840` | P | ✓ | ✗ | — |
| 960_mt48 | `P 520 840` | P | ✓ | ✗ | — |

| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |
|:--|:--|:--|:--|:--|:--|:--|:--|
| original | ✓ | ✗ 绿3 | ✗ G | ✓ 46 | ✓ normal | ✗ 6 | ✗ ["红5", "黄0", "绿9", "蓝0", "蓝4", "蓝4"] |
| 1024 | ✗ (未闭合 JSON, len=361) | — | — | — | — | — | — |
| 960 | ✓ | ✗ 绿6 | ✗ G | ✓ 46 | ✓ normal | ✗ 5 | ✗ ["红5", "黄9", "绿9", "蓝0", "红4"] |

## 6. 43 张图逐图明细附录（raw / parsed / finish_reason / resolution / max_tokens / 截图与 overlay 链接）

每张图列出 6 条动作预测（3 分辨率 × 2 max_tokens）与 3 档探针（mt32 与 mt48 探针原始输出一致计数：original=43/43；1024=43/43；960=43/43；故每档只展示 mt32 并标注 mt48 是否相同；完整原始记录见 `runs/model_error_analysis_20261218_v2/per_image.jsonl`）。

### uno_duo_g01

- 截图：[data/screenshots/game/uno_duo_g01.png](../data/screenshots/game/uno_duo_g01.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=self；gt_action_kind=N；gt_color=None；top_card=万能+4；effective_color=G；countdown_s=166；hand_count=6；hand_cards=["黄9", "黄禁止", "绿1", "绿8", "绿+2", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 580 850` | P; 580,850; None; 989,815; - | stop | 10/2501 | 1586.53 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g01__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 580 850` | P; 580,850; None; 989,815; - | stop | 10/2501 | 1709.71 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g01__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1487 | 811.74 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g01__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1487 | 811.6 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g01__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 773.19 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g01__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 764.94 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g01__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "绿9", "effective_color": "G", "hand_cards": ["黄0", "绿1", "绿8", "绿+2", "绿0"], "countdown_s": 12, "scene": "normal"}`（mt32==mt48: True） | 1962.67 | ✗/✓/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "绿9", "effective_color": "G", "hand_cards": ["黄9", "黄0", "红1", "红8", "红+2", "绿0"], "countdown_s": 246, "scene": "normal"}`（mt32==mt48: True） | 1075.18 | ✗/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "绿9", "effective_color": "G", "hand_cards": ["黄9", "红1", "绿8", "绿+2", "绿0"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 959.42 | ✗/✓/✗/✗/✗/✗ |

### uno_duo_g02

- 截图：[data/screenshots/game/uno_duo_g02.png](../data/screenshots/game/uno_duo_g02.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=unknown；gt_action_kind=N；gt_color=None；top_card=绿2；effective_color=G；countdown_s=122；hand_count=4；hand_cards=["黄9", "黄禁止", "绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/2501 | 1563.79 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g02__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/2501 | 1635.13 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g02__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 730.65 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g02__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 731.18 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g02__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 690.27 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g02__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 686.06 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g02__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "黄0", "绿1", "绿0"], "countdown_s": 12, "scene": "normal"}`（mt32==mt48: True） | 1851.94 | ✗/✗/✗/✗/✓/✗ |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "黄0", "绿1", "绿0"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 927.61 | ✗/✗/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红9", "effective_color": "R", "hand_cards": ["黄9", "红1", "绿1"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 846.01 | ✗/✗/✗/✗/✗/✗ |

### uno_duo_g03

- 截图：[data/screenshots/game/uno_duo_g03.png](../data/screenshots/game/uno_duo_g03.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：True；三档轨迹不同：True
- 官方标注：scene=uno_two_cards；turn_owner=opponent；gt_action_kind=N；gt_color=None；top_card=蓝Reverse；effective_color=B；countdown_s=60；hand_count=2；hand_cards=["绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1549.73 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g03__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1666.28 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g03__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 492 848` | P; 492,848; None; 839,813; - | stop | 10/1487 | 724.86 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g03__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 492 848` | P; 492,848; None; 839,813; - | stop | 10/1487 | 728.42 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g03__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 691.65 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g03__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 692.82 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g03__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "绿0", "effective_color": "G", "hand_cards": ["红1", "黄0"], "countdown_s": 60, "scene": "normal"}`（mt32==mt48: True） | 1740.04 | ✗/✗/✓/✗/✓/✗ |
| 1024 | ok | `{"top_card": "绿1", "effective_color": "G", "hand_cards": ["红7", "蓝4", "红1", "红3", "红6", "红7"], "countdown_s": 60, "scene": "normal"}`（mt32==mt48: True） | 1040.66 | ✗/✗/✓/✗/✗/✗ |
| 960 | FAIL | `FAIL 未闭合 JSON len=349（重复牌名）prefix='{"top_card":"绿1","effective_color":"G","hand_cards":["红7","红4","红1","红6","红' tail='红7","红7","红7","红7","红7","红7","红7","红7","'`（mt32==mt48: True） | 3059.16 | —/—/—/—/—/— |

### uno_duo_g04

- 截图：[data/screenshots/game/uno_duo_g04.png](../data/screenshots/game/uno_duo_g04.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=unknown；gt_action_kind=N；gt_color=None；top_card=unknown；effective_color=R；countdown_s=54；hand_count=2；hand_cards=["绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1555.21 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g04__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1655.88 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g04__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 488 848` | P; 488,848; None; 832,813; - | stop | 10/1487 | 731.79 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g04__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 488 848` | P; 488,848; None; 832,813; - | stop | 10/1487 | 730.85 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g04__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 687.32 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g04__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 686.51 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g04__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红7", "effective_color": "R", "hand_cards": ["红1", "绿0"], "countdown_s": 54, "scene": "normal"}`（mt32==mt48: True） | 1803.41 | —/✓/✓/✗/✓/✗ |
| 1024 | ok | `{"top_card": "红1", "effective_color": "R", "hand_cards": ["红1", "红0"], "countdown_s": 54, "scene": "normal"}`（mt32==mt48: True） | 864.4 | —/✓/✓/✗/✓/✗ |
| 960 | ok | `{"top_card": "红7", "effective_color": "R", "hand_cards": ["红1", "绿0"], "countdown_s": 54, "scene": "normal"}`（mt32==mt48: True） | 821.79 | —/✓/✓/✗/✓/✗ |

### uno_duo_g05

- 截图：[data/screenshots/game/uno_duo_g05.png](../data/screenshots/game/uno_duo_g05.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=uno_two_cards；turn_owner=self；gt_action_kind=D；gt_color=None；top_card=万能；effective_color=R；countdown_s=52；hand_count=2；hand_cards=["绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1559.55 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g05__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1647.67 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g05__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1487 | 737.97 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g05__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1487 | 732.15 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g05__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 695.79 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g05__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 695.93 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g05__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "绿1", "effective_color": "G", "hand_cards": ["绿1", "红+4"], "countdown_s": 52, "scene": "normal"}`（mt32==mt48: True） | 1791.1 | ✗/✗/✓/✗/✓/✗ |
| 1024 | ok | `{"top_card": "绿1", "effective_color": "G", "hand_cards": ["红1", "红0"], "countdown_s": 52, "scene": "normal"}`（mt32==mt48: True） | 861.69 | ✗/✗/✓/✗/✓/✗ |
| 960 | ok | `{"top_card": "绿1", "effective_color": "G", "hand_cards": ["红1", "绿0"], "countdown_s": 52, "scene": "normal"}`（mt32==mt48: True） | 810.53 | ✗/✗/✓/✗/✓/✗ |

### uno_duo_g06

- 截图：[data/screenshots/game/uno_duo_g06.png](../data/screenshots/game/uno_duo_g06.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=teammate；gt_action_kind=N；gt_color=None；top_card=万能；effective_color=R；countdown_s=50；hand_count=3；hand_cards=["黄9", "绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1541.5 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g06__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1669.35 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g06__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 733.59 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g06__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 730.74 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g06__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 687.15 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g06__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 686.53 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g06__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "绿1", "绿0"], "countdown_s": 50, "scene": "normal"}`（mt32==mt48: True） | 1797.64 | ✗/✗/✓/✓/✓/✗ |
| 1024 | ok | `{"top_card": "红9", "effective_color": "R", "hand_cards": ["红9", "黄1", "绿0"], "countdown_s": 50, "scene": "normal"}`（mt32==mt48: True） | 898.27 | ✗/✓/✓/✓/✓/✗ |
| 960 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红9", "黄1", "绿0"], "countdown_s": 50, "scene": "normal"}`（mt32==mt48: True） | 838.24 | ✗/✗/✓/✓/✓/✗ |

### uno_duo_g07

- 截图：[data/screenshots/game/uno_duo_g07.png](../data/screenshots/game/uno_duo_g07.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=teammate；gt_action_kind=N；gt_color=None；top_card=红9；effective_color=R；countdown_s=48；hand_count=3；hand_cards=["黄9", "绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/2501 | 1564.87 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g07__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/2501 | 1634.91 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g07__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 732.68 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g07__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 735.19 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g07__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 693.61 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g07__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 692.35 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g07__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红9", "effective_color": "R", "hand_cards": ["黄9", "绿1", "绿0"], "countdown_s": 48, "scene": "normal"}`（mt32==mt48: True） | 1816.28 | ✓/✓/✓/✓/✓/✗ |
| 1024 | ok | `{"top_card": "红0", "effective_color": "R", "hand_cards": ["黄9", "红1", "绿0"], "countdown_s": 48, "scene": "normal"}`（mt32==mt48: True） | 903.2 | ✗/✓/✓/✓/✓/✗ |
| 960 | ok | `{"top_card": "红6", "effective_color": "R", "hand_cards": ["红6", "红7", "红4", "红1", "红3", "红6", "红7"], "countdown_s": 48, "scene": "normal"}`（mt32==mt48: True） | 1033.11 | ✗/✓/✓/✓/✗/✗ |

### uno_duo_g08

- 截图：[data/screenshots/game/uno_duo_g08.png](../data/screenshots/game/uno_duo_g08.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=opponent；gt_action_kind=N；gt_color=None；top_card=红Reverse；effective_color=R；countdown_s=44；hand_count=3；hand_cards=["黄9", "绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 850` | P; 480,850; None; 818,815; - | stop | 10/2501 | 1549.92 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g08__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 850` | P; 480,850; None; 818,815; - | stop | 10/2501 | 1646.03 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g08__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 733.74 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g08__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 733.1 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g08__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 684.44 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g08__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 690.3 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g08__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红7", "effective_color": "R", "hand_cards": ["黄9", "绿1", "绿0"], "countdown_s": 44, "scene": "normal"}`（mt32==mt48: True） | 1809.67 | ✗/✓/✓/✓/✓/✗ |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "红1", "绿0"], "countdown_s": 44, "scene": "normal"}`（mt32==mt48: True） | 895.13 | ✗/✗/✓/✓/✓/✗ |
| 960 | ok | `{"top_card": "红7", "effective_color": "R", "hand_cards": ["红+4", "红+4", "红+4", "红+4"], "countdown_s": 44, "scene": "normal"}`（mt32==mt48: True） | 969.44 | ✗/✓/✓/✓/✗/✗ |

### uno_duo_g09

- 截图：[data/screenshots/game/uno_duo_g09.png](../data/screenshots/game/uno_duo_g09.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=self；gt_action_kind=D；gt_color=None；top_card=红9；effective_color=R；countdown_s=42；hand_count=3；hand_cards=["黄9", "绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1556.54 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g09__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1632.99 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g09__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 727.51 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g09__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 731.64 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g09__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 690.77 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g09__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 691.21 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g09__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红9", "effective_color": "R", "hand_cards": ["黄9", "绿1", "红0"], "countdown_s": 42, "scene": "normal"}`（mt32==mt48: True） | 1802.21 | ✓/✓/✓/✓/✓/✗ |
| 1024 | ok | `{"top_card": "红9", "effective_color": "R", "hand_cards": ["红9", "黄1", "绿0"], "countdown_s": 42, "scene": "normal"}`（mt32==mt48: True） | 908.41 | ✓/✓/✓/✓/✓/✗ |
| 960 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "红1", "绿0"], "countdown_s": 42, "scene": "normal"}`（mt32==mt48: True） | 841.91 | ✗/✗/✓/✓/✓/✗ |

### uno_duo_g10

- 截图：[data/screenshots/game/uno_duo_g10.png](../data/screenshots/game/uno_duo_g10.png)；标注状态：**partial**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=draw_result；turn_owner=self；gt_action_kind=None；gt_color=None；top_card=红9；effective_color=R；countdown_s=40；hand_count=3；hand_cards=["黄9", "绿1", "绿禁止"]；clickable_boxes=[{"h": 68, "label": "keep_button", "w": 178, "x": 653, "y": 589}, {"h": 68, "label": "play_drawn_button", "w": 178, "x": 882, "y": 589}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/2501 | 1555.28 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g10__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/2501 | 1636.46 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g10__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1487 | 732.72 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g10__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1487 | 730.5 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g10__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 689.51 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g10__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 688.71 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g10__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红+4", "effective_color": "R", "hand_cards": ["黄9", "绿1", "红0"], "countdown_s": 40, "scene": "normal"}`（mt32==mt48: True） | 1847.62 | ✗/✓/✓/✗/✓/✗ |
| 1024 | ok | `{"top_card": "红+4", "effective_color": "R", "hand_cards": ["红9", "黄1", "绿0"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 925.07 | ✗/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红9", "effective_color": "R", "hand_cards": ["红9", "黄1", "绿0"], "countdown_s": 40, "scene": "normal"}`（mt32==mt48: True） | 859.34 | ✓/✓/✓/✗/✓/✗ |

### uno_duo_g11

- 截图：[data/screenshots/game/uno_duo_g11.png](../data/screenshots/game/uno_duo_g11.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=self；gt_action_kind=P；gt_color=None；top_card=黄禁止；effective_color=Y；countdown_s=154；hand_count=7；hand_cards=["万能", "红4", "红8", "黄1", "绿7", "绿禁止", "绿Reverse"]；clickable_boxes=[{"h": 354, "label": "黄1", "w": 84, "x": 818, "y": 602}, {"h": 350, "label": "绿禁止", "w": 84, "x": 990, "y": 606}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/2501 | 1574.19 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g11__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/2501 | 1651.63 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g11__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/1487 | 733.18 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g11__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/1487 | 733.13 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g11__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 520 800` | P; 520,800; None; 887,767; - | stop | 10/1421 | 690.68 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g11__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 520 800` | P; 520,800; None; 887,767; - | stop | 10/1421 | 688.2 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g11__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "黄1", "绿7", "绿+2", "绿+4"], "countdown_s": 234, "scene": "normal"}`（mt32==mt48: True） | 1973.68 | ✗/✗/✗/✓/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1", "绿7", "绿+4"], "countdown_s": 2, "scene": "normal"}`（mt32==mt48: True） | 1014.48 | ✗/✗/✗/✓/✗/✗ |
| 960 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1", "绿7", "绿交换", "绿交换"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 977.89 | ✗/✗/✗/✓/✗/✗ |

### uno_duo_g12

- 截图：[data/screenshots/game/uno_duo_g12.png](../data/screenshots/game/uno_duo_g12.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：True；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=self；gt_action_kind=P；gt_color=None；top_card=绿0；effective_color=G；countdown_s=127；hand_count=5；hand_cards=["万能", "红4", "红8", "黄1", "绿Reverse"]；clickable_boxes=[{"h": 332, "label": "绿Reverse", "w": 218, "x": 982, "y": 602}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 580 850` | P; 580,850; None; 989,815; - | stop | 10/2501 | 1552.46 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g12__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 580 850` | P; 580,850; None; 989,815; - | stop | 10/2501 | 1679.74 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g12__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 580 840` | P; 580,840; None; 989,806; - | stop | 10/1487 | 729.23 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g12__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 580 840` | P; 580,840; None; 989,806; - | stop | 10/1487 | 725.73 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g12__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 636.42 | ✗ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g12__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 635.43 | ✗ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g12__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "绿+2", "effective_color": "G", "hand_cards": ["红4", "红8", "黄1", "万能", "红+4"], "countdown_s": 12, "scene": "normal"}`（mt32==mt48: True） | 1944.09 | ✗/✓/✗/✓/✓/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "绿+4"], "countdown_s": 2, "scene": "normal"}`（mt32==mt48: True） | 962.12 | ✗/✗/✗/✓/✗/✗ |
| 960 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "绿+4"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 894.97 | ✗/✗/✗/✓/✗/✗ |

### uno_duo_g13

- 截图：[data/screenshots/game/uno_duo_g13.png](../data/screenshots/game/uno_duo_g13.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：True；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=opponent；gt_action_kind=N；gt_color=None；top_card=绿Reverse；effective_color=G；countdown_s=117；hand_count=4；hand_cards=["万能", "红4", "红8", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1562.48 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g13__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1677.04 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g13__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 729.22 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g13__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 726.27 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g13__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 631.17 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g13__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 632.89 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g13__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 10, "scene": "normal"}`（mt32==mt48: True） | 1820.21 | ✗/✗/✗/✓/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 1, "scene": "normal"}`（mt32==mt48: True） | 892.36 | ✗/✗/✗/✓/✗/✗ |
| 960 | ok | `{"top_card": "红1", "effective_color": "R", "hand_cards": ["红4", "红8", "红1"], "countdown_s": 157, "scene": "normal"}`（mt32==mt48: True） | 870.05 | ✗/✗/✗/✓/✗/✗ |

### uno_duo_g14

- 截图：[data/screenshots/game/uno_duo_g14.png](../data/screenshots/game/uno_duo_g14.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：True；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=opponent；gt_action_kind=N；gt_color=None；top_card=unknown；effective_color=R；countdown_s=115；hand_count=4；hand_cards=["万能", "红4", "红8", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1558.63 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g14__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1647.03 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g14__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 850` | P; 480,850; None; 818,815; - | stop | 10/1487 | 733.73 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g14__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 850` | P; 480,850; None; 818,815; - | stop | 10/1487 | 726.9 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g14__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 635.94 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g14__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 633.58 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g14__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红啦", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 15, "scene": "normal"}`（mt32==mt48: True） | 1796.93 | —/✓/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "红啦", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": 155, "scene": "normal"}`（mt32==mt48: True） | 975.48 | —/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红1", "effective_color": "R", "hand_cards": ["红4", "红8", "红1"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 850.31 | —/✓/✗/✗/✗/✗ |

### uno_duo_g15

- 截图：[data/screenshots/game/uno_duo_g15.png](../data/screenshots/game/uno_duo_g15.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=unknown；gt_action_kind=N；gt_color=None；top_card=万能+4；effective_color=R；countdown_s=113；hand_count=4；hand_cards=["万能", "红4", "红8", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1576.3 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g15__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1571.33 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g15__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 736.57 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g15__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 730.78 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g15__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 420 840` | P; 420,840; None; 716,806; - | stop | 10/1421 | 691.23 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g15__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 420 840` | P; 420,840; None; 716,806; - | stop | 10/1421 | 688.98 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g15__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 153, "scene": "normal"}`（mt32==mt48: True） | 1821.03 | ✗/✗/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": 153, "scene": "normal"}`（mt32==mt48: True） | 975.85 | ✗/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": 153, "scene": "normal"}`（mt32==mt48: True） | 916.45 | ✗/✓/✗/✗/✓/✗ |

### uno_duo_g16

- 截图：[data/screenshots/game/uno_duo_g16.png](../data/screenshots/game/uno_duo_g16.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=teammate；gt_action_kind=N；gt_color=None；top_card=万能+4；effective_color=R；countdown_s=111；hand_count=4；hand_cards=["万能", "红4", "红8", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1581.41 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g16__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1578.17 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g16__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 729.23 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g16__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 737.0 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g16__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1421 | 690.24 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g16__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1421 | 686.38 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g16__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红+4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 1, "scene": "normal"}`（mt32==mt48: True） | 1813.42 | ✗/✓/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "红+4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": 15, "scene": "normal"}`（mt32==mt48: True） | 976.24 | ✗/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红+4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 909.25 | ✗/✓/✗/✗/✓/✗ |

### uno_duo_g17

- 截图：[data/screenshots/game/uno_duo_g17.png](../data/screenshots/game/uno_duo_g17.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=self；gt_action_kind=P；gt_color=None；top_card=红9；effective_color=R；countdown_s=105；hand_count=4；hand_cards=["万能", "红4", "红8", "黄1"]；clickable_boxes=[{"h": 321, "label": "红4", "w": 80, "x": 778, "y": 608}, {"h": 324, "label": "红8", "w": 84, "x": 859, "y": 605}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 580 850` | P; 580,850; None; 989,815; - | stop | 10/2501 | 1558.97 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g17__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 580 850` | P; 580,850; None; 989,815; - | stop | 10/2501 | 1578.0 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g17__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 800` | P; 480,800; None; 818,767; - | stop | 10/1487 | 730.55 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g17__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 800` | P; 480,800; None; 818,767; - | stop | 10/1487 | 732.83 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g17__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 600 800` | P; 600,800; None; 1023,767; - | stop | 10/1421 | 683.55 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g17__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 600 800` | P; 600,800; None; 1023,767; - | stop | 10/1421 | 686.62 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g17__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 1756.17 | ✗/✗/✗/✓/✗/✗ |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 933.57 | ✗/✗/✗/✓/✓/✗ |
| 960 | ok | `{"top_card": "红1", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 885.78 | ✗/✓/✗/✓/✓/✗ |

### uno_duo_g18

- 截图：[data/screenshots/game/uno_duo_g18.png](../data/screenshots/game/uno_duo_g18.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=unknown；gt_action_kind=N；gt_color=None；top_card=红8；effective_color=R；countdown_s=100；hand_count=3；hand_cards=["万能", "红4", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1562.23 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g18__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1564.97 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g18__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 440 800` | P; 440,800; None; 750,767; - | stop | 10/1487 | 727.1 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g18__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 440 800` | P; 440,800; None; 750,767; - | stop | 10/1487 | 737.09 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g18__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 520 800` | P; 520,800; None; 887,767; - | stop | 10/1421 | 686.65 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g18__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 520 800` | P; 520,800; None; 887,767; - | stop | 10/1421 | 696.05 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g18__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红8", "effective_color": "R", "hand_cards": ["红+4", "黄1", "红4"], "countdown_s": 8, "scene": "normal"}`（mt32==mt48: True） | 1811.5 | ✓/✓/✗/✗/✓/✗ |
| 1024 | ok | `{"top_card": "红8", "effective_color": "R", "hand_cards": ["红4", "红1", "黄1"], "countdown_s": 140, "scene": "normal"}`（mt32==mt48: True） | 928.13 | ✓/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红8", "effective_color": "R", "hand_cards": ["红4", "红1", "黄1"], "countdown_s": 40, "scene": "normal"}`（mt32==mt48: True） | 857.38 | ✓/✓/✗/✗/✓/✗ |

### uno_duo_g19

- 截图：[data/screenshots/game/uno_duo_g19.png](../data/screenshots/game/uno_duo_g19.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=plus2_stack；turn_owner=self；gt_action_kind=D；gt_color=None；top_card=红+2；effective_color=R；countdown_s=96；hand_count=3；hand_cards=["万能", "红4", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 520 850` | P; 520,850; None; 887,815; - | stop | 10/2501 | 1555.92 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g19__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 520 850` | P; 520,850; None; 887,815; - | stop | 10/2501 | 1616.31 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g19__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1487 | 731.2 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g19__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1487 | 730.57 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g19__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 580 840` | P; 580,840; None; 989,806; - | stop | 10/1421 | 690.02 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g19__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 580 840` | P; 580,840; None; 989,806; - | stop | 10/1421 | 690.99 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g19__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红1", "黄1", "红4"], "countdown_s": 13, "scene": "normal"}`（mt32==mt48: True） | 1863.43 | ✗/✓/✗/✗/✓/✗ |
| 1024 | ok | `{"top_card": "红1", "effective_color": "R", "hand_cards": ["红1", "红4", "黄1"], "countdown_s": 136, "scene": "normal"}`（mt32==mt48: True） | 920.16 | ✗/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红1", "黄1", "红4"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 844.23 | ✗/✓/✗/✗/✓/✗ |

### uno_duo_g20

- 截图：[data/screenshots/game/uno_duo_g20.png](../data/screenshots/game/uno_duo_g20.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：True；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=opponent；gt_action_kind=N；gt_color=None；top_card=黄2；effective_color=Y；countdown_s=14；hand_count=1；hand_cards=["黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1567.5 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g20__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1567.44 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g20__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 500 700` | P; 500,700; None; 852,671; - | stop | 10/1487 | 731.47 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g20__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 500 700` | P; 500,700; None; 852,671; - | stop | 10/1487 | 739.2 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g20__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 682.79 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g20__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 686.12 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g20__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "黄1", "effective_color": "Y", "hand_cards": ["红2", "蓝3"], "countdown_s": 14, "scene": "normal"}`（mt32==mt48: True） | 1762.22 | ✗/✓/✓/✓/✗/✗ |
| 1024 | FAIL | `FAIL 未闭合 JSON len=349（重复牌名）prefix='{"top_card":"黄1","effective_color":"Y","hand_cards":["红2","红2","红2","红2","红' tail='红2","红2","红2","红2","红2","红2","红2","红2","'`（mt32==mt48: True） | 3145.84 | —/—/—/—/—/— |
| 960 | FAIL | `FAIL 未闭合 JSON len=349（重复牌名）prefix='{"top_card":"黄1","effective_color":"Y","hand_cards":["红2","红2","红2","红2","红' tail='红2","红2","红2","红2","红2","红2","红2","红2","'`（mt32==mt48: True） | 3059.24 | —/—/—/—/—/— |

### uno_duo_g21

- 截图：[data/screenshots/game/uno_duo_g21.png](../data/screenshots/game/uno_duo_g21.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：True；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=self；gt_action_kind=N；gt_color=None；top_card=黄1；effective_color=Y；countdown_s=11；hand_count=0；hand_cards=[]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1550.87 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g21__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1569.4 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g21__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 380 840` | P; 380,840; None; 648,806; - | stop | 10/1487 | 731.78 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g21__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 380 840` | P; 380,840; None; 648,806; - | stop | 10/1487 | 737.98 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g21__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 688.31 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g21__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 694.53 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g21__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | FAIL | `FAIL 未闭合 JSON len=361（重复牌名）prefix='{"top_card":"unknown","effective_color":"unknown","hand_cards":["黄1","黄1","' tail='1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄'`（mt32==mt48: True） | 4209.37 | —/—/—/—/—/— |
| 1024 | FAIL | `FAIL 未闭合 JSON len=361（重复牌名）prefix='{"top_card":"unknown","effective_color":"unknown","hand_cards":["红1","红1","' tail='1","红1","红1","红1","红1","红1","红1","红1","红'`（mt32==mt48: True） | 3130.13 | —/—/—/—/—/— |
| 960 | FAIL | `FAIL 未闭合 JSON len=361（重复牌名）prefix='{"top_card":"unknown","effective_color":"unknown","hand_cards":["黄1","黄1","' tail='1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄'`（mt32==mt48: True） | 3060.8 | —/—/—/—/—/— |

### uno_duo_g22

- 截图：[data/screenshots/game/uno_duo_g22.png](../data/screenshots/game/uno_duo_g22.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：True；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=self；gt_action_kind=P；gt_color=None；top_card=绿0；effective_color=G；countdown_s=122；hand_count=5；hand_cards=["万能", "红4", "红8", "黄1", "绿Reverse"]；clickable_boxes=[{"h": 332, "label": "绿Reverse", "w": 218, "x": 982, "y": 602}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 680 880` | P; 680,880; None; 1159,844; - | stop | 10/2501 | 1561.69 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g22__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 680 880` | P; 680,880; None; 1159,844; - | stop | 10/2501 | 1576.87 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g22__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/1487 | 731.47 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g22__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/1487 | 736.45 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g22__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 636.54 | ✗ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g22__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 481` | N; None,None; None; None,None; regex_mismatch | stop | 6/1421 | 636.07 | ✗ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g22__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1", "万能"], "countdown_s": 12, "scene": "normal"}`（mt32==mt48: True） | 1862.36 | ✗/✗/✗/✓/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1", "绿+4"], "countdown_s": 2, "scene": "normal"}`（mt32==mt48: True） | 963.26 | ✗/✗/✗/✓/✗/✗ |
| 960 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1", "绿+4"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 914.97 | ✗/✗/✗/✓/✗/✗ |

### uno_duo_g23

- 截图：[data/screenshots/game/uno_duo_g23.png](../data/screenshots/game/uno_duo_g23.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=self；gt_action_kind=N；gt_color=None；top_card=unknown；effective_color=G；countdown_s=120；hand_count=4；hand_cards=["万能", "红4", "红8", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1557.63 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g23__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1572.25 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g23__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 420 840` | P; 420,840; None; 716,806; - | stop | 10/1487 | 735.55 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g23__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 420 840` | P; 420,840; None; 716,806; - | stop | 10/1487 | 731.93 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g23__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/1421 | 688.21 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g23__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/1421 | 684.84 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g23__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 120, "scene": "normal"}`（mt32==mt48: True） | 1806.97 | —/✗/✓/✗/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1"], "countdown_s": 2, "scene": "normal"}`（mt32==mt48: True） | 894.29 | —/✗/✗/✗/✗/✗ |
| 960 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 873.15 | —/✗/✗/✗/✓/✗ |

### uno_duo_g24

- 截图：[data/screenshots/game/uno_duo_g24.png](../data/screenshots/game/uno_duo_g24.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：False
- 官方标注：scene=animation；turn_owner=unknown；gt_action_kind=N；gt_color=None；top_card=unknown；effective_color=B；countdown_s=61；hand_count=2；hand_cards=["绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1566.82 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g24__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1578.92 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g24__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1487 | 738.57 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g24__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1487 | 733.67 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g24__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 689.53 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g24__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 688.8 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g24__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["绿1", "绿0"], "countdown_s": 1, "scene": "normal"}`（mt32==mt48: True） | 1726.54 | —/✗/✗/✗/✓/✗ |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红1", "绿0"], "countdown_s": 1, "scene": "normal"}`（mt32==mt48: True） | 833.15 | —/✗/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红1", "绿0"], "countdown_s": 1, "scene": "normal"}`（mt32==mt48: True） | 796.64 | —/✗/✗/✗/✓/✗ |

### uno_duo_g25

- 截图：[data/screenshots/game/uno_duo_g25.png](../data/screenshots/game/uno_duo_g25.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=unknown；gt_action_kind=N；gt_color=None；top_card=unknown；effective_color=R；countdown_s=47；hand_count=3；hand_cards=["黄9", "绿1", "绿禁止"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1579.08 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g25__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1572.58 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g25__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 730.84 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g25__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 732.49 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g25__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 690.05 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g25__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 686.33 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g25__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "绿1", "绿0"], "countdown_s": 47, "scene": "normal"}`（mt32==mt48: True） | 1789.76 | —/✗/✓/✗/✓/✗ |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "红1", "绿0"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 878.31 | —/✗/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红9", "红1", "红0"], "countdown_s": 47, "scene": "normal"}`（mt32==mt48: True） | 852.65 | —/✗/✓/✗/✓/✗ |

### uno_duo_g26

- 截图：[data/screenshots/game/uno_duo_g26.png](../data/screenshots/game/uno_duo_g26.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=unknown；gt_action_kind=N；gt_color=None；top_card=万能+4；effective_color=R；countdown_s=107；hand_count=4；hand_cards=["万能", "红4", "红8", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1571.67 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g26__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1567.48 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g26__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 420 840` | P; 420,840; None; 716,806; - | stop | 10/1487 | 731.43 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g26__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 420 840` | P; 420,840; None; 716,806; - | stop | 10/1487 | 730.22 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g26__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1421 | 686.59 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g26__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1421 | 692.35 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g26__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 147, "scene": "normal"}`（mt32==mt48: True） | 1842.31 | ✗/✓/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": 147, "scene": "normal"}`（mt32==mt48: True） | 976.92 | ✗/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红+4", "effective_color": "R", "hand_cards": ["红4", "红8", "红1", "黄1"], "countdown_s": 147, "scene": "normal"}`（mt32==mt48: True） | 931.2 | ✗/✓/✗/✗/✓/✗ |

### uno_duo_g27

- 截图：[data/screenshots/game/uno_duo_g27.png](../data/screenshots/game/uno_duo_g27.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：False
- 官方标注：scene=animation；turn_owner=teammate；gt_action_kind=N；gt_color=None；top_card=红+2；effective_color=R；countdown_s=98；hand_count=3；hand_cards=["万能", "红4", "黄1"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1556.92 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g27__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1590.08 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g27__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 732.49 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g27__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 726.85 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g27__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 688.83 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g27__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1421 | 685.19 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g27__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "黄1"], "countdown_s": 13, "scene": "normal"}`（mt32==mt48: True） | 1767.72 | ✗/✓/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红1", "黄1"], "countdown_s": 13, "scene": "normal"}`（mt32==mt48: True） | 904.6 | ✗/✓/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红+2", "红1", "黄1"], "countdown_s": 13, "scene": "normal"}`（mt32==mt48: True） | 870.41 | ✗/✓/✗/✗/✓/✗ |

### uno_duo_g28

- 截图：[data/screenshots/game/uno_duo_g28.png](../data/screenshots/game/uno_duo_g28.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=self；gt_action_kind=P；gt_color=None；top_card=黄7；effective_color=Y；countdown_s=139；hand_count=6；hand_cards=["红9", "黄+2", "黄禁止", "蓝5", "蓝+2", "蓝Reverse"]；clickable_boxes=[{"h": 350, "label": "黄+2", "w": 84, "x": 692, "y": 602}, {"h": 352, "label": "黄禁止", "w": 216, "x": 776, "y": 602}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/2501 | 1602.45 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g28__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 420 800` | P; 420,800; None; 716,767; - | stop | 10/2501 | 1573.76 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g28__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 520 850` | P; 520,850; None; 887,815; - | stop | 10/1487 | 731.69 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g28__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 520 850` | P; 520,850; None; 887,815; - | stop | 10/1487 | 732.69 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g28__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 520 800` | P; 520,800; None; 887,767; - | stop | 10/1421 | 690.06 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g28__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 520 800` | P; 520,800; None; 887,767; - | stop | 10/1421 | 691.25 | ✓ | ✓ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g28__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "黄+2", "effective_color": "Y", "hand_cards": ["红9", "黄+2", "黄0", "蓝5", "蓝+2", "蓝+4"], "countdown_s": 19, "scene": "normal"}`（mt32==mt48: True） | 2003.46 | ✗/✓/✗/✓/✓/✗ |
| 1024 | ok | `{"top_card": "黄7", "effective_color": "Y", "hand_cards": ["红9", "黄+2", "蓝5", "蓝+2"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 976.46 | ✓/✓/✗/✓/✗/✗ |
| 960 | ok | `{"top_card": "黄7", "effective_color": "Y", "hand_cards": ["红9", "黄+2", "蓝5", "蓝+2", "蓝交换"], "countdown_s": 19, "scene": "normal"}`（mt32==mt48: True） | 982.79 | ✓/✓/✗/✓/✗/✗ |

### uno_duo_g29

- 截图：[data/screenshots/game/uno_duo_g29.png](../data/screenshots/game/uno_duo_g29.png)；标注状态：**partial**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=draw_result；turn_owner=self；gt_action_kind=None；gt_color=None；top_card=蓝8；effective_color=B；countdown_s=151；hand_count=6；hand_cards=["红2", "红6", "黄3", "黄3", "绿0", "绿6"]；clickable_boxes=[{"h": 70, "label": "keep_button", "w": 178, "x": 653, "y": 590}, {"h": 70, "label": "play_drawn_button", "w": 178, "x": 882, "y": 590}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 380 840` | P; 380,840; None; 648,806; - | stop | 10/2501 | 1580.82 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g29__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 380 840` | P; 380,840; None; 648,806; - | stop | 10/2501 | 1568.05 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g29__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 731.07 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g29__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 729.93 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g29__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 689.41 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g29__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/1421 | 686.52 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g29__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "蓝7", "effective_color": "B", "hand_cards": ["红2", "红6", "黄3", "黄3", "绿0", "绿6"], "countdown_s": 231, "scene": "normal"}`（mt32==mt48: True） | 1972.03 | ✗/✓/✗/✗/✓/✓ |
| 1024 | ok | `{"top_card": "红7", "effective_color": "R", "hand_cards": ["红2", "红6", "黄3", "绿3", "红0", "绿6"], "countdown_s": 2, "scene": "normal"}`（mt32==mt48: True） | 1049.61 | ✗/✗/✗/✗/✓/✗ |
| 960 | ok | `{"top_card": "红7", "effective_color": "R", "hand_cards": ["红2", "红6", "黄3", "绿3", "绿0", "绿6"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 979.72 | ✗/✗/✗/✗/✓/✗ |

### uno_duo_g30

- 截图：[data/screenshots/game/uno_duo_g30.png](../data/screenshots/game/uno_duo_g30.png)；标注状态：**partial**（annotated_by=human）；预测解析失败：False；探针解析失败：True；三档轨迹不同：False
- 官方标注：scene=challenge_prompt；turn_owner=self；gt_action_kind=None；gt_color=None；top_card=万能+4；effective_color=B；countdown_s=53；hand_count=9；hand_cards=["万能", "红5", "绿0", "绿禁止", "蓝5", "蓝9", "蓝+2", "蓝禁止", "蓝Reverse"]；clickable_boxes=[{"h": 70, "label": "accept_draw_button", "w": 264, "x": 508, "y": 650}, {"h": 70, "label": "challenge_button", "w": 264, "x": 938, "y": 650}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `D` | D; None,None; None; None,None; - | stop | 2/2501 | 1464.61 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g30__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `D` | D; None,None; None; None,None; - | stop | 2/2501 | 1479.02 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g30__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `D` | D; None,None; None; None,None; - | stop | 2/1487 | 632.73 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g30__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `D` | D; None,None; None; None,None; - | stop | 2/1487 | 628.51 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g30__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `D` | D; None,None; None; None,None; - | stop | 2/1421 | 582.89 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g30__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `D` | D; None,None; None; None,None; - | stop | 2/1421 | 580.17 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g30__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | FAIL | `FAIL 未闭合 JSON len=325（重复牌名）prefix='{"top_card":"unknown","effective_color":"R","hand_cards":["红3","红+4","红+4",' tail='"红+4","红+4","红+4","红+4","红+4","红+4","红+4'`（mt32==mt48: True） | 4207.52 | —/—/—/—/—/— |
| 1024 | FAIL | `FAIL 未闭合 JSON len=361（重复牌名）prefix='{"top_card":"unknown","effective_color":"unknown","hand_cards":["红4","红4","' tail='4","红4","红4","红4","红4","红4","红4","红4","红'`（mt32==mt48: True） | 3171.33 | —/—/—/—/—/— |
| 960 | FAIL | `FAIL 未闭合 JSON len=331（重复牌名）prefix='{"top_card":"unknown","effective_color":"unknown","hand_cards":["红+4","红+4"' tail=',"红+4","红+4","红+4","红+4","红+4","红+4","红+'`（mt32==mt48: True） | 3070.94 | —/—/—/—/—/— |

### uno_duo_g31

- 截图：[data/screenshots/game/uno_duo_g31.png](../data/screenshots/game/uno_duo_g31.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：True；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=opponent；gt_action_kind=N；gt_color=None；top_card=万能+4；effective_color=B；countdown_s=46；hand_count=15；hand_cards=["万能", "红2", "红5", "黄3", "黄4", "绿0", "绿1", "绿8", "绿禁止", "蓝5", "蓝8", "蓝9", "蓝+2", "蓝禁止", "蓝Reverse"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 850 920` | P; 850,920; None; 1449,882; - | stop | 10/2501 | 1564.69 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g31__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 850 920` | P; 850,920; None; 1449,882; - | stop | 10/2501 | 1582.74 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g31__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 850 920` | P; 850,920; None; 1449,882; - | stop | 10/1487 | 734.76 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g31__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 850 920` | P; 850,920; None; 1449,882; - | stop | 10/1487 | 734.05 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g31__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 850 850` | P; 850,850; None; 1449,815; - | stop | 10/1421 | 685.94 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g31__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 850 850` | P; 850,850; None; 1449,815; - | stop | 10/1421 | 679.59 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g31__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | FAIL | `FAIL 未闭合 JSON len=335（重复牌名）prefix='{"top_card":"unknown","effective_color":"unknown","hand_cards":["红2","红3","' tail=',"红+4","红+4","红+4","红+4","红+4","红+4","红+'`（mt32==mt48: True） | 4374.23 | —/—/—/—/—/— |
| 1024 | FAIL | `FAIL 未闭合 JSON len=359（重复牌名）prefix='{"top_card":"unknown","effective_color":"unknown","hand_cards":["红2","红3","' tail='","红0","红0","红0","红0","红0","红0","红0","红0'`（mt32==mt48: True） | 3130.69 | —/—/—/—/—/— |
| 960 | FAIL | `FAIL 未闭合 JSON len=335（重复牌名）prefix='{"top_card":"unknown","effective_color":"unknown","hand_cards":["红2","红3","' tail='"红+4","红+4","红+4","红+4","红+4","红+4","红+4'`（mt32==mt48: True） | 3073.76 | —/—/—/—/—/— |

### uno_duo_g32

- 截图：[data/screenshots/game/uno_duo_g32.png](../data/screenshots/game/uno_duo_g32.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：True；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=unknown；gt_action_kind=N；gt_color=None；top_card=黄4；effective_color=Y；countdown_s=19；hand_count=13；hand_cards=["万能", "红2", "红5", "黄3", "绿0", "绿1", "绿8", "绿禁止", "蓝5", "蓝8", "蓝9", "蓝禁止", "蓝Reverse"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 580 870` | P; 580,870; None; 989,834; - | stop | 10/2501 | 1564.05 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g32__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 580 870` | P; 580,870; None; 989,834; - | stop | 10/2501 | 1573.77 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g32__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 680 870` | P; 680,870; None; 1159,834; - | stop | 10/1487 | 729.82 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g32__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 680 870` | P; 680,870; None; 1159,834; - | stop | 10/1487 | 733.09 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g32__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 850 850` | P; 850,850; None; 1449,815; - | stop | 10/1421 | 691.85 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g32__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 850 850` | P; 850,850; None; 1449,815; - | stop | 10/1421 | 688.23 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g32__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "黄4", "effective_color": "Y", "hand_cards": ["红2", "红5", "黄3", "绿0", "红1", "黄8", "红5", "黄8", "红9", "红+4"], "countdown_s": 19, "scene": "normal"}`（mt32==mt48: True） | 2157.66 | ✓/✓/✓/✗/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红2", "红5", "红3", "红0", "红1", "红8", "红0", "红5", "红8", "红9", "红0", "红+4"], "countdown_s": 19, "scene": "normal"}`（mt32==mt48: True） | 1311.42 | ✗/✗/✓/✗/✗/✗ |
| 960 | FAIL | `FAIL 未闭合 JSON len=349（重复牌名）prefix='{"top_card":"黄4","effective_color":"Y","hand_cards":["红2","红5","红3","红0","红' tail='红0","红0","红0","红0","红0","红0","红0","红0","'`（mt32==mt48: True） | 3071.7 | —/—/—/—/—/— |

### uno_duo_g33

- 截图：[data/screenshots/game/uno_duo_g33.png](../data/screenshots/game/uno_duo_g33.png)；标注状态：**partial**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：False
- 官方标注：scene=round_end；turn_owner=unknown；gt_action_kind=None；gt_color=None；top_card=unknown；effective_color=unknown；countdown_s=unknown；hand_count=None；hand_cards=[]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `N` | N; None,None; None; None,None; - | stop | 2/2501 | 1499.55 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g33__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `N` | N; None,None; None; None,None; - | stop | 2/2501 | 1461.03 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g33__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `N` | N; None,None; None; None,None; - | stop | 2/1487 | 623.96 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g33__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `N` | N; None,None; None; None,None; - | stop | 2/1487 | 621.92 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g33__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `N` | N; None,None; None; None,None; - | stop | 2/1421 | 574.0 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g33__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `N` | N; None,None; None; None,None; - | stop | 2/1421 | 576.54 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g33__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": [], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 1671.42 | —/—/—/✗/—/— |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红3", "红2", "红3", "红3"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 928.81 | —/—/—/✗/—/— |
| 960 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红10", "红2", "红+4"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 862.04 | —/—/—/✗/—/— |

### uno_duo_g34

- 截图：[data/screenshots/game/uno_duo_g34.png](../data/screenshots/game/uno_duo_g34.png)；标注状态：**partial**（annotated_by=human）；预测解析失败：False；探针解析失败：True；三档轨迹不同：False
- 官方标注：scene=round_end；turn_owner=unknown；gt_action_kind=None；gt_color=None；top_card=unknown；effective_color=unknown；countdown_s=unknown；hand_count=None；hand_cards=[]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `N` | N; None,None; None; None,None; - | stop | 2/2501 | 1451.29 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g34__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `N` | N; None,None; None; None,None; - | stop | 2/2501 | 1462.34 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g34__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `N` | N; None,None; None; None,None; - | stop | 2/1487 | 622.88 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g34__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `N` | N; None,None; None; None,None; - | stop | 2/1487 | 625.82 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g34__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `N` | N; None,None; None; None,None; - | stop | 2/1421 | 590.46 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g34__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `N` | N; None,None; None; None,None; - | stop | 2/1421 | 577.12 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g34__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": [], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 1626.42 | —/—/—/✗/—/— |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": [], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 764.49 | —/—/—/✗/—/— |
| 960 | FAIL | `FAIL 未闭合 JSON len=361（重复牌名）prefix='{"top_card":"unknown","effective_color":"unknown","hand_cards":["红3","红3","' tail='3","红3","红3","红3","红3","红3","红3","红3","红'`（mt32==mt48: True） | 3063.33 | —/—/—/—/—/— |

### uno_duo_g35

- 截图：[data/screenshots/game/uno_duo_g35.png](../data/screenshots/game/uno_duo_g35.png)；标注状态：**partial**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=draw_result；turn_owner=self；gt_action_kind=None；gt_color=None；top_card=万能（变色牌）；effective_color=B；countdown_s=86；hand_count=1；hand_cards=["黄6"]；clickable_boxes=[{"h": 76, "label": "keep_button", "w": 178, "x": 654, "y": 587}, {"h": 76, "label": "play_drawn_button", "w": 175, "x": 882, "y": 587}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 530 840` | P; 530,840; None; 904,806; - | stop | 10/2501 | 1569.34 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g35__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 530 840` | P; 530,840; None; 904,806; - | stop | 10/2501 | 1563.7 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g35__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 580 840` | P; 580,840; None; 989,806; - | stop | 10/1487 | 729.67 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g35__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 580 840` | P; 580,840; None; 989,806; - | stop | 10/1487 | 730.62 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g35__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 500 850` | P; 500,850; None; 852,815; - | stop | 10/1421 | 688.25 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g35__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 500 850` | P; 500,850; None; 852,815; - | stop | 10/1421 | 680.37 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g35__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "黄6", "effective_color": "Y", "hand_cards": ["红5", "红0", "蓝4"], "countdown_s": 126, "scene": "normal"}`（mt32==mt48: True） | 1827.75 | ✗/✗/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "黄6", "effective_color": "Y", "hand_cards": ["红5", "红0", "红4", "红6"], "countdown_s": 126, "scene": "normal"}`（mt32==mt48: True） | 970.48 | ✗/✗/✗/✗/✗/✗ |
| 960 | ok | `{"top_card": "黄6", "effective_color": "Y", "hand_cards": ["红5", "红0", "蓝4"], "countdown_s": 126, "scene": "normal"}`（mt32==mt48: True） | 869.96 | ✗/✗/✗/✗/✗/✗ |

### uno_duo_g36

- 截图：[data/screenshots/game/uno_duo_g36.png](../data/screenshots/game/uno_duo_g36.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=other；turn_owner=opponent；gt_action_kind=N；gt_color=None；top_card=绿1/绿6/绿+2/绿色同色全出牌（并排展示，尚未落入弃牌堆）；effective_color=G；countdown_s=262；hand_count=4；hand_cards=["万能", "红禁止", "黄3", "蓝5"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1554.54 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g36__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/2501 | 1569.48 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g36__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 732.87 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g36__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1487 | 740.79 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g36__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1421 | 687.02 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g36__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 450 850` | P; 450,850; None; 767,815; - | stop | 10/1421 | 686.36 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g36__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红+4", "红0", "黄3", "蓝5"], "countdown_s": 422, "scene": "normal"}`（mt32==mt48: True） | 1944.14 | ✗/✗/✗/✗/✓/✗ |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红1", "红6", "+2", "万能", "红5"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 981.2 | ✗/✗/✗/✗/✗/✗ |
| 960 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红1", "黄6", "红+2", "绿+4", "红5", "蓝5"], "countdown_s": 422, "scene": "normal"}`（mt32==mt48: True） | 1020.68 | ✗/✗/✗/✗/✗/✗ |

### uno_duo_g37

- 截图：[data/screenshots/game/uno_duo_g37.png](../data/screenshots/game/uno_duo_g37.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=self；gt_action_kind=N；gt_color=None；top_card=unknown（同色全出动画中：绿色同色全出牌与绿+2等飞向弃牌堆）；effective_color=G；countdown_s=261；hand_count=4；hand_cards=["万能", "红禁止", "黄3", "蓝5"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1576.76 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g37__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 500 800` | P; 500,800; None; 852,767; - | stop | 10/2501 | 1573.56 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g37__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 520 850` | P; 520,850; None; 887,815; - | stop | 10/1487 | 733.02 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g37__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 520 850` | P; 520,850; None; 887,815; - | stop | 10/1487 | 735.65 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g37__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1421 | 688.49 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g37__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1421 | 688.5 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g37__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "绿+2", "effective_color": "G", "hand_cards": ["红0", "黄3", "蓝5"], "countdown_s": 4, "scene": "normal"}`（mt32==mt48: True） | 1799.79 | ✗/✓/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "绿+2", "effective_color": "G", "hand_cards": ["红3", "黄5", "蓝5"], "countdown_s": 4, "scene": "normal"}`（mt32==mt48: True） | 902.97 | ✗/✓/✗/✗/✗/✗ |
| 960 | ok | `{"top_card": "绿+2", "effective_color": "G", "hand_cards": ["红3", "黄5", "蓝5"], "countdown_s": 421, "scene": "normal"}`（mt32==mt48: True） | 890.51 | ✗/✓/✗/✗/✗/✗ |

### uno_duo_g38

- 截图：[data/screenshots/game/uno_duo_g38.png](../data/screenshots/game/uno_duo_g38.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=self；gt_action_kind=P；gt_color=None；top_card=黄7；effective_color=Y；countdown_s=222；hand_count=6；hand_cards=["红禁止", "黄3", "黄4", "蓝3", "蓝8", "蓝+2"]；clickable_boxes=[{"h": 320, "label": "黄3", "w": 87, "x": 695, "y": 633}, {"h": 370, "label": "黄4", "w": 204, "x": 781, "y": 583}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 720 840` | P; 720,840; None; 1228,806; - | stop | 10/2501 | 1559.62 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g38__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 720 840` | P; 720,840; None; 1228,806; - | stop | 10/2501 | 1569.31 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g38__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 680 840` | P; 680,840; None; 1159,806; - | stop | 10/1487 | 731.47 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g38__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 680 840` | P; 680,840; None; 1159,806; - | stop | 10/1487 | 733.08 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g38__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 680 840` | P; 680,840; None; 1159,806; - | stop | 10/1421 | 686.44 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g38__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 680 840` | P; 680,840; None; 1159,806; - | stop | 10/1421 | 688.94 | ✓ | ✗ | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g38__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红3", "黄4", "蓝3", "蓝8", "蓝+2"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 1899.79 | ✗/✗/✗/✓/✗/✗ |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红3", "黄4", "蓝3", "蓝8", "蓝+2"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 982.83 | ✗/✗/✗/✓/✗/✗ |
| 960 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红3", "黄4", "蓝3", "蓝8", "蓝+2"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 951.06 | ✗/✗/✗/✓/✗/✗ |

### uno_duo_g39

- 截图：[data/screenshots/game/uno_duo_g39.png](../data/screenshots/game/uno_duo_g39.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=animation；turn_owner=opponent；gt_action_kind=N；gt_color=None；top_card=黄4；effective_color=Y；countdown_s=220；hand_count=5；hand_cards=["红禁止", "黄3", "蓝3", "蓝8", "蓝+2"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 480 870` | P; 480,870; None; 818,834; - | stop | 10/2501 | 1567.06 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g39__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 480 870` | P; 480,870; None; 818,834; - | stop | 10/2501 | 1571.71 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g39__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 580 850` | P; 580,850; None; 989,815; - | stop | 10/1487 | 730.44 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g39__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 580 850` | P; 580,850; None; 989,815; - | stop | 10/1487 | 732.78 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g39__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 580 840` | P; 580,840; None; 989,806; - | stop | 10/1421 | 684.57 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g39__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 580 840` | P; 580,840; None; 989,806; - | stop | 10/1421 | 686.08 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g39__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红3", "黄+2"], "countdown_s": 340, "scene": "normal"}`（mt32==mt48: True） | 1814.3 | ✗/✗/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红3", "蓝+2"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 862.59 | ✗/✗/✗/✗/✗/✗ |
| 960 | ok | `{"top_card": "黄4", "effective_color": "Y", "hand_cards": ["红3", "蓝+2"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 809.98 | ✓/✓/✗/✗/✗/✗ |

### uno_duo_g40

- 截图：[data/screenshots/game/uno_duo_g40.png](../data/screenshots/game/uno_duo_g40.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=other；turn_owner=teammate；gt_action_kind=N；gt_color=None；top_card=绿Reverse/绿9/绿色同色全出牌（并排展示，尚未落入弃牌堆）；effective_color=G；countdown_s=212；hand_count=5；hand_cards=["红禁止", "黄3", "蓝3", "蓝8", "蓝+2"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 500 850` | P; 500,850; None; 852,815; - | stop | 10/2501 | 1619.75 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g40__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 500 850` | P; 500,850; None; 852,815; - | stop | 10/2501 | 1566.03 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g40__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 728.32 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g40__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 729.66 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g40__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 580 840` | P; 580,840; None; 989,806; - | stop | 10/1421 | 686.55 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g40__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 580 840` | P; 580,840; None; 989,806; - | stop | 10/1421 | 684.19 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g40__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红0", "黄3", "蓝3", "蓝8", "蓝+2"], "countdown_s": 332, "scene": "normal"}`（mt32==mt48: True） | 1921.25 | ✗/✗/✗/✗/✓/✗ |
| 1024 | ok | `{"top_card": "红3", "effective_color": "R", "hand_cards": ["红0", "黄3", "蓝8", "蓝+2"], "countdown_s": 33, "scene": "normal"}`（mt32==mt48: True） | 978.29 | ✗/✗/✗/✗/✗/✗ |
| 960 | ok | `{"top_card": "红3", "effective_color": "R", "hand_cards": ["红3", "黄3", "蓝8", "蓝+2"], "countdown_s": 3, "scene": "normal"}`（mt32==mt48: True） | 898.13 | ✗/✗/✗/✗/✗/✗ |

### uno_duo_g41

- 截图：[data/screenshots/game/uno_duo_g41.png](../data/screenshots/game/uno_duo_g41.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=opponent；gt_action_kind=N；gt_color=None；top_card=绿色同色全出牌（同色全出落堆后顶牌）；effective_color=G；countdown_s=211；hand_count=5；hand_cards=["红禁止", "黄3", "蓝3", "蓝8", "蓝+2"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 490 840` | P; 490,840; None; 835,806; - | stop | 10/2501 | 1579.21 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g41__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 490 840` | P; 490,840; None; 835,806; - | stop | 10/2501 | 1579.97 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g41__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 731.99 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g41__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 480 840` | P; 480,840; None; 818,806; - | stop | 10/1487 | 732.84 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g41__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 380 840` | P; 380,840; None; 648,806; - | stop | 10/1421 | 691.34 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g41__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 380 840` | P; 380,840; None; 648,806; - | stop | 10/1421 | 687.73 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g41__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "红0", "effective_color": "R", "hand_cards": ["红0", "黄3", "蓝3", "蓝8", "蓝+2"], "countdown_s": 331, "scene": "normal"}`（mt32==mt48: True） | 1941.42 | ✗/✗/✗/✓/✓/✗ |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红0", "黄3", "红3", "蓝8", "蓝+2"], "countdown_s": null, "scene": "normal"}`（mt32==mt48: True） | 977.5 | ✗/✗/✗/✓/✓/✗ |
| 960 | ok | `{"top_card": "红3", "effective_color": "R", "hand_cards": ["红3", "黄3", "红8", "蓝+2"], "countdown_s": 331, "scene": "normal"}`（mt32==mt48: True） | 934.28 | ✗/✗/✗/✓/✗/✗ |

### uno_duo_g42

- 截图：[data/screenshots/game/uno_duo_g42.png](../data/screenshots/game/uno_duo_g42.png)；标注状态：**partial**（annotated_by=human）；预测解析失败：False；探针解析失败：False；三档轨迹不同：False
- 官方标注：scene=challenge_prompt；turn_owner=self；gt_action_kind=None；gt_color=None；top_card=万能+4；effective_color=Y；countdown_s=234；hand_count=2；hand_cards=["红禁止", "黄3"]；clickable_boxes=[{"h": 70, "label": "accept_draw_button", "w": 264, "x": 508, "y": 650}, {"h": 70, "label": "challenge_button", "w": 264, "x": 938, "y": 650}]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `D` | D; None,None; None; None,None; - | stop | 2/2501 | 1459.81 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g42__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `D` | D; None,None; None; None,None; - | stop | 2/2501 | 1468.56 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g42__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `D` | D; None,None; None; None,None; - | stop | 2/1487 | 624.03 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g42__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `D` | D; None,None; None; None,None; - | stop | 2/1487 | 632.71 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g42__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `D` | D; None,None; None; None,None; - | stop | 2/1421 | 586.15 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g42__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `D` | D; None,None; None; None,None; - | stop | 2/1421 | 582.42 | — | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g42__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "unknown", "effective_color": "B", "hand_cards": ["红6", "红9", "黄4", "红9", "绿+4"], "countdown_s": null, "scene": "draw_penalty"}`（mt32==mt48: True） | 1896.95 | ✗/✗/✗/✗/✗/✗ |
| 1024 | ok | `{"top_card": "unknown", "effective_color": "B", "hand_cards": ["红3"], "countdown_s": null, "scene": "draw_penalty"}`（mt32==mt48: True） | 801.68 | ✗/✗/✗/✗/✗/✗ |
| 960 | ok | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红3"], "countdown_s": null, "scene": "draw_penalty"}`（mt32==mt48: True） | 763.93 | ✗/✗/✗/✗/✗/✗ |

### uno_duo_g43

- 截图：[data/screenshots/game/uno_duo_g43.png](../data/screenshots/game/uno_duo_g43.png)；标注状态：**complete**（annotated_by=human）；预测解析失败：False；探针解析失败：True；三档轨迹不同：True
- 官方标注：scene=normal；turn_owner=opponent；gt_action_kind=N；gt_color=None；top_card=黄6；effective_color=Y；countdown_s=46；hand_count=1；hand_cards=["绿3"]；clickable_boxes=[]

| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |
|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| original_mt32 | original | 32 | 1706×960 | `P 520 870` | P; 520,870; None; 887,834; - | stop | 10/2501 | 1569.42 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g43__original_mt32.png) |
| original_mt48 | original | 48 | 1706×960 | `P 520 870` | P; 520,870; None; 887,834; - | stop | 10/2501 | 1566.42 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g43__original_mt48.png) |
| 1024_mt32 | 1024 | 32 | 1024×576 | `P 500 850` | P; 500,850; None; 852,815; - | stop | 10/1487 | 735.93 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g43__1024_mt32.png) |
| 1024_mt48 | 1024 | 48 | 1024×576 | `P 500 850` | P; 500,850; None; 852,815; - | stop | 10/1487 | 731.3 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g43__1024_mt48.png) |
| 960_mt32 | 960 | 32 | 960×540 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1421 | 699.42 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g43__960_mt32.png) |
| 960_mt48 | 960 | 48 | 960×540 | `P 520 840` | P; 520,840; None; 887,806; - | stop | 10/1421 | 684.37 | ✗ | — | [overlay](../data/overlays/game_duo_screening_20261218_v2/uno_duo_g43__960_mt48.png) |

| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |
|:--|:--|:--|--:|:--|
| original | ok | `{"top_card": "绿3", "effective_color": "G", "hand_cards": ["红5", "黄0", "绿9", "蓝0", "蓝4", "蓝4"], "countdown_s": 46, "scene": "normal"}`（mt32==mt48: True） | 1965.13 | ✗/✗/✓/✓/✗/✗ |
| 1024 | FAIL | `FAIL 未闭合 JSON len=361（重复牌名）prefix='{"top_card":"unknown","effective_color":"unknown","hand_cards":["红3","红3","' tail='3","红3","红3","红3","红3","红3","红3","红3","红'`（mt32==mt48: True） | 3127.76 | —/—/—/—/—/— |
| 960 | ok | `{"top_card": "绿6", "effective_color": "G", "hand_cards": ["红5", "黄9", "绿9", "蓝0", "红4"], "countdown_s": 46, "scene": "normal"}`（mt32==mt48: True） | 949.92 | ✗/✗/✓/✓/✗/✗ |

## 7. 测量限制与数据缺口

- 官方标注已写入（complete=36 / partial=7）：动作类型、坐标命中、探针拆解指标已可计算（见 §0/§5）；partial 记录 uno_duo_g10, uno_duo_g29, uno_duo_g30, uno_duo_g33, uno_duo_g34, uno_duo_g35, uno_duo_g42 的缺失字段不计分（动作类型计分分母 36）。当前确定 `gt_color` 样本数=0，选色准确率为 n/a；UP/PC/UPC/C 官方样本数=0。
- 探针行缺少 `finish_reason` / `completion_tokens` 字段（仅动作预测行有）；无法精确确认失败探针是否 `finish_reason=length`。
- 数据集为 43 张 screening 截图；覆盖场景仍有限（见 `docs/DATA_COLLECTION_CHECKLIST.md`），不能代表所有 UI 状态/手牌数量区间。
- max_tokens 32 与 48 原始输出逐条相同 129/129；当前数据下更长 max_tokens 未带来额外信息，可能在更长输出/复杂动作场景才体现差异。
- 960 档动作预测存在格式退化与探针更多失败；其延迟最低但协议合规率最低，不能仅凭速度选择分辨率。

## 8. 机器可读产物

- `runs/model_error_analysis_20261218_v2/per_image.jsonl`：逐图逐 variant 的原始输出、解析结果、finish_reason、坐标、token、延迟、overlay 路径、探针原始 JSON。
- `runs/model_error_analysis_20261218_v2/probe_failures.jsonl`：全部 30 条探针解析失败行及重复 token 统计。
- `runs/model_error_analysis_20261218_v2/summary.json`：本报告全部聚合统计、官方标注准确率（`official_metrics`）与逐图官方对照字段。

## 9. 官方标注后各指标状态（GO/NO-GO 对照）

| 指标 | 当前值（§7.4 目标） | 状态 |
|:--|:--|:--|
| 各档 P95 延迟（动作） | 1024_mt32 P95 737.8 ms；1024_mt48 P95 739.1 ms；960_mt32 P95 695.6 ms；960_mt48 P95 695.8 ms；original_mt32 P95 1586.0 ms；original_mt48 P95 1676.3 ms（≤2500 ms） | PASS |
| 协议合规率（仅语法，不等同动作合法率） | original_mt32=100.0% (43/43)；original_mt48=100.0% (43/43)；1024_mt32=100.0% (43/43)；1024_mt48=100.0% (43/43)；960_mt32=90.7% (39/43)；960_mt48=90.7% (39/43) | 语法≥90% |
| 动作类型准确率（§7.4 要求动作合法率 ≥90%；合法率尚无独立自动判定，此处为严格动作 kind 匹配，n=36） | 1024_mt32=16.7% (36)；1024_mt48=16.7% (36)；960_mt32=11.1% (36)；960_mt48=11.1% (36)；original_mt32=16.7% (36)；original_mt48=16.7% (36) | FAIL |
| 选色准确率 | n/a（无 PC/UPC/C 且 gt_color 明确样本） | 未测 |
| 坐标命中率（≥98%；仅 6 个可计分坐标样本） | 1024_mt32=50.0% (6)；1024_mt48=50.0% (6)；960_mt32=33.3% (6)；960_mt48=33.3% (6)；original_mt32=50.0% (6)；original_mt48=50.0% (6) | FAIL |
| 顶牌识别率（≥95%） | 1024_mt32=9.7% (31)；1024_mt48=9.7% (31)；960_mt32=13.3% (30)；960_mt48=13.3% (30)；original_mt32=12.1% (33)；original_mt48=12.1% (33) | FAIL |
| 有效颜色识别率（≥95%） | 1024_mt32=41.7% (36)；1024_mt48=41.7% (36)；960_mt32=45.7% (35)；960_mt48=45.7% (35)；original_mt32=47.4% (38)；original_mt48=47.4% (38) | FAIL |
| 残局倒计时识别率（≥95%） | 1024_mt32=22.2% (36)；1024_mt48=22.2% (36)；960_mt32=25.7% (35)；960_mt48=25.7% (35)；original_mt32=34.2% (38)；original_mt48=34.2% (38) | FAIL |
| 关键手牌 exact 拆解识别率（≥95%） | 1024_mt32=0.0% (36)；1024_mt48=0.0% (36)；960_mt32=0.0% (35)；960_mt48=0.0% (35)；original_mt32=2.6% (38)；original_mt48=2.6% (38) | FAIL |
| UI 状态识别率（≥98%） | 1024_mt32=31.6% (38)；1024_mt48=31.6% (38)；960_mt32=36.1% (36)；960_mt48=36.1% (36)；original_mt32=35.0% (40)；original_mt48=35.0% (40) | FAIL |
| 手牌张数准确率 | 1024_mt32=58.3% (36)；1024_mt48=58.3% (36)；960_mt32=45.7% (35)；960_mt48=45.7% (35)；original_mt32=50.0% (38)；original_mt48=50.0% (38) | 未达/仅参考 |

结论：阶段一量化验收门槛（§7.4）**未通过**；依据 PROJECT_SPEC §7 “前一阶段未达标不进入下一阶段”与 §1.3 止损条款，不应直接进入阶段二桌面点击验证。下一步应优先修复识别/动作策略（或按 §1.3 评估云端非思考极速视觉 API 后端），并补充真实样本（尤其 PC/UP/UPC/C、更多 UI 状态与高重叠手牌）。

