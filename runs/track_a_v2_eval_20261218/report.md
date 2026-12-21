# Track A v2 定向优化报告（零人工框 / 全离线 / 冻结红线）

- 生成时间：2026-12-19 11:44:29
- Gold-43 标注 SHA256（评测前后）：`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3` / `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`（一致=True）
- 选定主路线：**Route B**（选择依据：r02 DS≥7 宽手数量一致率 → 对齐关键手牌精确率 → Gold 关键手牌 → 延迟）
- 冻结红线：未修改 `data/annotations/annotations.jsonl`、43 张原始截图、协议 v1.50、历史 `runs/` 与既有报告；训练/验证仅 r01/r04/r05 + r03，r02 仅作 holdout 评测；未启动游戏、未操作桌面、未调用付费 API。

## 0. 基线：Track A v1 误差归因（Task 1，只读诊断）

- Gold-43 顶牌（可解析单卡 GT n=32）：颜色准确率 78.1%，符号准确率 43.8%，联合 43.8%
- Gold-43 手牌（完整 GT 位置对齐 n=173 张）：颜色 100.0%，符号 84.4%，联合 84.4%
- r02 对齐手牌（位置对齐 n=384 张）：颜色 100.0%，符号 78.6%，联合 78.6%
- r02 顶牌（fused silver n=83）：颜色 87.9%，符号 44.6%，联合 43.4%

## Top-10 符号混淆（r02 对齐手牌）
- `7->1` × 70
- `reverse->4` × 5
- `7->2` × 3
- `2->4` × 1
- `2->5` × 1
- `skip->6` × 1
- `reverse->draw2` × 1

## Top-10 颜色-符号对混淆（r02 对齐手牌）
- `Y7->Y1` × 70
- `Rreverse->R4` × 5
- `Y7->Y2` × 3
- `R2->R4` × 1
- `R2->R5` × 1
- `Yskip->Y6` × 1
- `Rreverse->Rdraw2` × 1

## r02 指定未见解组合核查（v1）
- DS `红Reverse`：total=47，v1 联合正确=41，预测分布={'Rreverse': 41, 'R4': 5, 'Rdraw2': 1}
- DS `黄7`：total=74，v1 联合正确=1，预测分布={'Y1': 70, 'Y7': 1, 'Y2': 3}
- DS `红2`：total=2，v1 联合正确=0，预测分布={'R4': 1, 'R5': 1}

