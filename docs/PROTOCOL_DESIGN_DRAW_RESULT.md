# 抽牌后「保留 / 打出」弹窗的协议设计建议（仅设计稿，未实现）

- 状态：**设计建议 / 待人工确认**。冻结协议 `PROJECT_SPEC.md` v1.50 的 `phase1/protocol.py`、`phase1/prompt.py` **均未修改**；在人工确认前，任何解析器、prompt、执行器都不加入下列新语法。
- 触发原因：真实游戏截图 `uno_duo_g10` 目视预读（**非真值**）显示，抽牌后出现「保留 / 打出」选择弹窗；现有协议动作集合只有 `P / UP / PC / UPC / C / D / N`，没有动作可以表达“保留刚抽到的牌”或“打出刚抽到的牌”，且 `D` 在 v1.50 中已经同时承担两种语境（普通回合主动摸牌、无 +2 时接受 +2 罚牌）。
- 阶段边界：本设计只讨论离线协议与标注口径，不实现自动点击/自动出牌/自动喊 UNO/自动挂机或任何状态机运行时代码（阶段二/三）。

## 1. 结论摘要（建议方案）

| 问题 | 建议 | 理由 |
|:--|:--|:--|
| 是否增加 `DRAW_RESULT` UI 状态？ | **是**，加入 UI 状态（人工标注 `scene`、下一版 STATE_PROBE `scene` 枚举、未来状态机状态），但**不**作为动作语法前缀 | 场景决定哪些动作合法；动作语法保持无状态，与 v1.50 风格一致 |
| 是否增加 `KEEP` 与 `PLAY_DRAWN` 动作？ | **是**，作为两个新动作动词；不占用 `D` 的第三种含义 | `D` 已有两义（主动摸牌 / 接受 +2），再加第三义会让动作语义完全依赖上下文，日志不可审计 |
| 如何区分普通摸牌 / +2 罚牌 / 摸牌后决策？ | 用**进入 `DRAW_RESULT` 的来源**区分：`draw_origin = voluntary_draw | penalty_draw`；动作 `D` 的含义由**当前状态**决定；抽牌后弹窗只允许 `KEEP / PLAY_DRAWN` | 不新增重复的 `DRAW_RESULT_PENALTY` 状态，直到真实游戏证明两种来源弹窗 UI/选项不同 |
| `PLAY_DRAWN` 是否需要坐标？ | **建议不需要手牌坐标**（动作本身指向弹窗的「打出」按钮）；若后续要求模型输出按钮坐标，再以可选形式加入 `PLAY_DRAWN x y` | 「打出」是固定弹窗按钮，不是底部手牌区域；手牌被弹窗覆盖时坐标口径不一致 |
| 变色 / 喊 UNO 复合怎么处理？ | 提议保留复合动作：`PLAY_DRAWN_C R|B|G|Y`、`UP_DRAWN`、`UP_DRAWN_C R|B|G|Y`（见 §2.3） | 与既有 `P / UP / PC / UPC` 的复合逻辑一致，避免两轮决策挤占倒计时 |
| 现有 v1.50 兼容性 | 全部旧动作在旧状态下的含义不变；新增动作只在 `DRAW_RESULT` 合法；不改变 `C`、`D`、`N` 的旧语义 | 既有实验数据与解析回归可复用 |

## 2. 建议协议草案（vNEXT，仅文本提案，未写入代码）

### 2.1 UI 状态（语义层）

在人工标注与分析层，`draw_result` 已加入 `phase1/annotations.py` 的 `SCENES`（仅标注枚举，不是协议解析器改动）。建议下一版诊断探针 prompt 的 `scene` 枚举更新为：

```
normal / color_select / draw_penalty / uno_two_cards / draw_result
```

并可由下游状态机补充只读元数据（不来自模型输出）：

- `draw_origin`：`voluntary_draw`（普通回合主动 `D` 摸牌后出现弹窗）或 `penalty_draw`（接受 +2 罚牌后出现的弹窗；**真实游戏是否存在该弹窗需人工截图确认**）。
- `drawn_card`：可选，人工标注/调试用；**不作为模型回复格式的一部分**。

### 2.2 建议新增动作语法（在冻结正则之后追加，不改旧分支）

冻结 v1.50 正则（`phase1/protocol.py`）保持不变：

```
^(UPC|PC)\s+(\d{1,4})\s+(\d{1,4})\s+([RBGY])$
|^(UP|P)\s+(\d{1,4})\s+(\d{1,4})$
|^(C)\s+([RBGY])$
|^(D)$
|^(N)$
```

