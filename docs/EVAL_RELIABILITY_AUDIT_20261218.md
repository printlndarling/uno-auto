# 阶段一评测可靠性与标注审计（2026-12-18，`game_duo_screening_20261218_v2`）

本报告只读审计 43 条官方人工标注与现有 v2 评测产物；**未修改标注、原始 run、协议/解析器、评分代码或门槛**。机器可读完整明细：`runs/eval_audit_20261218_v2/{summary.json,action_error_samples.jsonl,probe_audit.jsonl}`。

## 1. 输入完整性与标注状态

- `data/annotations/annotations.jsonl`：SHA256 `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`
- `runs/game_duo_screening_20261218_v2/config_snapshot.json`：SHA256 `0f13c88af4cbe5618caed842bdcd6093c1e1fc3a0c5f3d925940260e5e8c57dd`
- `runs/game_duo_screening_20261218_v2/predictions.jsonl`：SHA256 `31624d5f0b6c4a60886401896d1b08cabbb20e539a89dd53a28beddecfa88774`
- `runs/game_duo_screening_20261218_v2/probe.jsonl`：SHA256 `049954263429d68648ecb4f3eb274089f7586b11256074331723e9bc29e5ce53`
- `runs/game_duo_screening_20261218_v2/latency_only.jsonl`：SHA256 `e00ecd756b55f6cb5ad779c2bd97e19db662181728bd0d6c6fe59ac2e60c6997`
- `runs/game_duo_screening_20261218_v2/summary.json`：SHA256 `f6c7964b6cfadf418bd60a944430f0c46029a259a55b4ab68ed15e52e2a9a6dc`
- `runs/game_duo_screening_20261218_v2/report.md`：SHA256 `4ef9dc4b8557218b2ba1819c9bcf7443a226b0bf670a20b71345839df6a39f16`

- 官方标注 43 条：**36 complete / 7 partial / 0 unannotated / 0 validation errors**（`annotate validate --strict` 退出码 1 是设计使然：strict 要求全部 complete，而 7 条 partial 故意保留协议缺口）。
- partial 记录及缺失核心字段：
  - `uno_duo_g10`：gt_action_kind（errors: 无）
  - `uno_duo_g29`：gt_action_kind（errors: 无）
  - `uno_duo_g30`：gt_action_kind（errors: 无）
  - `uno_duo_g33`：hand_count, gt_action_kind（errors: 无）
  - `uno_duo_g34`：hand_count, gt_action_kind（errors: 无）
  - `uno_duo_g35`：gt_action_kind（errors: 无）
  - `uno_duo_g42`：gt_action_kind（errors: 无）

### 1.1 GT 动作语义（由标注 notes 核对）

| GT | 数量 | 画面条件 | 场景分布 | 回合归属 | 说明 |
| :--- | --: | :--- | :--- | :--- | :--- |
| P | 6 | stable normal + 己方回合 + 有合法可出普通牌且目标框明确 | {'normal': 6} | {'self': 6} | g11/g12/g17/g22/g28/g38；g11/g12/g17/g22 同时存在 `PC 万能` 备选合法性，GT 以 P 为基准并只标 P 目标框 |
| D | 3 | 己方回合但无合法普通出牌（g05/g09），或顶牌 +2 且无 +2 可叠加（g19） | {'uno_two_cards': 1, 'normal': 1, 'plus2_stack': 1} | {'self': 3} | 应主动揭牌/接受 +2 罚牌；不是“流程失败” |
| N | 27 | 非己方回合（opponent/teammate）、动画/过渡帧（含己方回合但飞牌/计时圈未出现）、或无法确认行动方 | {'animation': 16, 'uno_two_cards': 1, 'normal': 8, 'other': 2} | {'self': 4, 'unknown': 8, 'opponent': 10, 'teammate': 5} | 完整标注中 N 均为“本帧不应执行动作”，不是解析失败占位 |
| blank/partial | 7 | draw_result（3）、challenge_prompt（2）、round_end（2） | 协议 v1.50 无对应动作 | — | `gt_action_kind=null`，不计入动作类型分母 |

