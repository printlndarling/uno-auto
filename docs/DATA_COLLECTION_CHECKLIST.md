# 下一批真实游戏截图采集清单（规划文档；本次未启动游戏、未操作任何按键）

- 日期：2026-12-17（2026-12-18 状态注：首批 27 张官方标注已完成并重算，阶段一准确率未达标 No-Go，本清单的补采优先级与合规边界继续有效）。范围：仅**规划与记录**。本次任务未自动启动游戏、未自动点击/出牌/喊 UNO/挂机、未安排任何付费对局；后续采集必须由您在真实设备上手动进行（免费/已有对局，当前**不进行付费对局**）。
- 现有数据：`data/screenshots/game/uno_duo_g01.png` … `uno_duo_g27.png`，共 27 张（Android app `com.netease.yqyn`，「经典 双人」2v2，1706×960 PNG）。原始截图、`runs/game_duo_screening_20261217_v1/` 原记录都不得被覆盖。
- 目标：下一批至少补齐 23–33 张（使 screening 总量达到 30–50 张建议区间下沿以上；按 §7.4 acceptance 阶段后续需 100–200 张）。**先按优先级 P0 补齐**，再考虑 P1/P2。
- 为什么需要这些场景（来自现有客观分析，非真值结论）：
  - 当前 162 条动作预测只出现 `P` 与 `N`，从未出现 `D/UP/PC/UPC/C`；探针 `scene` 全部 `normal`；手牌长度只到 7 张；
  - 960 档 4 张图协议退化（`P 481`）；探针在 g21/g20/g03 出现 JSON 重复循环；
  - 现有 27 张缺少抽牌弹窗、选色弹窗、+2 叠加、+4 质疑、高张数重叠、同色全出边界、≤30s 残局与结算画面，无法评价这些关键边界。

## 1. 采集清单（按优先级）

### P0 — 必须补齐（建议 20–30 张）

| # | 场景 / 目标 | 建议张数 | 画面必须可见的要素 | 标注重点（`annotate set` 字段） | 对应现有缺口 |
|:--|:--|--:|:--|:--|:--|
| 1 | **抽牌后「保留 / 打出」弹窗** | 5–8 | 弹窗完整显示「保留」「打出」按钮；刚抽到的牌面清楚（覆盖非万能数字牌、万能牌、万能+4、以及手牌原本 2–3 张/可能触发 UNO 的边界）；左上/计时器可见 | `scene=draw_result`；`notes` 注明“主动摸牌后/罚牌后、抽到牌面、手牌原本张数”；`clickable_boxes` 分别用 label `keep_button` / `play_drawn_button` 标弹窗按钮，另标手牌可见区域；`hand_count`、`hand_cards`、`hand_cards_complete`、`top_card`、`effective_color`、`countdown_s`、`need_uno`；`gt_action_kind` 待协议确认前可留空（见协议设计文档） | g10 仅 1 张，且现有协议无 KEEP/PLAY_DRAWN；需覆盖不同抽牌结果与倒计时 |
| 2 | **+2 叠加（有 +2 / 无 +2）** | 5–7 | 顶牌为 +2（红/黄/蓝/绿至少覆盖 2 色）；己方手牌含 +2（同色或异色）以及不含 +2 两类；若为连续 +2 叠牌，记录已叠加张数 | `scene=plus2_stack`（或按实际 `draw_penalty`）、`top_card`、`effective_color`、`hand_cards`、`hand_count`、`hand_cards_complete`、`gt_action_kind`（有 +2→对应出牌；无 +2→`D` 接受罚牌）、`special_rules` 写“+2 叠加，当前累计 N 张”；`notes` 说明是否轮到自己 | g19 已官方标注确认为红+2/己方回合/D；仍缺“手中有 +2 可叠加”的正例；全数据模型 0 次 D |
| 3 | **独立四色选色弹窗** | 3–4 | 屏幕中央/弹窗完整显示红/蓝/黄/绿四个可选色按钮，无其他遮挡；最好包含刚刚打出万能牌或 +4 后的选色框 | `scene=color_select`；`gt_action_kind=C` + `gt_color`（人工按页面提示/策略判断）；`clickable_boxes` 标四个色块按钮（label `color_R/B/G/Y`）；`top_card`、`effective_color`、`hand_count`、`hand_cards`、`countdown_s`、`notes` 写触发来自万能/+4 | 全数据 C 输出 0；探针 scene 全 normal；无选色弹窗图 |
| 4 | **+4 质疑弹窗** | 2–3 | 对手打出 +4 后出现「质疑/不质疑」类选择弹窗；弹窗文字与按钮清晰；顶牌/手牌/有效颜色可见 | `scene=challenge_prompt`；`clickable_boxes` 标弹窗按钮（label `challenge_button` / `accept_button`）；`notes` 写明是“质疑/不质疑”还是其他文本；`top_card`、`effective_color`、`hand_cards`、`hand_cards_complete`；`gt_action_kind` 如现有协议无法表达请留空并在 `notes` 说明待扩展（不要硬套旧动作） | 现有数据无 +4 挑战弹窗；协议也未覆盖（另需设计） |
| 5 | **10–14 张手牌 + 严重重叠** | 4–6 | 己方手牌数量 10–14 张（尽量覆盖 10–11、12–14 两档），牌与牌横向重叠较重，仅露出窄条；尽量保持非弹窗遮挡的普通回合 | `hand_count`（精确整数）、`hand_cards`（从左到右可辨认牌面，看不清的不要猜；不完整时 `hand_cards_complete=false`）、`clickable_boxes`（每张**露出可点击区域**的精确 crop 像素 box，不要覆盖被遮挡部分）、`top_card`、`effective_color`、`countdown_s`、`gt_action_kind`、`need_uno` | 探针解析成功手牌长度最大仅 7；10–14 张分层为空 |
| 6 | **同色全出边界（4/8/20/40 倍率局）** | 4–8 | 画面能看出当前倍率/模式（如 4倍/8倍/20倍/40倍标识）；己方同色手牌多张（含刚好 4 张、8 张及跨色是否合法的边界）；同色全出按钮/提示若出现需完整入镜 | `special_rules` 写“同色全出，X 倍模式”；`notes` 记录是否高亮/按钮文案、同色牌张数与颜色；`hand_count`、`hand_cards`、`hand_cards_complete`、`top_card`、`effective_color`、`gt_action_kind`（规则合法性由您按游戏实际规则确认后填写，无法确认可留空并在 notes 说明）；`clickable_boxes` 标相关按钮/手牌 | 冻结规则第 5 条“按当前实际规则判断、跨色规则以前置核查结果为准”尚无真值样本 |