vNEXT 建议**只追加**（优先级放在旧分支之前或单独匹配，仍要求整行精确匹配、不搜索后续行）：

```
^(KEEP)$
|^(PLAY_DRAWN)$
|^(PLAY_DRAWN_C)\s+([RBGY])$
|^(UP_DRAWN)$
|^(UP_DRAWN_C)\s+([RBGY])$
```

说明：

1. `KEEP`：点击弹窗「保留」，把抽到的牌留在手里，结束本次摸牌决策。无坐标、无色、无 UNO。
2. `PLAY_DRAWN`：点击弹窗「打出」，打出刚抽到的牌。**不**带坐标；执行器使用配置中固定/适配的弹窗按钮点击目标（建议作为执行器配置，而不是模型坐标）。仅当抽到的牌不需要选色、也不需要先喊 UNO 时使用。
3. `PLAY_DRAWN_C R|B|G|Y`：抽到的是万能牌 / 万能 +4，需要「打出并选色」时使用；颜色紧跟动作名之后，与 `C R` 风格一致。
4. `UP_DRAWN` / `UP_DRAWN_C R|B|G|Y`：打出刚抽到的牌后己方手牌将只剩 1 张、需要先按 UNO 再点「打出」时使用。如果实际界面要求先点 UNO 再选色再点「打出」，执行顺序由执行器定义为 UNO → 颜色 → 「打出」（或按实测 UI 调整，见 §6 待确认问题）。
5. 严格解析失败（如 `PLAY_DRAWN x y`、颜色非法、小写、多行）仍然一律降级为 `N`，绝不猜测意图；`N` 不触发任何点击。
6. 备选方案（**不推荐**）：不加新动作，在 `DRAW_RESULT` 状态下把 `D` 重解释为“保留/打出”或把 `P` 重解释为“点按钮”。这会破坏 `D` 的已有两义、使历史动作可读性下降、也让两个实验的准确率不可直接比较；如人工评审希望最小语法变更，可另行讨论，但需明确版本升级与重新标注/重跑。

### 2.3 各 UI 状态下允许的动作（建议）

| 当前 UI 状态 | 允许动作 | 动作语义 | 禁止动作（解析后降级 N / 不执行） |
|:--|:--|:--|:--|
| `normal`（轮到己方） | `P / UP / PC / UPC / D / N` | 出牌 / 喊 UNO 后出牌 / 出牌选色 / 喊 UNO 出牌选色 / 主动摸牌 / 放弃 | `KEEP / PLAY_DRAWN / PLAY_DRAWN_C / UP_DRAWN / UP_DRAWN_C`；`C` 仅选色弹窗合法 |
| `color_select` | `C R/B/G/Y`（或按冻结规则既有允许复合动作，以实测为准） | 独立选色 | `KEEP / PLAY_DRAWN*` |
| `draw_penalty`（+2 叠加/罚牌） | 有 +2 时按冻结规则出 +2（`P/PC/UP/UPC` 等既有形式）；无 +2 时 `D` | 叠加 / 接受 +2 罚牌 | `KEEP / PLAY_DRAWN*` |
| `draw_result`（抽牌后「保留 / 打出」弹窗） | `KEEP / PLAY_DRAWN / PLAY_DRAWN_C R|B|G|Y / UP_DRAWN / UP_DRAWN_C R|B|G|Y / N` | 保留 / 打出（含选色、喊 UNO 复合） | `P/UP/PC/UPC/C/D`：**全部禁止**，不得点击底部手牌或再次摸牌 |
| `uno_two_cards` | 视实际弹窗而定（不在本设计范围） | — | 本设计不改变 |

**关键区分规则**（解决普通摸牌 / +2 罚牌 / 摸牌后决策的歧义）：

