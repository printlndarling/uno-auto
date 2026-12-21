# Track A 轻量视觉 MVP 计划 V2（M0 纠偏版，2026-12-18）

> 本文件是对 `docs/TRACK_A_LIGHTWEIGHT_VISION_PLAN.md` 的修订与补充，不修改原历史文档与任何冻结数据。V2 保留原计划的**数据隔离、round 级 split、compute path `<200ms` 预算、边界场景定义与停止条件**，仅做三项纠偏（双头解耦分类、顶牌放弃人工 OBB、手牌定位先实测对比再定型），并纳入 M0 审计/快筛结果与工具/ Schema 索引。原计划中未被本文件显式推翻的条款继续有效。

## 0. M0 阶段新增事实（本次只读审计与零成本快筛）

| 事项 | 结论 | 证据/产物 |
|:--|:--|:--|
| 唯一分歧样本 `uno_duo_g09` 审计 | **不是特殊规则，也不是高亮限制；是顶牌旋转 6/9 误读的标注错误**。截图中弃牌堆顶牌实际为**红6**（在弃牌堆中旋转约 105°；旋转回正 285° 后中心大数字与角标均为带下划线的 `6`，与 g35/g43 已知黄6 字形一致；180° 翻转的 6 在该画风下酷似 9）。手牌为黄9（环在上、下划线在下，确为 9）/绿1/绿禁止；黄9 与红6 颜色、数字均不匹配 → **GT 动作 D 正确**，UI 无高亮牌也一致。`uno_engine` Oracle 分歧原因是输入了错误 `top_card="红9"`（黄9 被同数字判合法），非规则引擎错误。同批 `g07` 的 `top_card` 同样把红6 误记为红9（该帧行动 N 不受影响）；`g17` 的“红9”经核验确为红9。 | `runs/m0_audit_20261218/`（`g09_compare_sheet.png`、`g09_top_card_tight_3x.png`、`g09_hand_zoom2x.png`、`g09_glyph_known6_known9_vs_red.png`、`glyph_big_verdict.png` 等）；冻结 `annotations.jsonl` 未改 |
| 纯 CV 手牌槽位分割快筛（43 帧 dev） | 白色左边框垂直长条检测：槽位数 **41/41 = 100%**（≤6 张 37/37、7+ 张 4/4；2 帧 round_end GT=null 预测 0）；10 个人工手牌框自动 clickable_box 中心命中 **10/10**；底部围栏 **173/173** 满足 `y_norm>=550`；compute P50/P95 ≈ 8/8.3 ms。需注意：动画遮挡帧 `g39` 计数命中属巧合且几何低置信（槽间距 34px<40px），`g33/g34` 有 round_end 杂散单边，`g28 黄禁止` 人工框宽 216px 横跨 3 条露出条带（人工框中心落在邻牌，非 CV 切错）。 | `runs/m0_hand_slot_cv_spike/report.md`、`summary.json`、`vis/`；脚本 `track_a/prototypes/hand_slot_cv_spike.py` |
| M0 工具与 Schema | 被动采集脚本、新 Schema V1、本地浏览器标注/复核工具与 split 校验已就绪（见 §7）。 | `tools/capture_track_a.py`、`tools/annotate_track_a.py`、`tools/check_track_a_split.py`、`docs/TRACK_A_SCHEMA_V1.md`、`track_a/schema_v1.py` |

> 说明：43 帧冻结截图、`data/annotations/annotations.jsonl`（SHA256 `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`）、协议 v1.50、历史 `runs/` 与既有评测文档仍保持原样；本次未修改冻结 GT，g09 仅作为“旋转 6/9 易误读”的证据写入新标注规范。

## 1. 纠偏一：默认双头解耦分类（颜色头 + 符号头），替代 54 类扁平分类

**问题**：原计划让分类器直接预测 54 类牌面。在 500–700 帧目标规模下，禁止/Reverse/+2/万能/万能+4 以及各颜色的 0/6/9 等长尾组合不可能凑齐“每类 ≥30 个可见实例”，扁平分类头部会严重欠训、且单类错误互相干扰。

**V2 默认方案**：

