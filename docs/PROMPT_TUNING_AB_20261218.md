# 单变量 Prompt 调优配对评测（v1.50 vs tuned，43 张官方标注）

- 日期：2026-12-18；配对 run：`runs/game_duo_prompt_v150_20261218_v3/` 与 `runs/game_duo_prompt_tuned_20261218_v3/`；汇总产物：`runs/game_duo_prompt_ab_20261218_v3/`。
- 固定条件：**模型、量化、llama.cpp、分辨率 1024×576、`max_tokens=32`、`temperature=0`、`cache_prompt=false`、`--extra-latency 2`、动作协议/解析器、43 条官方人工标注、评分规则全部未改**；唯一变量是 Prompt 文本（动作 System Prompt 与诊断 Probe Prompt），差异见 `docs/PROMPT_DIFF_20261218.md`。
- 标注仍为 36 complete / 7 partial / 0 unannotated（43）；partial 动作不计入 n=36；选色仍因无 PC/UPC/C 样本为 n/a。
- 配置快照哈希一致：v150 `0f13c88af4cbe561…` / tuned `0f13c88af4cbe561…`；与 v2 config 相同（`0f13c88a…`）。
- 复现性：v150 臂与 v2 `1024_mt32` 的 43 条原始动作输出完全相同 43/43，探针原始输出完全相同 43/43（确定性 greedy 解码验证）。

## 1. 配对结果总览

| 指标 | v1.50 Prompt（配对重跑） | tuned Prompt | 变化 |
| :--- | --: | --: | --: |
| 动作类型准确率（n=36） | 16.7% (6/36) | 72.2% (26/36) | +20 条 |
| 协议合规率 | 100.0% (43/43) | 100.0% (43/43) | +0 条 |
| 坐标命中率（n=6） | 50.0% (3/6) | 16.7% (1/6) | -2 条 |
| 选色准确率 | n/a | n/a | — |
| 探针 JSON 解析率 | 88.4% (38/43) | 100.0% (43/43) | — |
| Top card 当前口径 | 9.7% (3/31) | 19.4% (7/36) | — |
| Top card 严格口径 | 8.3% (3/36) | 19.4% (7/36) | — |
| 有效颜色 当前口径 | 41.7% (15/36) | 31.7% (13/41) | — |
| 有效颜色 严格口径 | 36.6% (15/41) | 31.7% (13/41) | — |
| 倒计时 当前口径 | 22.2% (8/36) | 53.7% (22/41) | — |
| 倒计时 严格口径 | 19.5% (8/41) | 53.7% (22/41) | — |
| UI 状态 当前口径 | 31.6% (12/38) | 62.8% (27/43) | — |
| UI 状态 严格口径 | 27.9% (12/43) | 62.8% (27/43) | — |
| 手牌张数 当前口径 | 58.3% (21/36) | 48.8% (20/41) | — |
| 手牌张数 严格口径 | 51.2% (21/41) | 48.8% (20/41) | — |
| 关键手牌 exact 当前口径 | 0.0% (0/36) | 2.5% (1/40) | — |
| 关键手牌 exact 严格口径 | 0.0% (0/40) | 2.5% (1/40) | — |

> 当前口径与 `phase1/report.py` 一致（探针未解析行不进入该字段分母）；严格口径把未解析视为错误并把该字段全部可计分 GT 作分母。Top card 另有标准化单牌子集见 §3。

## 2. 动作类型与混淆矩阵

### v1.50 Prompt

- 43 条原始 kind 分布：`{'P': 39, 'D': 2, 'N': 2}`；协议失败 ID：无；HTTP error=0；stop=43/43、length=0。
- scored n=36，正确 6；分类别 recall：P 6/6，D 0/3，N 0/27；precision：P 0.1667，D None，N None。
- 多数类基线：全预测 N = 27/36 (75.0%)，全预测 P = 6/36 (16.7%)，全预测 D = 3/36 (8.3%)；因此总体 accuracy 必须同时结合 P/D/N 各类 recall 与 precision 解读。partial 7 条预测分布：`{'P': 3, 'D': 2, 'N': 2}`（不计分）。