1. **普通摸牌（voluntary_draw）**：状态 `normal` 下模型输出 `D` → 执行器点击摸牌堆 → 等动画结束 → 重新截图。若截图进入 `draw_result`，下一轮推理**只能**输出 `KEEP / PLAY_DRAWN*`；若没有弹窗（直接进入对方回合或己方继续），状态回到 `normal`/对手回合，由 UI 状态识别决定，不能凭空假设弹窗。
2. **+2 罚牌（penalty_draw）**：状态 `draw_penalty` 下无 +2 可叠加时模型输出 `D` → 接受罚牌、摸 2 张 → 等动画结束 → 重新截图。若真实游戏抽 2 张后也出现「保留 / 打出」弹窗（**待人工用真实截图确认**），则同样进入 `draw_result`，但 `draw_origin=penalty_draw`；是否允许“打出其中一张罚牌”必须按游戏实际 UI 与规则确认，未确认前建议执行器在 `penalty_draw` 来源的 `draw_result` 中**只接受 KEEP**（或保守不动），不得复用普通摸牌的 `PLAY_DRAWN` 语义。
3. **摸牌后决策（draw_result）**：只在检测到弹窗（`scene=draw_result`）时允许 `KEEP` / `PLAY_DRAWN*`；`D` 在此状态无效，避免“摸牌后又摸一张”。`draw_result` 下旧动作 `P x y` 一律拒绝，避免误点被弹窗覆盖的手牌区域。
4. `D` 的语义总结（由状态决定，词法不变）：`normal` → 主动摸牌；`draw_penalty` → 接受 +2 罚牌；`draw_result` → **非法**。日志必须同时记录 `state` 与 `draw_origin`，保证“动作 + 状态”可审计。

### 2.4 状态转换（建议，仅离线描述）

```
normal --[D: voluntary_draw]--> DRAWING --(screenshot)--> draw_result (draw_origin=voluntary_draw)
                                                   \-----> normal / opponent turn（未出现弹窗）
draw_result --[KEEP]--> normal（下回合/对手回合，按新截图定状态）
draw_result --[PLAY_DRAWN / PLAY_DRAWN_C]--> (可选 color_select) --> normal / round_end
draw_result --[UP_DRAWN / UP_DRAWN_C]--> 先按 UNO，再按 PLAY_DRAWN 流程
draw_penalty --[D: penalty_draw]--> DRAWING --> (若出现弹窗) draw_result (draw_origin=penalty_draw) / normal
```

- **首次验收前不实现状态机**；此处只定义语义，供人工评审。
- 执行器若收到不合法动作：严格解析器可保持旧签名 `parse_action(text, fence)`，或由后续新增的“状态门控”函数返回 `N` 并在日志写 `parse_note="action_not_allowed_in_state"`；在确认前不修改现有 `phase1/protocol.py`。

## 3. 与人工标注工作流的衔接（当前已可做的部分）

- `phase1/annotations.py` 已支持 `scene=draw_result`（新增场景枚举），g10 可立即标为 `scene=draw_result` 并在 `notes` / `special_rules` 记录“抽牌后保留/打出弹窗”“抽到万能+4”等事实。
- `gt_action_kind` 目前仍严格限制为冻结协议动作集合 `{P, UP, PC, UPC, C, D, N}`，**在人工确认 vNEXT 语法前**不写入 `KEEP`/`PLAY_DRAWN`（工具会拒绝非法值）。g10 的真值动作可先留在 `notes` 中说明，`gt_action_kind` 暂时留空 → 记录状态为 `partial`，不伪造、不强行套用旧动作。
- g10 的 `clickable_boxes`：当前字段定义是“crop 像素下的可点击矩形（手牌露出区域等）”，可直接用于标注弹窗「保留」「打出」按钮的像素区域（label 建议 `keep_button` / `play_drawn_button`）以及手牌区域；坐标口径不变（原图/裁剪画布像素，工具栏自动派生归一化坐标）。若确认要长期区分按钮/手牌，可在后续为 box 增加可选 `role` 字段（待确认，本次不改 schema）。
- STATE_PROBE 当前冻结 prompt 的 `scene` 枚举只有 `normal/color_select/draw_penalty/uno_two_cards`；在确认前不修改冻结 prompt，因此下一轮探针如果仍用旧 prompt，无法直接识别 `draw_result`——请在采集清单/实验日志中记录此限制，确认后再更新。

## 4. 倒计时与两次推理的时延预算（基于现有实测，仅估算）

抽牌后弹窗场景至少需要两次模型调用：第一次在 `normal`/`draw_penalty` 判断 `D`（或决定出牌），等待摸牌动画后截新图，第二次在 `draw_result` 判断 `KEEP`/`PLAY_DRAWN`。用已测数据做上限估算（完整见 `docs/RESOLUTION_PERFORMANCE_REVIEW_20261217.md`）：

| 分辨率 | 动作请求 P50 / P95 | 探针最慢失败行 | 两次动作推理 P95 粗估（2 × 动作 P95） | 备注 |
|:--|--:|--:|--:|:--|
| original (1706×960) | 1708.9 / 1785.4 ms | 4205.0 ms | ≈ 3.6 s | 两次推理最稳妥但最慢；3.6s 在多数 >10s 倒计时内可行 |
| 1024 (1024×576) | 716.1 / 735.7 ms | 3231.8 ms | ≈ 1.5 s | 速度与协议合规均好（100% 合规） |
| 960 (960×540) | 683.1 / 690.6 ms | 3177.98 ms | ≈ 1.4 s | 最快但 85.2% 合规 + 探针多失败，不建议仅因速度选 |