## Gold-43 顶牌 22 错例归因摘要
- 类别计数：`{'color_ok_symbol_wrong': 11, 'pred_unknown_abstain': 6, 'color_and_symbol_wrong': 2, 'gt_noncanonical_multicard_or_note': 3}`
- uno_duo_g02 GT=`绿2` -> Pred=`绿5` [color_ok_symbol_wrong] conf=0.52 unk=0.02 scene=animation/normal
- uno_duo_g05 GT=`万能` -> Pred=`unknown` [pred_unknown_abstain] conf=0.42 unk=0.52 scene=uno_two_cards/normal
- uno_duo_g07 GT=`红9` -> Pred=`红8` [color_ok_symbol_wrong] conf=0.64 unk=0.04 scene=normal/normal
- uno_duo_g09 GT=`红9` -> Pred=`红禁止` [color_ok_symbol_wrong] conf=0.44 unk=0.03 scene=normal/normal
- uno_duo_g10 GT=`红9` -> Pred=`万能+4` [color_and_symbol_wrong] conf=0.58 unk=0.34 scene=draw_result/draw_result
- uno_duo_g11 GT=`黄禁止` -> Pred=`黄0` [color_ok_symbol_wrong] conf=0.39 unk=0.06 scene=normal/normal
- uno_duo_g12 GT=`绿0` -> Pred=`绿禁止` [color_ok_symbol_wrong] conf=0.71 unk=0.03 scene=normal/normal
- uno_duo_g16 GT=`万能+4` -> Pred=`unknown` [pred_unknown_abstain] conf=0.04 unk=0.78 scene=animation/animation
- uno_duo_g17 GT=`红9` -> Pred=`红5` [color_ok_symbol_wrong] conf=0.46 unk=0.02 scene=normal/normal
- uno_duo_g20 GT=`黄2` -> Pred=`黄禁止` [color_ok_symbol_wrong] conf=0.50 unk=0.02 scene=normal/normal
- uno_duo_g22 GT=`绿0` -> Pred=`绿禁止` [color_ok_symbol_wrong] conf=0.74 unk=0.03 scene=normal/normal
- uno_duo_g27 GT=`红+2` -> Pred=`unknown` [pred_unknown_abstain] conf=0.00 unk=0.99 scene=animation/animation
- uno_duo_g29 GT=`蓝8` -> Pred=`蓝7` [color_ok_symbol_wrong] conf=0.31 unk=0.05 scene=draw_result/draw_result
- uno_duo_g30 GT=`万能+4` -> Pred=`unknown` [pred_unknown_abstain] conf=0.13 unk=0.72 scene=challenge_prompt/challenge_prompt
- uno_duo_g32 GT=`黄4` -> Pred=`黄Reverse` [color_ok_symbol_wrong] conf=0.71 unk=0.08 scene=animation/normal
- uno_duo_g35 GT=`万能（变色牌）` -> Pred=`蓝+2` [color_and_symbol_wrong] conf=0.24 unk=0.22 scene=draw_result/draw_result
- uno_duo_g36 GT=`绿1/绿6/绿+2/绿色同色全出牌（并排展示，尚未落入弃牌堆）` -> Pred=`unknown` [pred_unknown_abstain] conf=0.07 unk=0.67 scene=other/other
- uno_duo_g37 GT=`unknown（同色全出动画中：绿色同色全出牌与绿+2等飞向弃牌堆）` -> Pred=`绿+2` [gt_noncanonical_multicard_or_note] conf=0.42 unk=0.15 scene=animation/animation
- uno_duo_g40 GT=`绿Reverse/绿9/绿色同色全出牌（并排展示，尚未落入弃牌堆）` -> Pred=`绿Reverse` [gt_noncanonical_multicard_or_note] conf=0.41 unk=0.18 scene=other/other
- uno_duo_g41 GT=`绿色同色全出牌（同色全出落堆后顶牌）` -> Pred=`绿4` [gt_noncanonical_multicard_or_note] conf=0.43 unk=0.04 scene=normal/normal
- uno_duo_g42 GT=`万能+4` -> Pred=`unknown` [pred_unknown_abstain] conf=0.05 unk=0.68 scene=challenge_prompt/challenge_prompt
- uno_duo_g43 GT=`黄6` -> Pred=`黄Reverse` [color_ok_symbol_wrong] conf=0.33 unk=0.11 scene=normal/normal

## Gold-43 动作错例 g05 / g09
- uno_duo_g05：GT=D -> Pred=N (N)；GT scene=uno_two_cards Pred scene=normal；GT top=万能 Pred top=unknown；decision_reason=top_card_unparsed；selected=None legal=[]
- uno_duo_g09：GT=D -> Pred=P (P 593 870)；GT scene=normal Pred scene=normal；GT top=红9 Pred top=红禁止；decision_reason=default_preference；selected=绿禁止 legal=['绿禁止']

结论：v1 手牌颜色准确率 100%，瓶颈几乎全部是符号错误（r02 黄7→黄1 ×70 等）以及顶牌符号/颜色在旋转与弃牌堆扇面下的错误；动作错例 g05/g09 由顶牌未解析/符号错误传导。

## 1. Task 2：解耦手牌分类器 `hand_slot_cls_v2`