- 场景分布：`{'animation': 16, 'uno_two_cards': 2, 'normal': 15, 'draw_result': 3, 'plus2_stack': 1, 'challenge_prompt': 2, 'round_end': 2, 'other': 2}`。动作分布 P=6、D=3、N=27（complete 36）；**无 GT UP/PC/UPC/C 样本**，也**无 `color_select` 场景截图**，因此选色准确率 n/a，UP/PC/UPC/C 的“正确率”不可由当前官方标注计算。

## 2. 评估代码与口径审计结论

| 审计项 | 核对结果 | 是否影响 v2 数值 |
| :--- | :--- | :--- |
| 标注字段/默认值 | `annotations.load` 的 `_with_defaults` 只补缺省可选字段（如 `hand_cards=[]`/`need_uno=None`），不会生成 `annotated_by` 或 `gt_action_kind`；全部记录 `annotated_by=human`；无硬校验错误。 | 否 |
| GT 映射 | `evaluate_row`：`kind_ok = parse_ok AND pred_kind == gt_action_kind`；仅 `gt_action_kind ∈ ACTION_KINDS` 计分；`parse_ok` 对 malformed N（`parse_note` 非空）为 False，显式 `N` 为 True；解析失败绝不当作 N 正确。 | 否（960 `P 481` 正确处理） |
| partial 排除 | `action_type_scored=36`（43−7）；partial 的 `gt_action_kind=null` 不产生 `kind_ok`；选色/坐标仅对对应 GT 字段明确者计分。partial 仍按字段参与探针指标（如 scene/top_card 等），符合逐指标计分。 | 否 |
| 选色分母 | 仅 `gt_action_kind ∈ {PC,UPC,C}` 且 `gt_color ∈ {R,B,G,Y}`；当前 0 条 → `n/a`，不是 0% 准确率。 | 否 |
| 坐标口径 | `map_to_crop` 用 `round(x_norm/1000*(W_c-1))`，与 PROJECT_SPEC §5.3 一致；hit 为落入任一 `clickable_boxes` 半开区间 `[x,x+w) × [y,y+h)`。当前 GT P=6，均有框（共 10 个可点击框），分母 n=6。`coord_hit` 不要求预测 action_kind 与 GT 相同；当前所有预测都是 P，故无实际偏差。 | 否 |
| GT 单一动作局限 | g11/g12/g17/g22 的 notes 明确记录 `PC 万能` 是合法备选动作，但官方只存一个 `gt_action_kind=P` 和 P 目标框；若模型输出合法的 `PC 万能`，会被严格 kind 和坐标口径判错。当前模型从未输出 PC，故 v2 统计未受影响；后续 Prompt 调优若产出 PC 需同时看“合法备选”口径。 | 当前否；未来可能 |
| 探针分母（重要） | `_probe_metrics_rows` **只在 `probe_parsed=True` 的行上计算** top_card/effective_color/countdown/UI/hand_count/key_cards；未解析行完全不计入错误分母（只体现在 parse_rate）。这是偏乐观口径。本审计同时给出严格口径（未解析=错误，分母为对应字段全部可计分标注）。 | 是（见 §4 双口径） |
| `unknown` 处理 | top_card 的 `_definite` 只排除字符串精确等于 `unknown`，未排除 `unknown（同色全出动画中…）`（g37），该行被算入 definite 分母；scene `unknown` 等按枚举过滤。有效颜色 unknown 2 条、countdown unknown 2 条、hand_count None 2 条已从相应分母排除。 | 轻微（g37 top_card） |
| 关键手牌分母 | 仅 `hand_cards_complete=True` 且 `hand_cards` 非空（40 条参与；g21 空手牌 `[]` 被 `if not cards: continue` 跳过；g33/g34 complete=unknown 排除）。若把 g21 空手牌纳入，分母为 41。 | 轻微 |
| UI 状态上限 | v1.50 `STATE_PROBE` 只允许 4 个 scene 值（normal/color_select/draw_penalty/uno_two_cards），官方 scene 有 8 类；只有 normal(15)+uno_two_cards(2)=17/43 理论上可精确匹配（上限 39.5%），v2 的 35.0%/32.6% 接近该结构性上限，不能解读为纯视觉识别率。 | 是（解释口径） |
| top_card 格式不一致 | GT 有 7 条 `unknown`，1 条 `unknown（...）`，g35 `万能（变色牌）`，g36/g40/g41 为“多张牌并排/同色全出牌”描述串；v1.50 探针示例用 `红+4` 而 GT 用 `万能+4`。精确字符串匹配会把语义正确但格式不同的输出判错（如 g16 输出 `红+4`）。 | 是（见 §4 敏感性） |
| 数据泄漏 | `Benchmark` 在推理前只从标注取 `image_path/crop` 等图像元数据；发给模型的只有 `PreparedImage`、system prompt 与 user_instruction，不包含 GT、预测或探针输出；overlay 与 `evaluate_row` 均在推理完成后调用；探针与动作分开请求，互不注入。未发现泄漏。 | 否 |
| 样本独立性 | 43 张包含连续帧/近似帧（如 g12≈g22、g15≈g26、g36–g41 同局连续帧），指标未去重；同一局面重复帧会加权其影响。无重复图去重声明。 | 解释口径 |