| GT \ 预测 | P | D | N | parse_fail | 合计 |
| :--- | --: | --: | --: | --: | --: |
| P | 6 | 0 | 0 | 0 | 6 |
| D | 3 | 0 | 0 | 0 | 3 |
| N | 27 | 0 | 0 | 0 | 27 |

### tuned Prompt

- 43 条原始 kind 分布：`{'N': 38, 'P': 5}`；协议失败 ID：无；HTTP error=0；stop=43/43、length=0。
- scored n=36，正确 26；分类别 recall：P 2/6，D 0/3，N 24/27；precision：P 0.4，D None，N 0.7742。
- 多数类基线：全预测 N = 27/36 (75.0%)，全预测 P = 6/36 (16.7%)，全预测 D = 3/36 (8.3%)；因此总体 accuracy 必须同时结合 P/D/N 各类 recall 与 precision 解读。partial 7 条预测分布：`{'N': 7}`（不计分）。

| GT \ 预测 | P | D | N | parse_fail | 合计 |
| :--- | --: | --: | --: | --: | --: |
| P | 2 | 0 | 4 | 0 | 6 |
| D | 0 | 0 | 3 | 0 | 3 |
| N | 3 | 0 | 24 | 0 | 27 |

## 3. 牌面拆解 / UI 状态 / 手牌 / 倒计时（探针）

| 指标 | v1.50 当前 / 严格 | tuned 当前 / 严格 |
| :--- | --: | --: |
| 探针解析率 | 88.4% (38/43) | 100.0% (43/43) |
| Top card（全部 definite） | 9.7% (3/31) / 8.3% (3/36) | 19.4% (7/36) / 19.4% (7/36) |
| Top card（标准单牌子集） | 11.5% (3/26) / 9.7% (3/31) | 22.6% (7/31) / 22.6% (7/31) |
| 有效颜色 | 41.7% (15/36) / 36.6% (15/41) | 31.7% (13/41) / 31.7% (13/41) |
| 倒计时 | 22.2% (8/36) / 19.5% (8/41) | 53.7% (22/41) / 53.7% (22/41) |
| UI 状态 | 31.6% (12/38) / 27.9% (12/43) | 62.8% (27/43) / 62.8% (27/43) |
| 手牌张数 | 58.3% (21/36) / 51.2% (21/41) | 48.8% (20/41) / 48.8% (20/41) |
| 关键手牌 exact | 0.0% (0/36) / 0.0% (0/40) | 2.5% (1/40) / 2.5% (1/40) |

- 关键手牌 mean recall / precision：v1.50 当前 39.7% / 44.9%，严格 35.7% / 40.4%；tuned 当前 46.0% / 50.2%，严格 46.0% / 50.2%。
- 探针解析失败：v1.50 5 行（uno_duo_g20, uno_duo_g21, uno_duo_g30, uno_duo_g31, uno_duo_g43）；tuned 0 行（无）。
- UI scene 输出分布：v1.50 `{'normal': 37, 'draw_penalty': 1}`；tuned `{'animation': 26, 'normal': 12, 'draw_result': 1, 'challenge_prompt': 2, 'round_end': 2}`。
- top_card 输出 unknown 数：v1.50 11；tuned 6。手牌 len!=GT count 的解析行：v1.50 15；tuned 21。

## 4. 推理耗时

| 臂 | 基础 N=43 P50 / P95 / P99 / Max (ms) | 仅延迟 N=86 P50 / P95 / P99 / Max (ms) | prompt_tokens 均值 | prompt_ms P50/P95 | predicted_ms P50/P95 |
| :--- | :--- | :--- | --: | --: | --: |
| v1.50 | 782.7 / 795.8 / 828.0 / 848.2 | 840.4 / 850.2 / 852.8 / 855.6 | 1487.0 | 622.2/632.5 | 129.8/136.1 |
| tuned | 660.9 / 775.9 / 779.7 / 780.0 | 702.9 / 826.1 / 831.1 / 833.1 | 1435.0 | 616.3/627.8 | 15.0/129.9 |

