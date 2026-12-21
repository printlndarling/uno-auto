# DeepSeek 视觉离线评测报告（2026-12-18）

## 1. 结论摘要

- 模型：`commandcode/deepseek/deepseek-v4.1-flash-fast`，经用户指定 commandcode 网关 `http://127.0.0.1:3425`；正式评测使用 **Responses API `/v1/responses` + `reasoning.effort=none`**，全部 172 次请求 `reasoning_tokens=0`，确认 Thinking 关闭（Chat Completions 路径 preflight 未能关闭，见 §7）。
- 4 个 arm × 43 张 = 172 次正式请求；全部 HTTP 200、无错误/截断/自动重试。
- 动作类型准确率（n=36 人工 GT）：tuned 80.6% (29/36)，v1.50 19.4% (7/36)；多数类全 N 基线 75.0% (27/36)。tuned 略高于多数类基线，但预测高度坍缩为 N（36 条计分中 34 条 N），P recall 33.3%、D recall 0.0%，不能视为已具备可靠出牌/摸牌决策能力。
- 协议合规率（43 张）：tuned 100.0% (43/43)，v1.50 100.0% (43/43)。
- 坐标命中率（n=6 可点击正例）：tuned 33.3% (2/6)，v1.50 100.0% (6/6)。
- State probe 严格口径：tuned 顶牌 61.1% (22/36)、有效颜色 73.2% (30/41)、倒计时 100.0% (41/41)、UI 79.1% (34/43)、手牌张数 95.1% (39/41)、关键手牌 exact 90.0% (36/40)；v1.50 顶牌 50.0% (18/36)、有效颜色 65.9% (27/41)、倒计时 56.1% (23/41)、UI 34.9% (15/43)、手牌张数 92.7% (38/41)、关键手牌 exact 67.5% (27/40)。
- 延迟（端到端 total_ms，43 次）：action_tuned P50/P95 = 5408/32935 ms；probe_tuned P50/P95 = 5430/6482 ms。
- 估算费用：正式 172 次请求网关价 $0.034694（官方 Flash peak 保守价 $0.063913）；含 preflight 共网关 $0.035072 / 官方保守 $0.064631，远低于 $4 soft stop / $5 hard cap。

**判定：** 按冻结 Phase 1 门槛，协议合规率 100% 达标；牌面拆解四项中仅倒计时（tuned 100%）达标，顶牌/有效颜色/关键手牌 exact 和 UI 状态均未达门槛，坐标命中率 tuned 33.3%（v1.50 6/6 但动作类型大量错误）未达 98%。动作类型 tuned 80.6% 仅略高于 75% 多数类基线且主要靠全 N 预测，P/D 识别能力仍不足。延迟为远端 API 网络耗时，不能与本地 2.5s P95 直接等价比较，且 action_tuned 出现显著长尾（见 §5）。总体不足以进入真实游戏自动操作阶段；是否继续探索由用户决定。本评测未启动游戏、未做任何自动操作。

## 2. 数据、Prompt 与评测口径

- 数据：`data/screenshots/game/uno_duo_g01.png..g43.png` 原始 43 张 1706×960 PNG，不裁剪、不改写。
- GT：`data/annotations/annotations.jsonl` 全部 43 条 `annotated_by="human"`；SHA256 校验结果见 §8。
- 动作评分：仅 `gt_action_kind` 为 P/D/N 的 36 条计分（6 P、3 D、27 N）；7 条 partial 不纳入动作类型/坐标分母，但纳入协议合规与 probe 可计分字段。
- Prompt：v1.50 与 tuned 的 system/probe 原文逐字保存于实验目录；未针对 DeepSeek 调参。
- 采样：`temperature=0.0, top_p=1.0, max_output_tokens=32(action)/512(probe), stream=true, store=false`，每请求只发一次、`max_retries=0`。
- 思考关闭：`reasoning:{"effort":"none"}`；逐请求校验 `reasoning_tokens==0` 且原始 SSE 中无 reasoning delta。

## 3. 动作评测结果