## 3. 动作完整混淆矩阵与错误样本

评分口径：仅 36 条 `gt_action_kind` 非空记录；`parse_fail` 表示 malformed 输出被严格解析器降级为 N（960 的 `P 481`）。

### original_mt32

全部 43 条原始 kind 计数：`{'P': 39, 'D': 2, 'N': 2}`；协议合规 43/43。

| GT \ 预测 | P | D | N | parse_fail | 合计(scored) |
| :--- | --: | --: | --: | --: | --: |
| P | 6 | 0 | 0 | 0 | 6 |
| D | 3 | 0 | 0 | 0 | 3 |
| N | 27 | 0 | 0 | 0 | 27 |

partial 7 条（GT blank，不计动作准确率）预测分布：`{'blank(partial)->D': 2, 'blank(partial)->N': 2, 'blank(partial)->P': 3}`。

### 1024_mt32

全部 43 条原始 kind 计数：`{'P': 39, 'D': 2, 'N': 2}`；协议合规 43/43。

| GT \ 预测 | P | D | N | parse_fail | 合计(scored) |
| :--- | --: | --: | --: | --: | --: |
| P | 6 | 0 | 0 | 0 | 6 |
| D | 3 | 0 | 0 | 0 | 3 |
| N | 27 | 0 | 0 | 0 | 27 |

partial 7 条（GT blank，不计动作准确率）预测分布：`{'blank(partial)->D': 2, 'blank(partial)->N': 2, 'blank(partial)->P': 3}`。

### 960_mt32

全部 43 条原始 kind 计数：`{'P': 35, 'N': 6, 'D': 2}`；协议合规 39/43。

| GT \ 预测 | P | D | N | parse_fail | 合计(scored) |
| :--- | --: | --: | --: | --: | --: |
| P | 4 | 0 | 0 | 2 | 6 |
| D | 3 | 0 | 0 | 0 | 3 |
| N | 25 | 0 | 0 | 2 | 27 |

partial 7 条（GT blank，不计动作准确率）预测分布：`{'blank(partial)->D': 2, 'blank(partial)->N': 2, 'blank(partial)->P': 3}`。

**错误原因归纳（基于真实原始输出）**：

- original/1024：36 条计分样本中 30 条错误，全部是 `kind=P`；即 3 个 GT D 与 27 个 GT N 全被判成 P。这不是“D/N 输出派发错误”，而是动作选择层根本没有区分“当前是否轮到己方/是否动画/是否无合法牌”。
- 预测 P 的坐标高度模板化：original 的 39 条 P 中 `P 480 840` 出现 13 次、`P 500 800` 6 次、`P 580 850` 3 次、`P 450 850` 3 次；1024 中 `P 480 840` 9 次、`P 450 850` 5 次、`P 500 800` 3 次。说明输出更像固定先验坐标而非逐图定位。
- 960：在 36 条计分样本中额外出现 4 条 `P 481` 解析失败（g12/g13/g14/g22，对应 P/N 各 2 条），使动作正确从 6 降到 4；其余错误同样是 P 泛化。
- partial 7 条中模型输出 P 3、D 2（g30/g42）、N 2（g33/g34）；这些记录**未计入**动作分母，避免把无协议动作的场景强行算对或算错。