- `color_cls`（RGB MobileNetV3-Small，6 类）：val color_acc=0.9948，训练 60.49s，峰值显存 432.44 MB。
- `symbol_cls`（色相截断三通道：白色数字掩码/黑色描边掩码/数字边缘高通，16 类）：val symbol_acc=0.9741，macro_present=0.9684，missing_symbols=['0', '7', '9', 'reverse', 'wild']，训练 167.36s，峰值显存 833.32 MB。
- 窄条/轻遮挡增强：训练时随机擦除右侧 10–58% 模拟窄露出条（25–90px），亮度/对比/轻微仿射；无任何翻转。
- r02 对齐子集位置级（route B）：n=391，颜色=99.7%，符号=98.7%，联合=98.5%。
- 训练未见解颜色-符号组合救回核查（r02 对齐子集）：
  - `黄7`：75/75 联合正确，预测分布 `{'Y7': 75}`
  - `红2`：3/3 联合正确，预测分布 `{'R2': 3}`
  - `红Reverse`：43/47 联合正确，预测分布 `{'Rreverse': 43, 'R4': 3, 'R7': 1}`
- 手牌分类器延迟（benchmark 100 runs warmed，B）：`hand_slot_cls` P50/P95/P99 = 6.8/7.9/8.8 ms；Route A 手牌阶段（CV+分类）P50/P95=15.1/16.7 ms，Route B（YOLO+分类）P50/P95=14.8/17.7 ms。分类器本体远低于 15ms 目标。

## 2. Task 3：`top_card_v2`（紧凑中心裁剪 + 完整牌面合成 + 颜色/符号解耦）

- 有效裁剪：`[730, 310, 320, 320]`（中心 890,470，面积较 v1 缩小 21%），输入 160×160。
- 模板：仅 r01/r04/r05 右端完全露出手牌面（visible_box 宽 ≥140px），共 223 个干净完整牌面；**0 个局部窄条冒充完整顶牌**。模板覆盖符号：{'1': 24, '3': 7, '4': 19, '5': 11, '7': 1, '8': 58, 'draw2': 6, 'reverse': 13, 'skip': 84}；缺失：['0', '2', '6', '9', 'wild', 'wild4']。
- 合成：贴合真实绿桌背景；0–360° 均匀旋转 + 轻微透视 + 亮度/对比抖动 + 边缘轻遮挡（≤14% 外侧条）；标签一致的色相迁移生成多颜色组合；**严禁水平/垂直翻转**。
- 真实顶牌训练行：r01/r04/r05 一致 193 正 + 27 条高置信清晰 CHECK_6_9 正 + 60 负；r03 验证 83 行保持与 v1 同口径。
- 解耦双头：颜色头 RGB（val real color_acc=0.9955 / raw head=0.9701，unknown=1.0）；符号头色相截断三通道（val head pos=0.9273，real r03 symbol_acc=0.6119，unknown_recall=1.0）；联合解码用 `vision_gate.effective_color` 做非万能牌一致性约束。
- r03 真实验证联合准确率：61.2%（v1 同集 52.2%），unknown 召回 100.0%；主要残余：训练集完全无符号 `2` 的完整牌面（12 例全错，已按红线禁止窄条伪造，不做隐瞒）。

## 3. Task 4：Route B 零人工 YOLO11n `hand_strip_yolo` 与 Route A/B A/B 对比

- 数据集：r01/r04/r05 对齐真实帧 223 张/860 框 + 15 张极端窄重叠真实困难帧复制补充 + 800 张 1–15 张重叠加合成图（重点 7–15 张，露出宽 25–75px，精确左露出安全框标签），共 9604 训练框；r03 真实 71 帧/386 框验证。无人工框、无翻转。
- 训练：`yolo11n.pt`（5.614 MB <10MB），yolo11n 单类 `card_strip`，imgsz=960，epochs=25，耗时 314.16s，峰值显存 5067.51 MB。
- r03 验证：mAP50=1.0000，mAP50-95=0.9852，P=0.9999，R=1.0000。
- 导出 ONNX：`runs/track_a_v2_train_20261218/yolo/hand_strip_yolo.onnx`（10.873 MB）；ORT CUDA EP 预热后纯 ONNX GPU 推理 P50/P95 = 5.7/6.4 ms（目标 <10ms：达标）；含 letterbox+解码的 `hand_strip_yolo` 阶段 P50/P95 = 7.9/11.0 ms。