| Arm | 协议合规 | 动作正确 | 多数类基线 | P recall | D recall | N recall | P precision | D precision | N precision | 坐标命中 |
|---|---|---|---|---|---|---|---|---|---|---|
| action_tuned | 100.0% (43/43) | 80.6% (29/36) | 75.0% (27/36) | 33.3% | 0.0% | 100.0% | 100.0% | n/a | 79.4% | 33.3% (2/6) |
| action_v150 | 100.0% (43/43) | 19.4% (7/36) | 75.0% (27/36) | 83.3% | 0.0% | 7.4% | 35.7% | 0.0% | 100.0% | 100.0% (6/6) |

- 坐标命中率口径：按 GT 为可点击动作且该行预测出坐标并落入人工标注 clickable_boxes 计分；action_v150 的 6/6 坐标命中中，有 1 张图像（g11）动作类型预测为 PC 而非 GT 的 P，且其对大量 GT=N 的图像也输出坐标（未计分）。因此坐标命中率高不等于动作选择正确。
- 选色正例为 0，选色准确率不可评分。

### action_tuned

- 预测分布（全 43）：`{'N': 41, 'P': 2}`；计分 36 条预测：`{'N': 34, 'P': 2}`；7 条 partial 预测：`{'N': 7}`。
- 混淆矩阵（GT->预测，计分 36）：`{'D->N': 3, 'N->N': 27, 'P->N': 4, 'P->P': 2}`。
- 错误样本（7）：uno_duo_g05, uno_duo_g09, uno_duo_g11, uno_duo_g12, uno_duo_g17, uno_duo_g19, uno_duo_g22
- 坐标命中样本：uno_duo_g28, uno_duo_g38 / 可计分 ['uno_duo_g11', 'uno_duo_g12', 'uno_duo_g17', 'uno_duo_g22', 'uno_duo_g28', 'uno_duo_g38']。
- 协议解析失败：无；截断/未完成 0。

### action_v150

- 预测分布（全 43）：`{'PC': 18, 'P': 16, 'N': 6, 'UP': 1, 'D': 2}`；计分 36 条预测：`{'PC': 17, 'P': 14, 'N': 2, 'UP': 1, 'D': 2}`；7 条 partial 预测：`{'PC': 1, 'P': 2, 'N': 4}`。
- 混淆矩阵（GT->预测，计分 36）：`{'D->P': 1, 'D->PC': 1, 'D->UP': 1, 'N->D': 2, 'N->N': 2, 'N->P': 8, 'N->PC': 15, 'P->P': 5, 'P->PC': 1}`。
- 错误样本（29）：uno_duo_g01, uno_duo_g02, uno_duo_g03, uno_duo_g05, uno_duo_g06, uno_duo_g07, uno_duo_g08, uno_duo_g09, uno_duo_g11, uno_duo_g13, uno_duo_g14, uno_duo_g15, uno_duo_g16, uno_duo_g18, uno_duo_g19, uno_duo_g20, uno_duo_g21, uno_duo_g23, uno_duo_g24, uno_duo_g25, uno_duo_g26, uno_duo_g27, uno_duo_g31, uno_duo_g32, uno_duo_g36, uno_duo_g37, uno_duo_g39, uno_duo_g40, uno_duo_g41
- 坐标命中样本：uno_duo_g11, uno_duo_g12, uno_duo_g17, uno_duo_g22, uno_duo_g28, uno_duo_g38 / 可计分 ['uno_duo_g11', 'uno_duo_g12', 'uno_duo_g17', 'uno_duo_g22', 'uno_duo_g28', 'uno_duo_g38']。
- 协议解析失败：无；截断/未完成 0。

### 动作错误明细