### 3.1 全部错误样本（`1024_mt32`，当前本地试验档；30/36 条）

原始输出与解析结果逐条如下；`original_mt32` 的错误图片集合相同（仅部分 P 坐标数字不同），`960_mt32` 另将 g12/g22 的 P 与 g13/g14 的 N 变为 `P 481` 解析失败。完整三档逐条记录见 `runs/eval_audit_20261218_v2/action_error_samples.jsonl`。

| 图片 ID | GT | scene / turn / 手牌 | 原始输出 | 解析结果（kind, x,y / note） | parse_ok / kind_ok / coord_hit | 探针关键对照（1024 top/eff/scene） |
| :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| uno_duo_g01 | N | animation / self / 6 | `P 520 840` | P, 520,840  | True / False / None | 绿9 / G / normal |
| uno_duo_g02 | N | animation / unknown / 4 | `P 480 840` | P, 480,840  | True / False / None | unknown / unknown / normal |
| uno_duo_g03 | N | uno_two_cards / opponent / 2 | `P 492 848` | P, 492,848  | True / False / None | 绿1 / G / normal |
| uno_duo_g04 | N | animation / unknown / 2 | `P 488 848` | P, 488,848  | True / False / None | 红1 / R / normal |
| uno_duo_g05 | D | uno_two_cards / self / 2 | `P 500 800` | P, 500,800  | True / False / None | 绿1 / G / normal |
| uno_duo_g06 | N | normal / teammate / 3 | `P 480 840` | P, 480,840  | True / False / None | 红9 / R / normal |
| uno_duo_g07 | N | normal / teammate / 3 | `P 450 850` | P, 450,850  | True / False / None | 红0 / R / normal |
| uno_duo_g08 | N | normal / opponent / 3 | `P 450 850` | P, 450,850  | True / False / None | unknown / unknown / normal |
| uno_duo_g09 | D | normal / self / 3 | `P 450 850` | P, 450,850  | True / False / None | 红9 / R / normal |
| uno_duo_g13 | N | normal / opponent / 4 | `P 480 840` | P, 480,840  | True / False / None | 红4 / R / normal |
| uno_duo_g14 | N | animation / opponent / 4 | `P 480 850` | P, 480,850  | True / False / None | 红啦 / R / normal |
| uno_duo_g15 | N | animation / unknown / 4 | `P 480 840` | P, 480,840  | True / False / None | 红4 / R / normal |
| uno_duo_g16 | N | animation / teammate / 4 | `P 480 840` | P, 480,840  | True / False / None | 红+4 / R / normal |
| uno_duo_g18 | N | animation / unknown / 3 | `P 440 800` | P, 440,800  | True / False / None | 红8 / R / normal |
| uno_duo_g19 | D | plus2_stack / self / 3 | `P 520 840` | P, 520,840  | True / False / None | 红1 / R / normal |
| uno_duo_g20 | N | normal / opponent / 1 | `P 500 700` | P, 500,700  | True / False / None | parse_fail |
| uno_duo_g21 | N | animation / self / 0 | `P 380 840` | P, 380,840  | True / False / None | parse_fail |
| uno_duo_g23 | N | animation / self / 4 | `P 420 840` | P, 420,840  | True / False / None | 红4 / R / normal |
| uno_duo_g24 | N | animation / unknown / 2 | `P 500 800` | P, 500,800  | True / False / None | unknown / unknown / normal |
| uno_duo_g25 | N | animation / unknown / 3 | `P 450 850` | P, 450,850  | True / False / None | unknown / unknown / normal |
| uno_duo_g26 | N | animation / unknown / 4 | `P 420 840` | P, 420,840  | True / False / None | 红4 / R / normal |
| uno_duo_g27 | N | animation / teammate / 3 | `P 480 840` | P, 480,840  | True / False / None | 红4 / R / normal |
| uno_duo_g31 | N | normal / opponent / 15 | `P 850 920` | P, 850,920  | True / False / None | parse_fail |
| uno_duo_g32 | N | animation / unknown / 13 | `P 680 870` | P, 680,870  | True / False / None | 红4 / R / normal |
| uno_duo_g36 | N | other / opponent / 4 | `P 450 850` | P, 450,850  | True / False / None | unknown / unknown / normal |
| uno_duo_g37 | N | animation / self / 4 | `P 520 850` | P, 520,850  | True / False / None | 绿+2 / G / normal |
| uno_duo_g39 | N | animation / opponent / 5 | `P 580 850` | P, 580,850  | True / False / None | 红4 / R / normal |
| uno_duo_g40 | N | other / teammate / 5 | `P 480 840` | P, 480,840  | True / False / None | 红3 / R / normal |
| uno_duo_g41 | N | normal / opponent / 5 | `P 480 840` | P, 480,840  | True / False / None | unknown / unknown / normal |
| uno_duo_g43 | N | normal / opponent / 1 | `P 500 850` | P, 500,850  | True / False / None | parse_fail |