## 5. 配对逐图变化与具体错误样本

### 5.1 改善（v1.50 错 → tuned 对）（24 条）

| 图片 ID | GT | scene/turn/hc | v1.50 原始输出 → 解析 | tuned 原始输出 → 解析 | v1.50 kind_ok / coord | tuned kind_ok / coord |
| :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| uno_duo_g01 | N | animation/self/6 | `P 520 840` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g02 | N | animation/unknown/4 | `P 480 840` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g03 | N | uno_two_cards/opponent/2 | `P 492 848` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g04 | N | animation/unknown/2 | `P 488 848` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g06 | N | normal/teammate/3 | `P 480 840` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g07 | N | normal/teammate/3 | `P 450 850` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g08 | N | normal/opponent/3 | `P 450 850` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g13 | N | normal/opponent/4 | `P 480 840` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g14 | N | animation/opponent/4 | `P 480 850` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g15 | N | animation/unknown/4 | `P 480 840` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g16 | N | animation/teammate/4 | `P 480 840` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g18 | N | animation/unknown/3 | `P 440 800` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g20 | N | normal/opponent/1 | `P 500 700` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g21 | N | animation/self/0 | `P 380 840` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g23 | N | animation/self/4 | `P 420 840` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g24 | N | animation/unknown/2 | `P 500 800` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g25 | N | animation/unknown/3 | `P 450 850` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g26 | N | animation/unknown/4 | `P 420 840` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g27 | N | animation/teammate/3 | `P 480 840` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g31 | N | normal/opponent/15 | `P 850 920` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g32 | N | animation/unknown/13 | `P 680 870` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g36 | N | other/opponent/4 | `P 450 850` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g37 | N | animation/self/4 | `P 520 850` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |
| uno_duo_g43 | N | normal/opponent/1 | `P 500 850` → P (ok=True) | `N` → N (ok=True) | False / None | True / None |

### 5.2 回归（v1.50 对 → tuned 错）（4 条）

| 图片 ID | GT | scene/turn/hc | v1.50 原始输出 → 解析 | tuned 原始输出 → 解析 | v1.50 kind_ok / coord | tuned kind_ok / coord |
| :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| uno_duo_g11 | P | normal/self/7 | `P 420 800` → P (ok=True) | `N` → N (ok=True) | True / False | False / False |
| uno_duo_g12 | P | normal/self/5 | `P 580 840` → P (ok=True) | `N` → N (ok=True) | True / True | False / False |
| uno_duo_g17 | P | normal/self/4 | `P 480 800` → P (ok=True) | `N` → N (ok=True) | True / True | False / False |
| uno_duo_g38 | P | normal/self/6 | `P 680 840` → P (ok=True) | `N` → N (ok=True) | True / False | False / False |

### 5.3 仍错误（两臂都错）（6 条）

| 图片 ID | GT | scene/turn/hc | v1.50 原始输出 → 解析 | tuned 原始输出 → 解析 | v1.50 kind_ok / coord | tuned kind_ok / coord |
| :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| uno_duo_g05 | D | uno_two_cards/self/2 | `P 500 800` → P (ok=True) | `N` → N (ok=True) | False / None | False / None |
| uno_duo_g09 | D | normal/self/3 | `P 450 850` → P (ok=True) | `N` → N (ok=True) | False / None | False / None |
| uno_duo_g19 | D | plus2_stack/self/3 | `P 520 840` → P (ok=True) | `N` → N (ok=True) | False / None | False / None |
| uno_duo_g39 | N | animation/opponent/5 | `P 580 850` → P (ok=True) | `P 580 850` → P (ok=True) | False / None | False / None |
| uno_duo_g40 | N | other/teammate/5 | `P 480 840` → P (ok=True) | `P 550 850` → P (ok=True) | False / None | False / None |
| uno_duo_g41 | N | normal/opponent/5 | `P 480 840` → P (ok=True) | `P 550 800` → P (ok=True) | False / None | False / None |

### 5.4 partial 7 条（不计动作分，仅观察输出变化）（7 条）