### Gold-43 严格口径（human gold）

| 方案 | Protocol | Action | Coord | Top | Top(excl g07/g09) | EffColor | UI | HandCount | KeyHandExact |
|---|---|---|---|---|---|---|---|---|---|
| Track A v1 | 100.0% (43/43) | 94.4% (34/36) | 100.0% (6/6) | 38.9% (14/36) | 41.2% (14/34) | 100.0% (41/41) | 79.1% (34/43) | 100.0% (41/41) | 77.5% (31/40) |
| Track A v2 Route A (CV slots + v2 cls) | 100.0% (43/43) | 100.0% (36/36) | 100.0% (6/6) | 61.1% (22/36) | 64.7% (22/34) | 100.0% (41/41) | 79.1% (34/43) | 100.0% (41/41) | 77.5% (31/40) |
| Track A v2 Route B (YOLO11n + v2 cls) | 100.0% (43/43) | 100.0% (36/36) | 100.0% (6/6) | 61.1% (22/36) | 64.7% (22/34) | 100.0% (41/41) | 79.1% (34/43) | 97.6% (40/41) | 77.5% (31/40) |
| DeepSeek Flash 整图 v1.50（历史基线） | 100.0% (43/43) | 19.4% (7/36) | 100.0% (6/6) | 50.0% (18/36) | n/a | 65.9% (27/41) | 34.9% (15/43) | 92.7% (38/41) | 67.5% (27/40) |
| DeepSeek Flash 整图 tuned（历史基线） | 100.0% (43/43) | 80.6% (29/36) | 33.3% (2/6) | 61.1% (22/36) | n/a | 73.2% (30/41) | 79.1% (34/43) | 95.1% (39/41) | 90.0% (36/40) |

- v1 关键手牌分桶: ≤6 30/36，7+ 1/4；栅栏合规: n/a（v1 未输出坐标/N 动作）
- Route A 关键手牌分桶: ≤6 30/36，7+ 1/4；栅栏合规: 6/6 (100.0%)
- Route B 关键手牌分桶: ≤6 31/36，7+ 0/4；栅栏合规: 6/6 (100.0%)

### r02 未见新局 holdout 严格同口径（尤其 DS≥7 宽手 41 帧）

| 指标 | Track A v1（历史） | v2 Route A | v2 Route B |
|---|---|---|---|
| 手牌数量一致率(全部107) | 72.9% (78/107) | 72.9% (78/107) | 99.1% (106/107) |
| 手牌数量一致率 DS≤6 | 89.4% (59/66) | 89.4% (59/66) | 100.0% (66/66) |
| 手牌数量一致率 DS≥7 宽手 | 46.3% (19/41) | 46.3% (19/41) | 97.6% (40/41) |
| 对齐关键手牌精确率(全部对齐) | 0.0% (0/75) | 82.7% (62/75) | 92.0% (69/75) |
| 对齐关键手牌精确率(DS≥7) | 0.0% (0/20) | 70.0% (14/20) | 90.0% (18/20) |
| 顶牌 vs fused silver | 43.4% (36/83) | 55.4% (46/83) | 55.4% (46/83) |
| 栅栏合规率 (y_norm≥550) | n/a (v1 未存坐标) | 8/8 (100.0%) | 27/27 (100.0%) |
| 坐标命中率（落入所选预测手牌 clickable_box） | n/a | 8/8 (100.0%) | 27/27 (100.0%) |
| 坐标命中率（落入 silver CV clickable_box） | n/a | 100.0% | 100.0% |
| 对齐手牌位置级 颜色/符号/联合 | 100.0%/78.6%/78.6% | 98.2%/98.2%/96.9% | 99.7%/98.7%/98.5% |
| 单帧 wall 延迟 P50/P95 (ms) | 86.0/91.9 (v1 benchmark) | 84.2/88.51 | 83.87/89.31 |
| DS≥7 宽手 wall 延迟 P50/P95 (ms) | n/a | 85.85/99.88 | 83.82/89.35 |

