# Track A v1 离线评测报告（2026-12-19）

## 1. 冻结与零泄漏审计

- 冻结 gold 43 帧：`data/annotations/annotations.jsonl`
- SHA256 评测前：`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`
- SHA256 评测后：`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`（匹配预期：**True**）
- 43 条均为 `annotated_by=human`；本轮未改写任何冻结 GT / 截图 / 协议 / 历史 runs。
- r02 holdout 107 帧从未参与训练/验证；仅使用 DeepSeek silver-label 做一致性对照，不作为人工 GT。

## 2. Gold-43 严格口径指标（Track A v1 全链路）

| 指标 | 严格得分 | 正确/计分 | 说明 |
|---|---|---|---|
| 协议合规率 | 100.0% | 43/43 | 43 帧全部 |
| 顶牌 exact | 38.9% | 14/36 | 严格 definite GT；多卡串计错 |
| 顶牌 exact（剔除 g07/g09 人工 6/9 笔误） | 41.2% | 14/34 | g07/g09 为已知人工 GT 笔误，源文件未改 |
| 有效颜色 | 100.0% | 41/41 | GT definite 且属于 R/Y/G/B |
| UI 状态 | 79.1% | 34/43 | scene exact |
| 手牌张数 | 100.0% | 41/41 | int GT |
| 关键手牌 exact multiset | 77.5% | 31/40 | 仅 hand_cards_complete=true 且非空 |
| 动作类型准确率 | 94.4% | 34/36 | 36 条完整动作 GT |
| 多数类全 N 基线 | 75.0% | 27/36 | 参考 |
| 坐标命中率 | 100.0% | 6/6 | 6 条可点击 GT 正例 |

- 动作预测分布（计分 36）：`{'D': 1, 'N': 28, 'P': 7}`；混淆：`{'D->D': 1, 'D->N': 1, 'D->P': 1, 'N->N': 27, 'P->P': 6}`
- 动作 per-kind：`{'D': {'n': 3, 'correct': 1, 'recall': 0.3333}, 'N': {'n': 27, 'correct': 27, 'recall': 1.0}, 'P': {'n': 6, 'correct': 6, 'recall': 1.0}}`
- 关键手牌 mean recall/precision：`0.9107` / `0.9107`
- 手牌分桶（≤6）：`{'n': 36, 'exact': 30, 'hc_n': 36, 'hc_ok': 36, 'accuracy': 0.8333, 'hand_count_accuracy': 1.0}`
- 手牌分桶（7+）：`{'n': 4, 'exact': 1, 'hc_n': 4, 'hc_ok': 4, 'accuracy': 0.25, 'hand_count_accuracy': 1.0}`
- 错误明细：顶牌 22 张，手牌 9 张，动作/坐标/协议 2 张

### Gold 错误列表

- 顶牌错误：`uno_duo_g02, uno_duo_g05, uno_duo_g07, uno_duo_g09, uno_duo_g10, uno_duo_g11, uno_duo_g12, uno_duo_g16, uno_duo_g17, uno_duo_g20, uno_duo_g22, uno_duo_g27, uno_duo_g29, uno_duo_g30, uno_duo_g32, uno_duo_g35, uno_duo_g36, uno_duo_g37, uno_duo_g40, uno_duo_g41, uno_duo_g42, uno_duo_g43`
- 手牌错误：`uno_duo_g12, uno_duo_g22, uno_duo_g23, uno_duo_g28, uno_duo_g30, uno_duo_g31, uno_duo_g32, uno_duo_g39, uno_duo_g42`
- 动作错误：`uno_duo_g05, uno_duo_g09`

## 3. 全模型横向对比（Gold-43 严格口径）

| 模型/链路 | 协议 | 动作 | 坐标命中 | 顶牌 | 有效颜色 | UI | 手牌张数 | 关键手牌 exact | 延迟 P50/P95 ms |
|---|---|---|---|---|---|---|---|---|---|
| Qwen3-VL-4B 整图 v1.50 | 100.0% (43/43) | 16.7% (6/36) | 50.0% (3/6) | 8.3% (3/36) | 36.6% (15/41) | 27.9% (12/43) | 51.2% (21/41) | 0.0% (0/40) | 783/796 |
| Qwen3-VL-4B 整图 tuned | 100.0% (43/43) | 72.2% (26/36) | 16.7% (1/6) | 19.4% (7/36) | 31.7% (13/41) | 62.8% (27/43) | 48.8% (20/41) | 2.5% (1/40) | 661/776 |
| Qwen3-VL-4B ROI probe | n/a | n/a | n/a | 41.7% (15/36) | n/a | n/a | 87.8% (36/41) | 72.5% (29/40) | 1060.1/1188.7 (combined) |
| DeepSeek Flash 整图 v1.50 | 100.0% (43/43) | 19.4% (7/36) | 100.0% (6/6) | 50.0% (18/36) | 65.9% (27/41) | 34.9% (15/43) | 92.7% (38/41) | 67.5% (27/40) | 5364/6786 |
| DeepSeek Flash 整图 tuned | 100.0% (43/43) | 80.6% (29/36) | 33.3% (2/6) | 61.1% (22/36) | 73.2% (30/41) | 79.1% (34/43) | 95.1% (39/41) | 90.0% (36/40) | 5408/32935 (action) |
| **Track A v1 全链路（本地 RTX 5060）** | 100.0% (43/43) | 94.4% (34/36) | 100.0% (6/6) | 38.9% (14/36) | 100.0% (41/41) | 79.1% (34/43) | 100.0% (41/41) | 77.5% (31/40) | 50.3/53.7 (compute); 86.0/91.9 (+PNG) |