| 图片 ID | GT | scene/turn/hc | v1.50 原始输出 → 解析 | tuned 原始输出 → 解析 | v1.50 kind_ok / coord | tuned kind_ok / coord |
| :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| uno_duo_g10 | blank(partial) | draw_result/self/3 | `P 500 800` → P (ok=True) | `N` → N (ok=True) | None / None | None / None |
| uno_duo_g29 | blank(partial) | draw_result/self/6 | `P 480 840` → P (ok=True) | `N` → N (ok=True) | None / None | None / None |
| uno_duo_g30 | blank(partial) | challenge_prompt/self/9 | `D` → D (ok=True) | `N` → N (ok=True) | None / None | None / None |
| uno_duo_g33 | blank(partial) | round_end/unknown/None | `N` → N (ok=True) | `N` → N (ok=True) | None / None | None / None |
| uno_duo_g34 | blank(partial) | round_end/unknown/None | `N` → N (ok=True) | `N` → N (ok=True) | None / None | None / None |
| uno_duo_g35 | blank(partial) | draw_result/self/1 | `P 580 840` → P (ok=True) | `N` → N (ok=True) | None / None | None / None |
| uno_duo_g42 | blank(partial) | challenge_prompt/self/2 | `D` → D (ok=True) | `N` → N (ok=True) | None / None | None / None |

### 5.5 坐标命中变化（GT P=6）

- v1.50 命中：uno_duo_g12, uno_duo_g17, uno_duo_g28
- tuned 命中：uno_duo_g28

- 改善 ID（24）：uno_duo_g01, uno_duo_g02, uno_duo_g03, uno_duo_g04, uno_duo_g06, uno_duo_g07, uno_duo_g08, uno_duo_g13, uno_duo_g14, uno_duo_g15, uno_duo_g16, uno_duo_g18, uno_duo_g20, uno_duo_g21, uno_duo_g23, uno_duo_g24, uno_duo_g25, uno_duo_g26, uno_duo_g27, uno_duo_g31, uno_duo_g32, uno_duo_g36, uno_duo_g37, uno_duo_g43
- 回归 ID（4）：uno_duo_g11, uno_duo_g12, uno_duo_g17, uno_duo_g38
- 仍错 ID（6）：uno_duo_g05, uno_duo_g09, uno_duo_g19, uno_duo_g39, uno_duo_g40, uno_duo_g41

## 6. 机器可读产物

- `runs/game_duo_prompt_ab_20261218_v3/paired_summary.json`：两臂全部统计与哈希。
- `runs/game_duo_prompt_ab_20261218_v3/paired_predictions.jsonl`：43 图动作、坐标、探针逐图配对（含 v1.50/tuned 原始输出与解析）。
- `runs/game_duo_prompt_ab_20261218_v3/paired_probes.jsonl`：43 图探针逐图配对原始输出。
- 两臂标准 run 产物与精确 Prompt 文本：`runs/game_duo_prompt_v150_20261218_v3/`、`runs/game_duo_prompt_tuned_20261218_v3/`。

## 7. 诊断结论、门槛对照与是否继续本地 4B

### 7.1 单变量调优实际改变了什么