- Route A vs Route B：在 r02 DS≥7 宽手上数量一致率 46.3% (19/41) vs 97.6% (40/41)，对齐关键手牌 70.0% (14/20) vs 90.0% (18/20)；Gold-43 关键手牌 77.5% vs 77.5%。综合选择 **Route B**。
- Gold-43 手牌数量：Route B 唯一失配为 uno_duo_g39（GT 5 张、动画大号禁止符遮挡，Pred 4 框；Route A 仍为 5/5），已在手牌错例图标注；r02 唯一失配为 cap_000087（ROI 左缘 x=430 出现 1 个 0.52 分假阳性框，GT/DS 9 张、Pred 10 张）。
- Route A/B 在 r02 上互相同意（手牌数量）: 78/107 (72.9%)

## 4. 延迟与显存基准（100 runs warmed，r02 真实帧，P50/P95/P99 ms）

- 选定主路线 Route B 全套链路：
  - `compute_total`（无解码）：**49.4/53.4/55.6**（目标 P95<100ms：达标）
  - `total_with_decode`：**84.4/90.6/94.7**（目标 P95<150ms：达标）
  - `outer_wall`：**84.5/90.7/94.9**；阶段：vision_gate 27.2/30.0/32.0，hand_detect 7.9/11.0/12.2，top_card_cls 7.1/8.3/10.8，hand_slot_cls 6.8/7.9/8.8，hand_total 14.8/17.7/19.1。
  - VRAM：allocated=48.86 MB, max_allocated=63.57 MB, reserved=98.0 MB, max_reserved=98.0 MB（NVIDIA GeForce RTX 5060 Laptop GPU）。
- 对照 Route A benchmark：compute_total 49.9/52.4/52.9，with_decode 84.5/87.4/90.5；Route B：compute_total 49.4/53.4/55.6，with_decode 84.4/90.6/94.7。

## 5. 新错误样例拼图（`runs/track_a_v2_eval_20261218/error_sheets/`）

- `runs/track_a_v2_eval_20261218/error_sheets/v2_gold_top_errors.png`（14 格）
- `runs/track_a_v2_eval_20261218/error_sheets/v2_gold_hand_errors.png`（9 格）
- `runs/track_a_v2_eval_20261218/error_sheets/v2_gold_action_errors.png`（0 格）
- `runs/track_a_v2_eval_20261218/error_sheets/v2_r02_wide_hand_samples.png`（16 格）
- `runs/track_a_v2_eval_20261218/error_sheets/v2_r02_routeAB_count_diff.png`（12 格）

## 6. 产物与审计

- 预测：`predictions_gold43_routeA.jsonl` / `predictions_gold43_routeB.jsonl` / `predictions_r02_routeA.jsonl` / `predictions_r02_routeB.jsonl`
- 汇总：`summary.json`；延迟：`latency_vram_benchmark.json`（Route A/B 亦分别保存）
- 训练产物：`runs/track_a_v2_train_20261218/{hand_v2,top_v2,yolo,yolo_dataset}/`
- 冻结红线：Gold SHA256 前后一致；未修改历史 artifacts；r02/gold 未进入任何训练集。

## 7. 测试与最终审计

- pytest（venv Python 3.14.4 + pytest 9.2.0；`venv/bin/python -m pytest -q tests`）：**174 passed**（含新增 `tests/test_track_a_v2.py` 16 passed）。pytest 为运行全仓测试在项目 venv 中新装。
- Gold-43 标注 SHA256：`90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`（评测前后一致=True）；`data/annotations_track_a_v1.jsonl` 仍为 0 字节。
- 任务窗口内仅新增/写入 `track_a_v2/`、`tools/eval_track_a_v2.py`、`tests/test_track_a_v2.py`、`runs/track_a_v2_train_20261218/`、`runs/track_a_v2_eval_20261218/`；冻结截图、协议、历史 `runs/` 与既有报告未改动；未启动游戏、未操作桌面、未调用付费 API。