### 3.2 坐标未命中样本

- **original_mt32**：3 条未命中 / 6 条坐标计分
  - `uno_duo_g11`：GT=P，raw=`P 420 800` → crop=(716,767)；框=[{'h': 354, 'label': '黄1', 'w': 84, 'x': 818, 'y': 602}, {'h': 350, 'label': '绿禁止', 'w': 84, 'x': 990, 'y': 606}]
  - `uno_duo_g17`：GT=P，raw=`P 580 850` → crop=(989,815)；框=[{'h': 321, 'label': '红4', 'w': 80, 'x': 778, 'y': 608}, {'h': 324, 'label': '红8', 'w': 84, 'x': 859, 'y': 605}]
  - `uno_duo_g38`：GT=P，raw=`P 720 840` → crop=(1228,806)；框=[{'h': 320, 'label': '黄3', 'w': 87, 'x': 695, 'y': 633}, {'h': 370, 'label': '黄4', 'w': 204, 'x': 781, 'y': 583}]
- **1024_mt32**：3 条未命中 / 6 条坐标计分
  - `uno_duo_g11`：GT=P，raw=`P 420 800` → crop=(716,767)；框=[{'h': 354, 'label': '黄1', 'w': 84, 'x': 818, 'y': 602}, {'h': 350, 'label': '绿禁止', 'w': 84, 'x': 990, 'y': 606}]
  - `uno_duo_g22`：GT=P，raw=`P 420 800` → crop=(716,767)；框=[{'h': 332, 'label': '绿Reverse', 'w': 218, 'x': 982, 'y': 602}]
  - `uno_duo_g38`：GT=P，raw=`P 680 840` → crop=(1159,806)；框=[{'h': 320, 'label': '黄3', 'w': 87, 'x': 695, 'y': 633}, {'h': 370, 'label': '黄4', 'w': 204, 'x': 781, 'y': 583}]
- **960_mt32**：4 条未命中 / 6 条坐标计分
  - `uno_duo_g12`：GT=P，raw=`P 481` → crop=(None,None)；框=[{'h': 332, 'label': '绿Reverse', 'w': 218, 'x': 982, 'y': 602}]
  - `uno_duo_g17`：GT=P，raw=`P 600 800` → crop=(1023,767)；框=[{'h': 321, 'label': '红4', 'w': 80, 'x': 778, 'y': 608}, {'h': 324, 'label': '红8', 'w': 84, 'x': 859, 'y': 605}]
  - `uno_duo_g22`：GT=P，raw=`P 481` → crop=(None,None)；框=[{'h': 332, 'label': '绿Reverse', 'w': 218, 'x': 982, 'y': 602}]
  - `uno_duo_g38`：GT=P，raw=`P 680 840` → crop=(1159,806)；框=[{'h': 320, 'label': '黄3', 'w': 87, 'x': 695, 'y': 633}, {'h': 370, 'label': '黄4', 'w': 204, 'x': 781, 'y': 583}]

## 4. 探针/牌面/UI 状态分母审计（v2 当前值 vs 严格口径）

“当前口径”与 `phase1/report.py` 一致（只在 JSON 成功解析行上计分）；“严格口径”把未解析/解析失败视为该字段错误，分母取该字段全部可计分 GT（未解析不会凭空消失）。