1. **共享主干 + 双分类头**（顶牌与手牌槽位共享结构，可共享权重或分开微调）：
   - 主干：轻量 CNN（MobileNetV3-Small 级，输入 96–128px；或后续等效轻量网络）。
   - **颜色头**：`{R, Y, G, B, WILD, UNKNOWN}`（6 类；`WILD` 表示万能/万能+4 无色，`UNKNOWN` 为弃权）。
   - **符号头**：`{0,1,2,3,4,5,6,7,8,9, skip, reverse, draw2, wild, wild4, UNKNOWN}`（16 类）。
   - 合法组合掩码：标准牌 = 4 色 × 13 符号（0–9 / skip / reverse / draw2）= 52；万能牌 = `WILD` × {wild, wild4} = 2；合计 54 张牌面由两头组合还原（75 个头部组合中仅 54 个合法，非法组合置零/降权）。`UNKNOWN` 任一头出现即整体输出 unknown 让上层 `N`。
2. **长尾数据效率**：符号头跨 4 色共享样本（如“禁止”样本量 ×4 汇总），颜色头跨 13 符号共享（每色样本量 ×13 汇总）。采集配额从“54 类每类 30”改为：
   - 每个**颜色** ≥ 60 个可见实例（4 色）；每个**符号** ≥ 30 个可见实例（数字可偏多，skip/reverse/draw2/wild/wild4 重点补齐；wild/wild4 仅需 `WILD` 色）；要求记录**组合分布**，组合 <10 的作为长尾单独报告，不阻塞 M1。
   - 手牌槽位按露出宽度分桶（窄条 <100px / 中 100–160px / 宽 ≥160px）分别统计每个头样本数。
3. **辅助头/约束（推荐，非硬阻塞）**：
   - 顶牌加一个**方向/朝向辅助头**（4 向或下划线侧二分类，见 §2 的 6/9 处理）；手牌槽位可共享使用。
   - 可选“可读性/遮挡”头或置信度阈值弃权；`calibration` 用温度缩放/阈值扫描在 held-out 上选定。
4. **顶牌与手牌共用的表示**：`{color, symbol}` 结构化字段贯穿新 Schema（`docs/TRACK_A_SCHEMA_V1.md`），不再用“红9”这类易与 6/9 混淆的单字符串作为模型训练目标；显示/协议层再用 `format_card(color, symbol)` 合成中文牌名。
5. **边界语义不入分类头**：并排多牌展示（`multi_reveal`）、动画、选色弹窗、结算等由 `ui_state`/`vision_gate`/专用规则处理，不作为 54 类之外的“第 55 类”硬塞进分类器。

## 2. 纠偏二：顶牌放弃高成本人工 OBB 标注，采用“水平框/ROI 检测 + 合成旋转数据 + 旋转不变双头分类器”

**V2 默认路线**：

1. **标注成本冻结**：人工只标**轴对齐水平框 `top_card_box` (x,y,w,h)** 与解耦的 `color`/`symbol`（如 `R` + `6`），**不再要求人工标四角点/旋转角 OBB**。`multi_reveal`/`animation`/`round_end` 等不强行标单牌框。
2. **检测**：顶层用**水平框检测器**（YOLO11n 轴对齐或等效轻量检测器）在 `top_card` ROI `[600,280,620,400]`（可扩到 `wide_center`）内输出水平框/中心，区分“有单张可读顶牌”与“无/多牌/动画”；同时保留 `vision_gate` 的 `scene`/`gate_operable` 作为第一道门控（`animation`/`round_end`/`multi_reveal` 直接阻断或降级）。
3. **旋转不变性（重点解决 g09 暴露的 6/9 陷阱）**：
   - 不清洗掉旋转：**合成数据**从清晰牌面裁剪（手牌全脸牌、正立顶牌裁剪）做 0–360° 旋转（含 6/9 精灵及其下划线一起旋转，标签保持原牌面身份）、透视/缩放、粘贴到绿色台面背景，叠加阴影/箭头环/弹窗遮挡/运动模糊；合成数据只进 train，验证/测试只用真实帧。
   - 推理侧采用二选一或组合并实测对比：
     - **(a) 多角度候选 + 方向辅助头**：对检测到的顶牌 patch 用 4 向/若干角度候选或方向头预测朝向后旋转到正立，再送双头分类器；方向头与符号头可联合训练，强制模型读取“下划线在数字下方”的 6/9 线索；
     - **(b) 直接旋转增强分类**：双头分类器用 360° 旋转增强训练，推理时对候选角度取最大置信度/平均；必须单独验证 6 vs 9 在旋转 0/90/180/270/斜角下的混淆矩阵。
   - **6/9 专项**：新采集与测试必须包含顶牌为 6 或 9 且旋转 ≥90° 的真实帧；验收报告单列 `6↔9` 混淆率（不并入总 accuracy 掩盖）。