- 上表**未计入**截图/动作间等待、动画结束检测与执行耗时（无实测），实际需在阶段二测试；粗估只用于说明“两次推理预算”。
- 设计建议：由状态机在每次推理前读取截图内倒计时（人工标注字段 `countdown_s` 支持该真值）。若剩余秒数不足以安全完成两次推理 + 执行，应保守放弃本轮或走预先确认的保底策略；**具体阈值与保底策略需人工决定，不在本设计擅自定义**。
- 把“抽牌后弹窗”设为独立状态的价值：避免在倒计时紧张时一次输出错误动作（例如在弹窗上仍输出 `P x y` 误点手牌）；代价是增加一次推理，因此 1024 档（1.5s 量级）比 original 更有优势，但最终分辨率仍须等三档准确率评估后决定。

## 5. 兼容性与实现清单（待人工确认后按顺序执行）

确认前**不做**任何以下改动：

1. `PROJECT_SPEC.md` 升版（例如 v1.51）记录新增 UI 状态与动作语法；`phase1/protocol.py` 追加正则分支、扩展 `VALID_KINDS`/`parse_action` 与单元测试（旧 selftest 所有用例必须继续通过）。
2. `phase1/prompt.py`：仅更新下一版 `FORMAT`（列出 KEEP / PLAY_DRAWN*）、STATE_PROBE `scene` 枚举加入 `draw_result`；不覆盖已有实验的冻结 prompt 归档。
3. `phase1/annotations.py`：`ACTION_KINDS` 纳入新动作，`COORD_KINDS` 不含新动作（若确认无坐标），`required_fields` 对 `PLAY_DRAWN_C/UP_DRAWN_C` 要求 `gt_color`，对 `KEEP/PLAY_DRAWN/UP_DRAWN` 不要求 `clickable_boxes`；新增 schema 迁移说明。
4. 执行器（**仅阶段二/三立项后**）：固定弹窗按钮点击目标配置、「保留/打出」点击后校验界面变化、状态门控解析、审计日志记录 `state`+`draw_origin`+`raw`。
5. 重新采集 g10 同类场景截图（含不同抽牌结果/倒计时），用 `annotate set` 人工写入真值后重跑三档评估。

## 6. 需要人工确认的开放问题

1. 是否同意新增 `DRAW_RESULT` UI 状态（`scene=draw_result`）？是否同意不把它作为动作前缀？
2. 是否同意新增 `KEEP`、`PLAY_DRAWN`（以及可选复合 `PLAY_DRAWN_C R|B|G|Y`、`UP_DRAWN`、`UP_DRAWN_C R|B|G|Y`）？还是希望更小的语法集（例如先只加 `KEEP` 与 `PLAY_DRAWN`，选色/UNO 用后续一轮决策）？
3. `PLAY_DRAWN` 是否需要模型输出弹窗按钮坐标（如 `PLAY_DRAWN x y`）？还是固定按钮坐标由执行器配置负责？若需要坐标，`clickable_boxes` 需标注按钮区域并定义命中判定。
4. 真实游戏中，抽牌后「保留 / 打出」弹窗的触发条件是什么？（只在主动摸牌后出现，还是 +2 罚牌后也出现？+4 罚牌/质疑后是否出现？普通摸牌后是否每次都有？）
5. 在弹窗中点击「打出」时，若抽到的是万能/+4，选色是在同一弹窗内还是跳转独立选色框？若打出后只剩 1 张，是先按 UNO 吗？请用真实截图/录屏确认后我再实现。
6. 在 `penalty_draw` 来源的 `draw_result` 中允许哪些动作？是否保守只允许 `KEEP`？
7. 倒计时不足两次推理时的保底策略（例如继续等待本轮结束 / 输出 N / 固定操作）与阈值由您决定。
8. 在协议确认前，g10 的 `gt_action_kind` 暂时留空（记录 partial，笔记写明期望动作）；是否同意该处理方式？确认协议后再补填真值。

---

**再次声明**：本文档只提出设计，不修改冻结协议 v1.50，不写任何自动点击/自动出牌/阶段二/三代码。所有涉及 g10/g19 的画面描述均来自未核验的目视预读参考，最终以人工 `annotate set` 写入的真值为准。