| Arm | Image | GT | Pred | Scene | Raw output | Coord hit | Parse note |
|---|---|---|---|---|---|---|---|
| action_tuned | uno_duo_g05 | D | N | uno_two_cards | `N` | None |  |
| action_tuned | uno_duo_g09 | D | N | normal | `N` | None |  |
| action_tuned | uno_duo_g11 | P | N | normal | `N` | False |  |
| action_tuned | uno_duo_g12 | P | N | normal | `N` | False |  |
| action_tuned | uno_duo_g17 | P | N | normal | `N` | False |  |
| action_tuned | uno_duo_g19 | D | N | plus2_stack | `N` | None |  |
| action_tuned | uno_duo_g22 | P | N | normal | `N` | False |  |
| action_v150 | uno_duo_g01 | N | PC | animation | `PC 650 850 G` | None |  |
| action_v150 | uno_duo_g02 | N | P | animation | `P 620 880` | None |  |
| action_v150 | uno_duo_g03 | N | P | uno_two_cards | `P 590 850` | None |  |
| action_v150 | uno_duo_g05 | D | UP | uno_two_cards | `UP 490 850` | None |  |
| action_v150 | uno_duo_g06 | N | PC | normal | `PC 600 850 G` | None |  |
| action_v150 | uno_duo_g07 | N | P | normal | `P 600 850` | None |  |
| action_v150 | uno_duo_g08 | N | P | normal | `P 590 880` | None |  |
| action_v150 | uno_duo_g09 | D | P | normal | `P 600 850` | None |  |
| action_v150 | uno_duo_g11 | P | PC | normal | `PC 500 720 Y` | True |  |
| action_v150 | uno_duo_g13 | N | PC | normal | `PC 600 850 Y` | None |  |
| action_v150 | uno_duo_g14 | N | PC | animation | `PC 640 880 Y` | None |  |
| action_v150 | uno_duo_g15 | N | PC | animation | `PC 600 850 Y` | None |  |
| action_v150 | uno_duo_g16 | N | D | animation | `D` | None |  |
| action_v150 | uno_duo_g18 | N | PC | animation | `PC 500 850 R` | None |  |
| action_v150 | uno_duo_g19 | D | PC | plus2_stack | `PC 600 720 R` | None |  |
| action_v150 | uno_duo_g20 | N | P | normal | `P 540 800` | None |  |
| action_v150 | uno_duo_g21 | N | D | animation | `D` | None |  |
| action_v150 | uno_duo_g23 | N | PC | animation | `PC 610 880 Y` | None |  |
| action_v150 | uno_duo_g24 | N | P | animation | `P 480 850` | None |  |
| action_v150 | uno_duo_g25 | N | P | animation | `P 600 880` | None |  |
| action_v150 | uno_duo_g26 | N | PC | animation | `PC 620 880 Y` | None |  |
| action_v150 | uno_duo_g27 | N | PC | animation | `PC 600 850 Y` | None |  |
| action_v150 | uno_duo_g31 | N | PC | normal | `PC 760 900 B` | None |  |
| action_v150 | uno_duo_g32 | N | PC | animation | `PC 760 880 B` | None |  |
| action_v150 | uno_duo_g36 | N | PC | other | `PC 620 880 Y` | None |  |
| action_v150 | uno_duo_g37 | N | PC | animation | `PC 470 760 R` | None |  |
| action_v150 | uno_duo_g39 | N | P | animation | `P 650 850` | None |  |
| action_v150 | uno_duo_g40 | N | PC | other | `PC 630 880 B` | None |  |
| action_v150 | uno_duo_g41 | N | PC | normal | `PC 630 850 B` | None |  |

## 4. State Probe 评测结果（严格口径，未解析计错）

| 指标 | tuned 严格 | tuned 仅解析 | v1.50 严格 | v1.50 仅解析 | 门槛 |
|---|---|---|---|---|---|
| 顶牌 exact | 61.1% (22/36) | 61.1% (22/36) | 50.0% (18/36) | 50.0% (18/36) | ≥95% |
| 顶牌 exact（canonical GT 子集） | 71.0% (22/31) | 71.0% (22/31) | 58.1% (18/31) | 58.1% (18/31) | — |
| 有效颜色 | 73.2% (30/41) | 73.2% (30/41) | 65.9% (27/41) | 65.9% (27/41) | ≥95% |
| 倒计时（秒） | 100.0% (41/41) | 100.0% (41/41) | 56.1% (23/41) | 56.1% (23/41) | ≥95% |
| UI 状态 | 79.1% (34/43) | 79.1% (34/43) | 34.9% (15/43) | 34.9% (15/43) | ≥98% |
| 手牌张数 | 95.1% (39/41) | 95.1% (39/41) | 92.7% (38/41) | 92.7% (38/41) | 辅助 |
| 关键手牌 exact multiset | 90.0% (36/40) | 90.0% (36/40) | 67.5% (27/40) | 67.5% (27/40) | ≥95% |
| Probe JSON 解析率 | 100.0% (43/43) | — | 100.0% (43/43) | — | — |
| 关键手牌 recall/precision（严格） | (0.9547, 0.9675) | (0.9547, 0.9675) | (0.8963, 0.903) | (0.8963, 0.903) | — |