- **格式/协议层明显改善**：探针 JSON 解析率从 88.4% (38/43) 升到 100% (43/43)，v1.50 的 5 条 `hand_cards` 牌名循环至未闭合 JSON 全部消失；动作原始输出 43/43 为合法协议（`N` 38 条、`P` 5 条，无 `D`、无 parse_fail），两臂协议合规率同为 100%，HTTP error=0、finish_reason=stop 43/43。
- **粗粒度状态字段改善**：UI scene 严格 27.9%→62.8%（旧枚举结构上限仅 39.5%，新枚举覆盖 animation/challenge_prompt/draw_result/round_end）；倒计时严格 19.5%→53.7%；Top card 严格 8.3%→19.4%（标准单牌子集 9.7%→22.6%）；关键手牌 mean recall/precision 严格 35.7%/40.4%→46.0%/50.2%。
- **细粒度识别没有过关，部分反而下降**：有效颜色严格 36.6%→31.7%；手牌张数严格 51.2%→48.8%（解析行 len!=GT 21/43，12 条少 1 张，主要是漏掉 `万能`，另有 g01 把 6 张读成 5 张且牌面为虚构的 `红+2/绿+4`）；关键手牌 exact 仅 0/40→1/40（仅 g24），远不可用。
- **动作准确率上升是多数类坍缩，不是动作决策能力提升**：tuned 的 72.2% (26/36) 仍低于“全预测 N”的 75.0% (27/36) 基线；其混淆矩阵为 P→P 2、P→N 4、D→N 3、N→P 3、N→N 24。相较 v1.50，P recall 从 6/6 降到 2/6，D recall 仍 0/3，N recall 24/27；`D` 预测数=0，`N` 原始输出占 38/43。坐标命中反而从 3/6 降到 1/6（仅 g28；g11/g12/g17/g38 四个 GT=P 被改判 N）。因此总 accuracy +20 条基本来自把原先一律 P 的样本改成 N，并未获得区分“己方回合可出牌 / 无合法牌 D / 非己方回合 N”的能力。
- **耗时**：tuned 基础 N=43 P50/P95=660.9/775.9 ms，仅延迟 N=86 P50/P95=702.9/826.1 ms，均通过 ≤2500 ms P95 门槛；v1.50 为 782.7/795.8 ms 与 840.4/850.2 ms。tuned 略快主要因为输出短 `N` 的样本增多（predicted_ms P50 129.8→15.0），不是视觉编码变快（prompt_ms P50 622.2→616.3 基本不变）。

### 7.2 为什么仍然失败（基于真实样本）

- **为什么旧 Prompt 几乎全 P / N、D 全错**：已由 §5.1/§5.3 证实——调优把 N 规则前置后，24 条 GT=N 被纠正；但模型是“遇不确定就输出 N”，没有学会状态/合法牌判断。3 条 GT=D 全部变 N：g05（uno_two_cards/self，探针手牌 `绿1, 绿Reverse`，却把 scene 判成 animation 并输出 N）、g09（normal/self，手牌 `黄9, 红1, 绿禁止, 红禁止`，无合法牌但输出 N）、g19（plus2_stack/self，顶牌 `红+2`、有效色 R，手牌 `红1, 黄4, 红1`，应 D 而非 N）。模型没有执行“+2 叠加/无合法牌→D”的视觉判定，仍是用 N 兜底。
- **新 Prompt 的 N 先验也吞掉了真 P**：6 张 GT=P 全部是 normal/self，tuned 只对 g22/g28 输出 P；g11、g38 的探针 scene 被误判为 animation（直接触发 Prompt 的 animation→N 规则），g12、g17 探针 scene 正确为 normal 仍输出 N。g39/g40/g41 三张 GT=N 反而输出 P（g40/g41 探针 scene 为 normal/animation 且顶牌误读 `红+2`），说明模型对计时圈/归属和牌面都没有稳定识别。
- **P 坐标仍高度模板化**：tuned 仅有的 5 条 P 输出为 `P 480 800`（g22）、`P 520 800`（g28）、`P 580 850`（g39）、`P 550 850`（g40）、`P 550 800`（g41）；只有 g28 坐标落在点击框内，其余 4 条均不受视觉定位支持，属于固定模板先验。
- **顶牌/关键手牌低分的根因是细粒度牌面识别而非规则缺失**：调优后仍仅 7/36 顶牌完全匹配；典型误读如 g01 `万能+4→绿7`、g02 `绿2→蓝7`、g03 `蓝Reverse→绿禁止`、g05 `万能→红7`、g06 `万能→红9`、g07 `红9→红+2`、g09 `红9→红7`、g12/g22 `绿0→红4`，模型对万能/数字/颜色/功能牌存在系统性混淆；g35/g36/g37/g40/g41 的 GT 是复合描述或 unknown，精确匹配口径本身也偏低，但即使只看 31 张标准单牌也只对 7 张。手牌侧，g11/g12/g13/g15 漏掉 `万能`（7 张 GT 读成 6 张、5 张读成 4 张、4 张读成 3 张），g14 把 `万能` 误读成 `红1`，g01/g02/g03/g06/g07 则虚构或改写了数字/颜色（`绿+4`、`绿0`、`红1` 等），所以张数 48.8%、exact 2.5% 不是 Prompt 能补齐的。
- **倒计时虽升到 53.7%，但错误仍有明显 OCR 缺失/错位**：g11 GT=154→24、g12 127→7、g17 105→45、g18 100→40、g19 96→186、g35 86→146、g36 262→22、g42 234→34；模型常丢掉十位/分秒或读错区域。有效颜色在调优后从 36.6% 降到 31.7%，大量预测 G/UNKNOWN（如 R→G 3 条、R→UNKNOWN 8 条、Y→UNKNOWN 6 条），说明“中央箭头/环”定义没有带来稳定视觉 grounding。UI scene 的 62.8% 也主要来自对 animation 的过预测（normal→animation 8 条、uno_two_cards→animation 2 条、draw_result→animation 1 条），不是 98% 级 UI 理解。