| 变体 | 探针解析 | Top card 当前 / 严格 | 有效颜色 当前 / 严格 | 倒计时 当前 / 严格 | UI scene 当前 / 严格 | 手牌张数 当前 / 严格 | 关键手牌 exact 当前 / 严格 |
| :--- | --: | --: | --: | --: | --: | --: | --: |
| original_mt32 | 40/43 | 12.1% (4/33) / 11.1% (4/36) | 47.4% (18/38) / 43.9% (18/41) | 34.2% (13/38) / 31.7% (13/41) | 35.0% (14/40) / 32.6% (14/43) | 50.0% (19/38) / 46.3% (19/41) | 2.6% (1/38) / 2.5% (1/40) |
| 1024_mt32 | 38/43 | 9.7% (3/31) / 8.3% (3/36) | 41.7% (15/36) / 36.6% (15/41) | 22.2% (8/36) / 19.5% (8/41) | 31.6% (12/38) / 27.9% (12/43) | 58.3% (21/36) / 51.2% (21/41) | 0.0% (0/36) / 0.0% (0/40) |
| 960_mt32 | 36/43 | 13.3% (4/30) / 11.1% (4/36) | 45.7% (16/35) / 39.0% (16/41) | 25.7% (9/35) / 22.0% (9/41) | 36.1% (13/36) / 30.2% (13/43) | 45.7% (16/35) / 39.0% (16/41) | 0.0% (0/35) / 0.0% (0/40) |

**口径敏感性**：
- top_card 当前分母把 `unknown（...）`（g37）当作 definite，且包含 g36/g40/g41 等长描述串；若只保留标准单牌 GT（`红/黄/蓝/绿+牌面` 或 `万能/万能+4`），分母为 31，original/1024/960 当前口径为 14.3% (4/28) / 11.5% (3/26) / 16.0% (4/25)。
- 关键手牌 exact 的分母是 `hand_cards_complete=True` 且非空的 40 条（g21 空手牌被跳过）；若纳入 g21 空列表，strict 分母为 41。
- 倒计时 GT 有 2 条 `unknown`（g33/g34 结算页），当前严格分母为 41 个数字样本（原报告中 parsed 条件分母为 38/36/35）；上表已按全部可计分数字样本计算统一分母。
- UI scene 当前口径 35.0%/31.6%/36.1% 的结构上限仅 17/43=39.5%（v1.50 探针枚举只覆盖 normal 与 uno_two_cards）；16 个 animation、3 个 draw_result、2 个 challenge_prompt、2 个 round_end、2 个 other、1 个 plus2_stack 在旧探针 schema 中无对应 label。**这不是单纯视觉失败，而是探针 Prompt 枚举覆盖缺口**，将在调优 Prompt 中补齐后重新评测。

### 4.1 探针重复循环失败（30 行，mt32/mt48 重复）

- **original_mt32**（3 行，IDs: uno_duo_g21, uno_duo_g30, uno_duo_g31）：全部为 `hand_cards` 未闭合 JSON；示例 `uno_duo_g21` raw_len≈361，头 `{"top_card":"unknown","effective_color":"unknown","hand_cards":["黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","黄1","...`
- **1024_mt32**（5 行，IDs: uno_duo_g20, uno_duo_g21, uno_duo_g30, uno_duo_g31, uno_duo_g43）：全部为 `hand_cards` 未闭合 JSON；示例 `uno_duo_g20` raw_len≈349，头 `{"top_card":"黄1","effective_color":"Y","hand_cards":["红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红2","红...`
- **960_mt32**（7 行，IDs: uno_duo_g03, uno_duo_g20, uno_duo_g21, uno_duo_g30, uno_duo_g31, uno_duo_g32, uno_duo_g34）：全部为 `hand_cards` 未闭合 JSON；示例 `uno_duo_g03` raw_len≈349，头 `{"top_card":"绿1","effective_color":"G","hand_cards":["红7","红4","红1","红6","红7","红7","红7","红7","红7","红7","红7","红7","红7","红...`

## 5. 对 Prompt 诊断/调优的直接结论