- tuned 解析失败：无；v1.50 解析失败：无。
- tuned / v1.50 输出 scene 分布：`{'animation': 18, 'normal': 16, 'uno_two_cards': 1, 'draw_result': 3, 'challenge_prompt': 2, 'round_end': 2, 'other': 1}` / `{'normal': 39, 'color_select': 2, 'draw_penalty': 1, 'uno_two_cards': 1}`。

## 5. 延迟、Token 与成本

延迟为客户端流式实时计时：`headers_ms`=收到响应头，`ttft_content_ms`=首个文本内容 delta，`total_ms`=流结束/`response.completed`。

| Arm | P50 total | P95 total | P99 total | 均值 total | P50 TTFT | P95 TTFT | P50 headers |
|---|---|---|---|---|---|---|---|
| action_tuned | 5408 | 32935 | 127623 | 11942 | 5368 | 32531 | 3022 |
| probe_tuned | 5430 | 6482 | 8070 | 5317 | 5236 | 6233 | 3021 |
| action_v150 | 5364 | 6786 | 8268 | 5390 | 5314 | 6717 | 3023 |
| probe_v150 | 5377 | 6203 | 6797 | 5210 | 5173 | 5996 | 3024 |

- **延迟长尾说明**：action_tuned 的前 7 次请求（g01–g07）出现 6.8–191.3s 的长尾（其中 g07 191.3s、g06 39.7s、g03 34.5s），随后 g08–g43 的 36 次恢复正常，P50/P95 = 5238/6580 ms、均值 5302 ms、最大 10394 ms。全部请求均为 HTTP 200 且内容只有 1 个 token，无自动重试；长尾原因未进一步定位（可能为上游排队/冷启动），但已如实保留全部原始延迟记录。
- 所有 arm 的 `headers_ms` P50 约 3.0s，`ttft_content_ms` 约 5.1–5.4s，说明主要延迟来自网关/远端首 token 前等待，而非生成阶段。

| Arm | Prompt tokens 均值/总 | Completion tokens 均值/总 | Reasoning tokens | 网关成本 USD | 官方 peak 成本 USD |
|---|---|---|---|---|---|
| action_tuned | 1760.0 / 75680 | 1.2 / 51 | 0 | 0.008268 | 0.014862 |
| probe_tuned | 1409.0 / 60587 | 39.5 / 1700 | 0 | 0.009132 | 0.017055 |
| action_v150 | 1810.0 / 77830 | 4.7 / 201 | 0 | 0.008699 | 0.015687 |
| probe_v150 | 1107.0 / 47601 | 39.3 / 1690 | 0 | 0.008596 | 0.016308 |

- 合计正式请求：网关 $0.034694，官方 peak 保守 $0.063913。
- Preflight 9 次（参数探测，全部保存原始响应，不计入正式指标）：网关 $0.000377，官方保守 $0.000718。
- 总计（含 preflight）：网关 $0.035072，官方保守 $0.064631；预算上限 $4 soft stop / $5 hard cap，未触发。

## 6. 与本地 Qwen3-VL-4B 基线对照