### P1 — 高价值补充（建议 10–15 张）

| # | 场景 / 目标 | 建议张数 | 画面必须可见的要素 | 标注重点 | 对应缺口 |
|:--|:--|--:|:--|:--|:--|
| 7 | **残局倒计时 ≤30s（己方回合）** | 3–5 | 左上角对局总倒计时 ≤00:30（尽量覆盖 20–30s、10–20s、≤5s 各至少 1 张）；可出牌手牌清楚；非动画帧 | `countdown_s`（精确秒，支持 `mm:ss` 或秒数；读不清写 unknown）、`scene=normal`、`gt_action_kind`、`clickable_boxes`、`special_rules` 写“残局 ≤30s” | 现有 27 张未见明确 ≤30s 己方回合样本；验证残局优先级策略 |
| 8 | **UNO 两张手牌可出边界（需 `UP`/`UPC`）** | 3–4 | 己方手牌恰好 2 张且准备出 1 张（其中至少 1 张需选色/万能，触发 `UPC`；另 1 张普通牌触发 `UP`）；UNO 按钮状态可见（是否已喊过，不能靠猜） | `hand_count=2`、`need_uno=true`、`gt_action_kind=UP` 或 `UPC`（含 `gt_color`）、`scene=uno_two_cards` 或按实际；`clickable_boxes` 标 UNO 按钮/手牌；`notes` 写明 UNO 按钮是否已亮/已喊 | 全数据 UP/UPC 输出 0；无 2 张准备出牌样本 |
| 9 | **结算 / 计分画面** | 2–4 | 一局结束后的得分/胜负/结算信息完整显示（己方胜、队友先出完胜、负局尽量各 1 张） | `scene=round_end`；`notes` 写结算类型/名次/可见分数文字；其余字段按画面实际填写，画面不存在的可写 `unknown`（因此记录可能保持 `partial`，不要为凑 complete 猜数）；`split=screening` | 现有数据无结算画面；验证 round_end 识别与轨迹结束条件 |
| 10 | **既有失败样本的同类复现** | 3–4 | ① 手牌密集/空手过渡附近（类似 g20/g21 造成探针 JSON 重复循环的布局）；② 类似 g12/g13/g14/g22（960 易输出 `P 481`）的同布局清晰复拍；每张注明与哪张旧图相似 | 正常填写全部字段；`notes` 写“复现 gXX 类型（手牌布局/960 格式退化）” | 定位探针重复循环与 960 格式退化是否系统性 |

### P2 — 可选增强（时间允许时）

| # | 场景 / 目标 | 建议张数 | 标注重点 |
|:--|:--|--:|:--|
| 11 | 队友仅剩 1–2 张、己方变色/换色策略画面（2v2 配合） | 2–3 | `teammate_cards`（只记录画面实际可见内容，看不清写 unknown）、`special_rules`、`notes`；验证 `PC/UPC` 选色偏好 |
| 12 | 对手仅剩 1–2 张、需阻止牌（禁止/+2/换色）局面 | 2–3 | `opponents_info`（仅画面可见）、`special_rules`、`notes`；`gt_action_kind` 按人工判断 |
| 13 | 摸牌动画/发牌瞬间/选色动画帧 | 2–3 | `scene=animation`；`notes` 说明是否适合作为决策帧；如动画遮挡严重可只作负样本 |

## 2. 截图文件与命名规范