4. **OBB 引入条件（仅当真实测试证明旋转误差不可接受）**：在按 round 隔离的真实 held-out 上，若出现以下任一情况再评估引入 OBB（并重新评估标注成本）：
   - 旋转/斜放子集（角度桶 45–135° 或 225–315°）顶牌 exact 比正立子集下降 >5 个百分点，或旋转子集 exact <75%；
   - 水平框检测在旋转牌上的召回 <90%，或水平框包含过多邻牌/台面导致分类器混淆显著。
   触发前不投入人工 OBB 标注。
5. **验收指标（M2，拟）**：真实 held-out 上水平框检测 mAP@0.5 ≥0.90（或中心命中 ≥95%）；顶牌颜色头、符号头、联合 exact 分别报告（排除 GT 模糊/多牌/动画帧）；旋转子集与正立子集差距 ≤3–5pt；6↔9 混淆率单独报告并设上限；compute P95 达标。

## 3. 纠偏三：手牌定位“先实测对比再定型”（纯 CV 垂直边缘切槽位 vs YOLO 左侧露出角标/窄条）

**V2 不再预先锁死纯 CV 槽位分割**，M3 必须在**新采集的 held-out**（按 round 隔离，含高亮/未高亮、7+/15 张、弹窗遮挡、动画过渡、不同主题）上对两条路线做同口径 A/B，然后定型：

| 路线 | 做法 | 优点 | 风险/局限 |
|:--|:--|:--|:--|
| **A. 纯 CV 垂直边缘切槽位** | 在 `hand` ROI `[430,575,980,385]` 用白边/垂直边缘投影找每张牌左边框（+ 最右全脸牌的右边框），按 x 排序得槽位，生成可见条带与安全点击框 | 零模型成本、可解释、compute ~8ms；43 帧 dev 快筛 100% 计数/10-10 命中/173-173 围栏 | 只产几何不产牌面；遮挡/动画（g39 大 Ø 符号）会切歪；槽宽/高亮变化依赖固定阈值；37/41 为 ≤6 张，7+ 仅 4 帧且动画帧可能靠巧合命中 |
| **B. YOLO 检测左侧露出角标/窄条** | 检测每张手牌**左侧露出的角标/窄条**（标签为**互不重叠的水平窄条框**，仅覆盖露出区域），按 x 排序得到槽位；最右全脸牌用整牌水平框；输出可见条带与安全点击框 | 对高亮/遮挡/主题变化更鲁棒，可同时给出“可见区域”实例 | 需要人工标注窄条框（成本高于纯 CV 伪框确认）；重度重叠/窄条 <50px 时检测框易抖动，需 NMS/排序/数量一致性约束；推理耗时需计入预算 |
| 共用下游 | 逐槽双头分类器（颜色头 + 符号头）+ 安全 `clickable_box`（避开邻牌/遮挡区，强制 `y_norm>=550`）+ 多帧 debounce/geometry confidence 降级 `N` | — | — |

**决策规则（M3 预注册）**：
- 先用新 held-out 跑路线 A 与 B 离线回放（`vision_gate` 门控后），比较：槽位计数 exact（总体及 ≤6/7+ 分桶）、可用场景下的槽位边界/安全框中心对人工 `clickable_box` 命中率、几何低置信召回、compute P95。
- **若 A 在新 held-out 上计数 exact ≥98%（可行动场景）、安全框中心命中 ≥99%、且低置信标记能拦住动画/遮挡错误**：保留 A 作为主几何路线并加 geometry confidence/debounce；否则**直接拍板 B**（检测左侧露出角标/窄条），不再堆纯 CV 规则。
- 路线 A 无论是否最终采用，都可作为**辅助伪框生成器**加速人工标注（人工在浏览器工具里确认/修正，不自动入库）。
- 现有 43 帧 dev 结果只作先验证据，不用于继续调参，也不当作 held-out 验收。