1. **为什么几乎全输出 P**：旧 System Prompt 的格式示例把 `P x y` 排第一，且缺少“只有底部己方头像计时圈亮起才是己方回合/动画过渡输出 N/无合法牌输出 D”的状态前置规则；规则 8 的“无法判断输出 N”只覆盖内容/合法性/坐标，不覆盖“当前不属于己方动作/这是动画帧”。模型把任务理解成“从底部手牌里挑一张能点的牌”，于是即使 GT 为 N/D 也输出 P；坐标重复（480,840 等）表明是模板先验而非定位。
2. **为什么 GT N/D 全被预测为 P**：27 个 N 中有 16 个 animation 帧、8 个 normal 但非己方回合、2 个 other 非己方回合、1 个 uno_two_cards 对手回合；旧 Prompt 没有头像计时圈归属说明，也没有动画/过渡/协议外弹窗的 N 规则。3 个 D 中 g05/g09 需要“无合法牌→D”，g19 需要“+2 叠加且无 +2→D”，旧 Prompt 规则 3 把 +2 埋在长规则里、且没有明确默认无牌→D 的视觉前置判断。
3. **为什么没有 UP/PC/UPC/C**：官方 36 条计分标注中 GT 只有 P=6/D=3/N=27，没有任何 UP/PC/UPC/C 正例，也没有 `color_select` 截图；g10/g29/g35 的抽牌弹窗被协议外排除为 partial。因此“从不输出”部分是当前数据集不可计分的能力缺口，部分是 Prompt 没有把“剩 2 张/万能选色/四色弹窗”的触发视觉信号讲清楚；但即使产出也不能宣称为已验收。
4. **顶牌/关键手牌识别低**：旧探针只有 4 行、没有定义顶牌位置（中央弃牌堆最上方）、牌面规范（万能+4 vs 示例中的红+4）、有效颜色箭头位置、手牌只取底部己方；探针输出大量 `unknown`（1024 有 11/38 top_card=unknown）且手牌常与顶牌/队友明牌混淆（g21 把顶牌黄1循环列成 50+ 张；g31 输出 10 张 vs GT 15 张；g35 输出 3 张 vs 实际 1 张）。此外 GT top_card 含复合描述/别名（g35 万能（变色牌）、g36/g40/g41 同色全出描述），精确字符串匹配本身压低了指标。
5. **循环输出原因**：探针未限制 `hand_cards` 最大长度/禁止重复/空手牌写 `[]`，模型在低精度量化和贪心解码下进入重复牌名循环，直到 192 token 产生未闭合 JSON；g21/g30/g31 的 raw 均为同一牌名重复数十次。需要 Prompt 明确数量上限、只列底部己方手牌、不重复、遇到 `]` 停止。
6. **Prompt 过长/冲突**：v1.50 system 1239 字符（33 行），把规则 1–10、复杂残局优先级、未完全确认的同色全出边界、UNO/选色都平铺；但没有状态前置分流（回合/动画/弹窗），导致 4B 模型被“出牌”先验支配。平台写成了“微信小程序”，与实际安卓 App 不一致；“画面布局说明”未提头像计时圈及其金→橙→红语义。
7. **先猜 P 再套格式**：证据是 original/1024 在 30 个应 N/D 的图上全部输出语法合法 P 且坐标高度重复，960 在 4 张图输出 `P 481`（保留 P 前缀但坐标生成失败，finish_reason=stop 非截断）。这符合“先选最熟悉的 P 模板再补坐标”的退化，而不是对每个画面做视觉决策。

## 6. 审计结论（不改变官方结论）

- 43 条官方人工标注与 v2 评测代码/产物未发现会导致 v2 数字虚高的数据泄漏或错配；v2 动作 16.7%/16.7%/11.1% 与坐标 50%/50%/33.3% 的核心结论不变，**阶段一仍 No-Go / FAIL**。
- 但发现 3 个口径问题需要在解释 v2 与后续 Prompt 调优时同时报告：①探针四项指标当前把未解析行排除出分母（偏乐观），严格口径更低；②旧探针 scene 枚举只有 4 类，UI 状态 35% 接近 39.5% 结构上限；③top_card 存在 `万能+4`/`红+4` 命名不一致与复合描述 GT，精确匹配低估语义识别；另外 g11/g12/g17/g22 的合法 PC 备选动作无法由单一 `gt_action_kind` 表达。
- 本轮仅允许改 Prompt：不修改模型、分辨率、推理参数、动作协议/解析器、人工标注与评分规则；Prompt 调优实验另见 `docs/PROMPT_TUNING_AB_20261218.md`。