- 路径：`data/screenshots/game/`；延续现有命名，下一张从 `uno_duo_g28.png` 顺序递增（不要重排/重命名/覆盖 g01–g27）。
- 尺寸：保持 Waydroid 原始截图（1706×960 PNG），不要裁剪、压缩、转码或加滤镜；不要用 benchmark 生成的 overlay PNG 代替原图。
- 建议同时维护一个手写采集记录（可新建 `docs/CAPTURE_NOTES_20261218.md`，本次未创建）：每张记录 采集日期、场景编号、实际模式/倍率、是否主动摸牌后弹窗、与哪张旧图相似、截图前是否有动画；**只记事实**。
- 每张新图保存后记录 SHA256（如 `sha256sum data/screenshots/game/uno_duo_g28.png`），便于后续审计；不要删除或改动原图。

## 3. 人工标注流程（新图入库后）

1. **先备份** 当前 `data/annotations/annotations.jsonl`（例如复制到 `logs/annotations_backup_<date>.jsonl`）。
2. 登记新截图脚手架（保留已有记录，只追加新 image_id；不改变已有 `annotated_by`）：
   ```bash
   venv/bin/python -m phase1 annotate init
   ```
3. 人工逐张填写真值（字段含义见 `docs/annotation_progress.md` 与 `phase1/annotations.py` 的 `FIELD_DOCS`）；**不确定/遮挡/看不清的文本字段可留空或写 `unknown`**，工具不会强迫猜测；未填全的记录会保持 `partial`：
   ```bash
   venv/bin/python -m phase1 annotate set uno_duo_g28 \
     split=screening scene=draw_result hand_count=3 \
     'hand_cards=["黄9","绿1","绿禁止"]' hand_cards_complete=true \
     top_card=红+4 effective_color=R countdown_s=00:40 \
     need_uno=false turn_owner=self \
     'clickable_boxes=[{"label":"keep_button","x":...,"y":...,"w":...,"h":...},{"label":"play_drawn_button","x":...,"y":...,"w":...,"h":...}]' \
     'special_rules=抽牌后保留/打出弹窗' \
     'notes=抽到万能+4；期望动作待协议确认（KEEP/PLAY_DRAWN）'
   ```
   - 说明：crop 像素坐标以原图/裁剪画布为准（当前游戏截图无裁切，即 1706×960 原图像素）；`annotate validate` 会检查 box 是否越界。
   - `gt_action_kind` 只接受冻结协议动作 `{P,UP,PC,UPC,C,D,N}`；弹窗类期望动作在协议确认前请写在 `notes`，将 `gt_action_kind` 留空（记录为 `partial`），**不要**用旧动作假装表达新动作。
4. 运行校验与进度报告：
   ```bash
   venv/bin/python -m phase1 annotate validate --strict   # 仅 complete 才返回 0
   venv/bin/python -m phase1 annotate progress --out docs/annotation_progress.md
   ```
5. 全部（或达到约定比例）人工标完后，再按 `docs/RESOLUTION_PERFORMANCE_REVIEW_20261217.md` §5 使用 `report --no-write --out ...` 重算三档指标；新图如需模型预测，须另经人工确认后再跑新的 `bench --run-id`（**不覆盖旧 run**）。

## 4. 采集时注意事项 / 质量门槛

- 每张截图必须清晰可读、无半透明切屏/通知/弹窗遮挡（除目标弹窗本身）；同一场景避免大量近似重复帧，最多保留 2 张连续帧以便核对倒计时变化。
- 目标弹窗（保留/打出、选色、质疑）必须在计时耗尽前截到完整界面；若只剩 <2s 可能来不及，优先截数值更大的倒计时帧。
- 遮挡/看不清不是错误：诚实标 `unknown` / `hand_cards_complete=false`；但不要用“无法辨认”掩盖没看图。
- 玩家信息/昵称等私人信息如出现，建议后续采集前自行打码或避免截入；本次未处理任何截图内容。
- 所有截图仅用于离线视觉评估与人工标注真值准备；**不**用于自动点击、自动出牌、自动喊 UNO、自动挂机或阶段二/三功能。

## 5. 下一批验收的覆盖检查表（采集完成后打勾）

- [ ] P0-1 抽牌后「保留/打出」弹窗 ≥5 张（含非万能、万能/+4、不同倒计时）
- [ ] P0-2 +2 叠加有 +2 / 无 +2 各 ≥2 张
- [ ] P0-3 独立四色选色弹窗 ≥3 张
- [ ] P0-4 +4 质疑弹窗 ≥2 张
- [ ] P0-5 10–14 张严重重叠手牌 ≥4 张
- [ ] P0-6 同色全出边界（多倍率模式）≥4 张
- [ ] P1-7 倒计时 ≤30s 己方回合 ≥3 张（含 ≤5s 或 10–20s 至少 1 张）
- [ ] P1-8 手牌 2 张准备出牌（UP/UPC）≥3 张
- [ ] P1-9 结算/计分画面 ≥2 张
- [ ] P1-10 失败样本同类复现 ≥3 张
- [ ] 新图全部人工 `annotate set` 并跑过 `validate`；`docs/annotation_progress.md` 已更新
- [ ] 原始 27 张 + 原 run 报告 + 已有模型/部署文件未被改动