## 4. 接口与边界（保留并更新）

- 新模块 `track_a/`（逐步落地，本轮仅建 `track_a/prototypes/hand_slot_cv_spike.py`、`track_a/schema_v1.py`）：
  - `top_card.py`：原图/ROI → `{top_card:{color,symbol}, top_card_box, confidence, orientation}`；
  - `hand_slots.py`：原图/ROI → `[{slot, visible_box, clickable_box, visible_width_px, color, symbol, confidence}]` 与 `hand_count`；
  - `pipeline.py`：`vision_gate.analyze_rgb` 先判有效色/scene/gate/ROI → 仅当可行动时调用 Track A → 输出兼容 `uno_engine.GameState` 的结构 → `uno_engine.decide` → `phase1.protocol.parse_action` 复核坐标与底部围栏。
- 坐标与围栏永远用冻结协议转换（`vision_gate.rois.norm_from_pixel` / `phase1.protocol.map_to_crop`），不另造口径；所有新 run 写独立 `runs/` 目录。
- **边界场景（保留原定义并补充）**：
  - `multi_reveal`（原 `other` 并排展示 g36/g40，非单张顶牌，不训单牌；`ui_state.multi_reveal=true`）；
  - `animation`（飞牌/喊色/四色立方/大号 Ø 遮挡 g39 等；必须多帧 debounce + 场景门控）；
  - `color_select`（C 弹窗，0 正样本；g14 四色立方是负样本）；
  - `UP/UPC/PC` 两牌 UNO 复合动作与选色结果；`draw_result`、`challenge_prompt`、`round_end`；
  - 手牌 0 张、1 张、2 张、7+、15 张；高亮（靠上）与未高亮混排；最右全脸牌；
  - **旋转顶牌 6/9**（新增重点，g09 教训）：顶牌 0°/90°/180°/270°/斜角 × {6,9} 必须单独统计与验收；
  - 不可读/遮挡/窄条过窄时输出 `unknown`，引擎降级 `N`，不猜点。

## 5. 数据采集、标注与 split（保留原隔离原则）

- 分辨率固定 1706×960 PNG，不裁剪/不缩放/不转码；保留原始截图 SHA256。
- 新采集写入独立目录 `data/captures_track_a_v1/`（`frames/…` + `manifest.jsonl`）；新标注写入独立 `data/annotations_track_a_v1.jsonl`，**不触碰**冻结 `data/annotations/annotations.jsonl` 与原始 43 张截图。
- 采集方式：100% 被动只读截屏（`tools/capture_track_a.py`：优先 `adb -s <Waydroid 1706×960 设备> exec-out screencap -p`，回退 `sudo -n waydroid shell` 重定向 `screencap -p` 临时文件后 `cat`；不启动游戏、不发送任何键鼠/触摸事件）。Burst 模式每次 3–5 帧、间隔 ~150–200ms，抓 `C/UP/UPC/draw_result/challenge/multi_reveal/animation` 过渡帧并沉淀多帧 debounce 数据；`--stats` 提供配额进度看板与 `vision_gate` 未见新局置信度分布（不改阈值）。
- 采集配额（帧数目标，分多局）：`P≥200`、`UP≥30`、`UPC≥30`、`PC≥30`、`C≥30`、`D≥30`、`draw_result≥30`、`challenge≥30`、`multi_reveal≥30`、`animation≥50`、`7plus≥20`、`round_end≥30`、`other/N≥80`，合计 ≥500–700 帧；优先先各采 10–20 帧跑通流程。
- **round 级 split（硬约束）**：同一 `round_id` 的全部帧、同一 `burst_id` 的全部帧绝不能跨 train/val/test；现有 43 帧继续作为固定 dev 集（不再调参/训练），报告严格区分 dev vs held-out。split 由 `track_a/schema_v1.py` + `tools/check_track_a_split.py` 校验（同 round 跨 split、同 burst 跨 split/跨 round、重复 image_id 均报错）。
- **标注工具与真值来源**：`tools/annotate_track_a.py` 本地 `http://127.0.0.1:8765` 单文件 HTML5 Canvas 工具；可加载 `vision_gate`/未来 DeepSeek 预标注 draft（仅作建议）；人工快捷键确认/修改顶牌与手牌颜色/符号、UI 状态，Canvas 拖拽水平框标注 `top_card_box` 与手牌 `clickable_box`；只有人工点击“确认保存”才写 `annotated_by:"human"`，模型 draft 绝不自动并入 GT。`annotated_by` 严格区分 `draft_model` 与 `human`。
- **新 Schema 要点**：解耦 `color`/`symbol`、`top_card.top_card_box`、`hand_slots[{slot,visible_box,clickable_box,visible_width_px,color,symbol}]`、`ui_state{scene,draw_result,challenge_prompt,multi_reveal,round_end,...}`；详见 `docs/TRACK_A_SCHEMA_V1.md`。标注复核须放大顶牌并核对下划线方向（6 vs 9），发现旋转牌时允许使用工具内旋转视图辅助判读。