| 模型/Prompt | 协议合规 | 动作准确率 | 坐标命中 | probe 顶牌 | 有效颜色 | 倒计时 | UI | 手牌张数 | 关键手牌 exact | 延迟 P50/P95 ms |
|---|---|---|---|---|---|---|---|---|---|---|
| Qwen3-VL-4B v1.50 | 100.0% | 16.7% (6/36) | 50.0% (3/6) | 8.3% (3/36) | 36.6% (15/41) | 19.5% (8/41) | 27.9% (12/43) | 51.2% (21/41) | 0.0% (0/40) | 783/796 |
| Qwen3-VL-4B tuned | 100.0% | 72.2% (26/36) | 16.7% (1/6) | 19.4% (7/36) | 31.7% (13/41) | 53.7% (22/41) | 62.8% (27/43) | 48.8% (20/41) | 2.5% (1/40) | 661/776 |
| DeepSeek Flash tuned | 100.0% | 80.6% (29/36) | 33.3% (2/6) | 61.1% (22/36) | 73.2% (30/41) | 100.0% (41/41) | 79.1% (34/43) | 95.1% (39/41) | 90.0% (36/40) | 5408/32935 |
| DeepSeek Flash v1.50 | 100.0% | 19.4% (7/36) | 100.0% (6/6) | 50.0% (18/36) | 65.9% (27/41) | 56.1% (23/41) | 34.9% (15/43) | 92.7% (38/41) | 67.5% (27/40) | 5364/6786 |

注：本地 Qwen 延迟为同机本地推理；DeepSeek 为经本机 commandcode 网关转发到远端官方 API 的端到端网络耗时，二者不可直接按同一延迟门槛等价比较。

## 7. Thinking 关闭与 Preflight 记录

- 首次尝试使用 `/v1/chat/completions` + `reasoning_effort:none` + `thinking.type:disabled`，返回 200 但 usage `reasoning_tokens=19`、SSE 含 reasoning 文本；已归档到 `preflight/first_attempt_*`，**未计入正式结果**。
- 随后 8 次文字 preflight 证明 Chat Completions 下多种参数（reasoning_effort none/off、thinking disabled、thinking_budget 0、enable_thinking false）仍产生 6–16 reasoning tokens。
- 改用 `/v1/responses` 且 `reasoning:{"effort":"none"}` 后，流式与非流式 preflight 均 `reasoning_tokens=0`；正式 172 次请求全部 `reasoning_tokens=0`。
- 所有 preflight 原始响应及费用汇总保存在 `preflight/`，见 `preflight_summary.json`。

## 8. 数据完整性与实验产物

- 标注 SHA256：`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`（预期 `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`），匹配：**True**；43 条均为 human。
- 原始截图校验：172 条记录图像 SHA 与当前文件比对，不一致 0 个。
- 原始 SSE 文件：172 个；SHA 不一致 0 个。
- 请求状态：error/非200 0；reasoning_tokens 非零 0；重复 key 0。

实验目录 `runs/game_duo_deepseek_v4flash_20261218_v1/` 内容：
- `requests.jsonl`：172 条完整逐请求记录（原始内容、解析结果、延迟、usage、成本、累计成本）
- `raw/`：172 个原始 SSE 响应文件（原始字节，不重写）
- `eval_script.py`、`run_metadata.json`、`system_prompt_*.txt`、`probe_prompt_*.txt`、`status.json`
- `preflight/`：9 次 preflight 原始响应与 `preflight_summary.json`
- `summary.json`：机器可读完整统计；`analysis_tables.json`：延迟/Token/成本表

## 9. 限制与声明

- 本评测仅离线发送 43 张人工标注截图至用户指定 commandcode/DeepSeek 路由；未启动游戏、未执行任何点击/出牌/挂机等自动操作，未进入 Phase 2/3。
- 未修改原始截图、人工标注、GT、PROJECT_SPEC、既有历史实验与既有文档。
- 费用基于网关 `/v1/models` 返回单价与 DeepSeek 官方 Flash peak 单价双口径估算，非账单对账结果；实际以官方对账为准。
- 样本量小（动作计分 36，坐标正例仅 6，选色正例 0），P/D 类别指标置信区间宽；选色准确率不可评分。
- 本地 Qwen 基线动作多数类基线 75.0% 与坐标/拆解门槛均沿用冻结 Phase 1 口径，未放宽。