### 7.3 与冻结 Phase 1 门槛对照

| 门槛（`PROJECT_SPEC.md` v1.50） | 要求 | v1.50（配对） | tuned | 是否通过 |
| :--- | --: | --: | --: | :---: |
| 动作类型准确率 | ≥90% | 16.7% (6/36) | 72.2% (26/36)，仍低于全 N 75.0% | FAIL |
| 协议/动作合法性 | ≥90% | 100% (43/43) | 100% (43/43) | 输出格式 PASS，但动作选择/语义 FAIL |
| 坐标命中率 | ≥98% | 50.0% (3/6) | 16.7% (1/6) | FAIL |
| 顶牌识别 | ≥95% | 8.3% (3/36) | 19.4% (7/36)（标准单牌 22.6%, 7/31） | FAIL |
| 有效颜色识别 | ≥95% | 36.6% (15/41) | 31.7% (13/41) | FAIL |
| 手牌张数 | ≥95% | 51.2% (21/41) | 48.8% (20/41) | FAIL |
| 关键手牌 exact | ≥95% | 0.0% (0/40) | 2.5% (1/40) | FAIL |
| UI 状态 | ≥98% | 27.9% (12/43) | 62.8% (27/43) | FAIL |
| 选色准确率 | — | n/a（无 GT PC/UPC/C） | n/a | 无正例，不能宣称通过 |
| 延迟 P95 | ≤2500 ms | 795.8 ms（独立 850.2 ms） | 775.9 ms（独立 826.1 ms） | PASS |

### 7.4 最终建议

- **明确建议停止当前本地 `Qwen3-VL-4B-Instruct` Q4_K_M 路线的 Prompt 迭代，不要继续在本 4B 上反复改 Prompt。** 本轮单变量调优把协议合规、JSON 解析、循环失败、倒计时/粗粒度 scene 和顶牌从“极低”拉到“仍远离门槛”，但动作选择仍低于多数类基线（72.2% < 75.0%），P/D 判别（2/6、0/3）与坐标（1/6）无可用提升，关键手牌 exact 仅 2.5%、顶牌 19.4%、有效颜色 31.7%、UI 62.8%。这些瓶颈主要是 4B Q4 模型的细粒度中文牌面 OCR、空间归属（头像计时圈/顶牌/己方手牌）和回合状态判断能力不足，不是 Prompt 文本长度或措辞可以修复的。
- **Phase 1 结论不变：FAIL / No-Go**，不进入 Phase 2/3；不进行自动点击、自动出牌、自动 UNO 或任何游戏输入。
- **按 `PROJECT_SPEC.md` §1.3 的止损路径**：下一步应转为评估云端非思考快速视觉 API（或经用户明确批准后更换更强的本地模型/量化）来做同口径离线验证；在未获授权前不调用外部服务、不改模型/分辨率/解析评分规则。当前 43 张人工标注与 v2/v1 原始产物均未改动，Prompt 调优 A/B 仅作为“已排除 Prompt 作为主因”的证据留存。