## 6. 端到端延迟预算（保留 `<200ms` compute path，更新阶段）

| 阶段 | 目标 P50 | 目标 P95 | 说明 |
|:--|--:|--:|:--|
| 帧解码/抓取缓冲 | 5–15 ms | 25 ms | 共享屏幕缓冲或 PNG/JPEG 解码；采集等待不计入 compute |
| `vision_gate`（numpy HSV） | 27 ms（已测） | 29 ms（已测） | 现有冻结版本；后续可换 OpenCV/C++ 优化项 |
| ROI 裁剪/缩放/归一化 | 3 ms | 6 ms | `top_card` 620×400、`hand` 980×385 |
| 顶牌：水平框检测 + 方向归一化/旋转不变双头分类器 | 8–15 ms | 22 ms | 仅 gate 可行动/需要顶牌时运行；合成旋转数据增广是训练期、不计推理 |
| 手牌：槽位定位（CV 或 YOLO 窄条）+ 15 槽 batch 双头分类器 | 10–18 ms | 26 ms | 实测对比后定型；槽位几何 confidence 与 debounce 单列 |
| `uno_engine` 决策 + 协议/围栏校验 | <1 ms | 2 ms | 纯 Python，已测亚毫秒 |
| 缓冲/序列化/调度余量 | 15–25 ms | 40 ms | Python/队列抖动与 GPU 同步 |
| **合计（compute path）** | **~60–110 ms** | **~150–190 ms** | 目标 P95 ≤200ms，实测后验收；显存/训练排期另行审批 |

- **稳定性 debounce 单独计量**：`gate_operable` + 顶牌/手牌结果连续 2–3 帧一致才允许动作；Burst 采集序列用于离线验证。若含 debounce 总时延要求 <200ms，需提高采集帧率/缩短稳定窗口或事件触发。
- **显存**：保持 llama-server 不动（当前占约 4.5GB，剩余约 3.2GB）；Track A 推理预计 <1.5GB，需实测；训练/停服务需另行批准。

## 7. M0 交付物索引（本次已建）

| 交付物 | 路径 | 说明 |
|:--|:--|:--|
| g09 审计诊断图 | `runs/m0_audit_20261218/` | 顶牌放大/旋转对照、手牌放大、已知6/9字形对照 |
| 纯 CV 手牌槽位快筛 | `track_a/prototypes/hand_slot_cv_spike.py`、`runs/m0_hand_slot_cv_spike/` | 仅 numpy/Pillow，只读 43 帧；报告/可视化/verdict |
| 被动采集脚本 | `tools/capture_track_a.py` | 100% 只读截屏；Burst/交互/变化触发；`manifest.jsonl`；`--stats` 配额看板 + `vision_gate` 分布 |
| 新 Schema V1 | `docs/TRACK_A_SCHEMA_V1.md`、`track_a/schema_v1.py` | 解耦字段、水平框、手牌槽位、UI 状态、draft/human 区分、round/burst split 防泄漏校验 |
| split 校验脚本 | `tools/check_track_a_split.py` | 独立检查 round/burst 不跨 split |
| 本地浏览器标注/复核工具 | `tools/annotate_track_a.py` | 标准库 `http.server` + 单文件原生 HTML5 Canvas，`http://127.0.0.1:8765` |
| 单元测试 | `tests/test_track_a_schema_and_tools.py` 等 | Schema、split 防泄漏、标注工具核心读写、采集工具核心函数 |