- 说明：Qwen3-VL-4B ROI 仅跑了 top-card / hand 两个纯识别 arm，未评动作/有效颜色/UI/协议（n/a）；其延迟为两 arm 合计。云端 DeepSeek 延迟含网络/网关排队，本地 Track A 延迟为纯计算/含 PNG 解码实测。
- Track A v1 顶牌（剔除 g07/g09 笔误）为 41.2% (14/34)。

## 4. Never-seen r02 holdout（107 帧）vs DeepSeek silver-label 一致性

- 手牌张数一致：72.9% (78/107)；差值分布：`{'-6': 2, '-5': 1, '-4': 3, '-2': 1, '-1': 1, '0': 78, '1': 20, '2': 1}`
- DS≤6 子集：89.4% (59/66)
- DS≥7 宽手牌子集：46.3% (19/41)
- CV 与 DS 对齐子集（n=79）张数一致：98.7% (78/79)
- 对齐子集关键手牌 exact（非空 DS labels，n=75）：0.0% (0/75)，recall/precision=0.7465/0.7439
- 对齐宽手牌（DS≥7，n=20）关键手牌 exact：0.0% (0/20)
- 注意：对齐子集 exact 为 0/75 主要是系统性符号/颜色混淆（如 DS 银标常见 黄7/红2/红Reverse，Track A 对应预测多为 黄1/红4/红7；召回约 0.75 但几乎每张差 1–2 张）。这说明张数对齐并不等于牌面正确，也暴露稀有颜色-符号组合泛化不足；宽手牌 sheet 已保留 DS/Pred 对照供人工快速核验。
- 顶牌 vs fused silver（definite n=83）：43.4% (36/83)；vs DeepSeek raw silver（n=70）：42.9%
- 场景/有效颜色 vs gate-fused silver：100.0% / 97.2%
- 宽手牌摘要：DS≥7 共 41 帧，其中 CV=DS 对齐 20 帧，CV≠DS 21 帧；Track A 张数与 DS 一致 19/41。
- 宽手牌样本 sheet 选取 16 帧（兼顾 aligned 与 CV mismatch）：`cap_000086, cap_000087, cap_000088, cap_000089, cap_000090, cap_000091, cap_000092, cap_000074, cap_000075, cap_000076, cap_000077, cap_000078, cap_000079, cap_000081, cap_000082, cap_000097`

## 5. 延迟与显存压测（RTX 5060，预热后 100 次真实 1706×960 PNG）

- 预热 20 次后连续 100 次完整 pipeline；图像：100 张不同 r02 真实帧；手牌张数分布：`{'0': 4, '1': 1, '2': 4, '3': 10, '4': 17, '5': 11, '6': 13, '7': 9, '8': 19, '9': 8, '10': 4}`

| 阶段 | P50 ms | P95 ms | P99 ms | 均值 ms | 最大 ms |
|---|---|---|---|---|---|
| decode | 35.40 | 39.90 | 41.50 | 35.70 | 41.60 |
| vision_gate | 27.40 | 30.40 | 31.40 | 27.60 | 32.10 |
| hand_slot_cv | 8.10 | 8.70 | 8.70 | 8.20 | 9.10 |
| top_card_cls | 6.70 | 7.80 | 9.10 | 6.90 | 11.80 |
| hand_slot_cls_batch | 7.90 | 9.90 | 11.10 | 7.80 | 13.80 |
| uno_engine | 0.00 | 0.10 | 0.10 | 0.00 | 0.10 |
| compute_total | 50.30 | 53.70 | 54.80 | 50.50 | 61.20 |
| total_with_decode | 86.00 | 91.90 | 95.20 | 86.20 | 96.60 |
| outer_wall | 86.00 | 91.90 | 95.30 | 86.30 | 96.70 |

- 显存：allocated=48.87 MB, max_allocated=59.41 MB, reserved=76.0 MB, max_reserved=76.0 MB；nvidia-smi after: `NVIDIA GeForce RTX 5060 Laptop GPU, 241, 8151, 3`
- 预算检查：compute_total P95=53.70 ms，total_with_decode P95=91.90 ms，均 < 200ms：**True**

## 6. Contact Sheets

- `runs/track_a_v1_eval_20261218/error_sheets/gold_errors_top_card.png`（22 帧）
- `runs/track_a_v1_eval_20261218/error_sheets/gold_errors_hand.png`（9 帧）
- `runs/track_a_v1_eval_20261218/error_sheets/gold_errors_action.png`（2 帧）
- `runs/track_a_v1_eval_20261218/error_sheets/r02_wide_hand_samples.png`（16 帧）

## 7. 已知限制

- 冻结 schema 无 `all_color` 枚举且数据 0 样本；模型类别严格使用 `schema_v1` 的 6 色 × 16 符号，请求中的 `plus2/plus4` 映射为 `draw2/wild4`。
- r03 验证集缺少 0/7/9/reverse/wild 手牌样本，顶牌验证集无 9 正例；因此不在这些类别上夸大泛化。
- 顶牌训练集 real 验证集指标仍偏低（real val joint 约 61.5%）；Gold-43 上顶牌 strict 也明显弱于手牌/引擎指标。
- 所有评测均为离线只读；未启动游戏、未做真实键鼠点击、未调用任何外部付费 API。