## 8. 里程碑与验收（V2 修订项）

| 阶段 | 内容 | 交付/验收 |
|:--|:--|:--|
| M0（本轮完成） | 计划 V2、Schema V1、采集/标注/split 工具、g09 审计、纯 CV 槽位快筛 | 文档+工具+单测；43 帧冻结为 dev |
| M1 | 用户手动采集 500–700 帧并按配额补齐（先 C/UP/UPC/PC/6-9旋转牌/7+ 各 10–20 帧试跑）；本地浏览器工具人工确认写 `data/annotations_track_a_v1.jsonl` | round/burst split 无泄漏；人工抽检错误率 <5%；6/9 与旋转标注复核 |
| M2 | 顶牌：水平框/ROI 检测 + 合成旋转数据训练旋转不变双头分类器（方向头/候选角）；**默认不标人工 OBB** | held-out 顶牌颜色/符号/联合 exact（排除模糊/多牌）、旋转子集不降点、6↔9 混淆单独报告；仅在达到 §2 条件时再评估 OBB |
| M3 | 手牌定位 A/B（纯 CV vs YOLO 左侧露出角标/窄条）后定型 + 逐槽双头分类器 + 安全 clickable_box | held-out 槽位计数与安全框命中达标；7+ 分桶单报；所有 clickable_box 满足 `y_norm>=550`；动画/遮挡错误被 confidence/debounce 拦截 |
| M4 | 与 `vision_gate`、`uno_engine`、v1.50 校验组合离线回放 | 协议合规 100%，非法/不确定→N；compute path P95 <200ms（含 GPU 占用实测）；单元测试补齐 |
| M5 | 可选云端预标注成本/误差审计（另行预算批准） | 报告节省人工比例、抽检误差与预算；仍不执行真实点击 |
| 停止条件 | 若 held-out 顶牌 <75%、6/9 混淆严重、或宽手牌/点击框无法稳定达到精度，不进入自动操作；回退为“vision_gate + 规则引擎 + 人工确认/离线预标注” | — |

## 9. 主要风险与缓解（新增）

| 风险 | 缓解 |
|:--|:--|
| 旋转 6/9 混淆（g09 实证） | 解耦 symbol 为数字枚举；合成旋转保留精灵下划线；方向辅助头/多角度候选；6/9 专项测试与样本采集；标注工具放大+旋转视图+指南强调下划线方向 |
| 长尾组合样本不足 | 双头解耦共享跨色/跨符号样本；配额按头而非 54 类；组合分布仅报告不阻塞；wild/wild4 仅需 WILD 色 |
| 人工 OBB 标注成本高 | 默认只标水平 `top_card_box`；旋转由合成数据/模型处理；OBB 仅在预注册触发条件命中后评估 |
| 只手推纯 CV 规则踩坑 | M3 先用新 held-out 做 A/B 并预注册切换规则；动画/遮挡依赖 geometry confidence + 多帧 debounce；纯 CV 可作伪框辅助标注 |
| draft 模型误差进入 GT | 工具/服务端强制 `annotated_by` 区分；只有人工确认保存才写 `human`；draft 仅预填；schema/测试拦截 |
| 采集/标注跨 split 泄漏 | `round_id` 级 split + `burst_id` 一致性校验脚本与保存时校验；同一 round/burst 跨 split 直接拒绝写入 |

## 10. 明确不做（沿用）

- 不修改原始 43 张截图、`data/annotations/annotations.jsonl`、协议 v1.50、历史 `runs/` 与既有评测文档。
- 不启动游戏、不发送任何真实鼠标/键盘/触摸事件、不执行桌面控制；采集仅只读截屏。
- 不调用外部付费 API、不擅自下载权重或安装重型依赖、不启停 llama-server。
- 不在数据/审批完成前声称 Track A 模型已达标或已满足 `<200ms` 真实整链时延。
