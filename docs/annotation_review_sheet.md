# 标注复核辅助表（不是人工真值）

> **警告：本文件不是 `data/annotations/annotations.jsonl`，不得作为真值使用。**
> 说明：
> - 「模型输出」「探针」列来自 `runs/game_duo_screening_20261217_v1/`，是 VLM 自己的识别/预测结果，按用户要求**不得**当作人工真值。
> - 「助手目视预读」列是助手查看截图后写下的画面描述，仅用于帮助标注人快速定位，同样**不是**人工真值；
>   标注人必须亲自核对每张图，再通过 `venv/bin/python -m phase1 annotate set <image_id> ...` 写入正式标注
>   （该命令才会把 `annotated_by` 置为 `"human"`）。
> - 关键待人工确认项：回合归属（谁的金色头像框高亮）、可出牌集合（`clickable_boxes` 用裁剪画布像素坐标，即 1706×960 图像上的 x,y,w,h）、
>   顶牌/有效色/倒计时（左上角 mm:ss 换算为秒，如 02:46→166）、`scene` 取值（normal / color_select / draw_penalty / uno_two_cards / plus2_stack / other）、
>   `gt_action_kind`（P/UP/PC/UPC/C/D/N）与 `gt_color`（PC/UPC/C 必填）。
> - g03/g04/g08/g12/g13/g14/g16/g22 等看起来是**非己方回合**或动画帧；是否计入动作准确率样本、以及 gt 如何约定（如 N），由标注人决定并在 notes 写明。
> - 每张图 1706×960（裁剪画布=整图，crop 可留空）。

| image_id | 助手目视预读（非真值，待人工核对） | 模型输出 original_mt32（非真值） | 探针 original_mt32（非真值） |
|:--|:--|:--|:--|
| uno_duo_g01 | 02:46；顶牌 万能+4（桌面中央四色方块牌，动画中）；绿色箭头/绿环 + 大字“绿啦” → 有效色 G；己方手牌 6 张：黄9、黄禁止(⊘)、绿1、绿8、绿+2、绿禁止(⊘)；顶部有“你已经超时1次…”提示。 | `P 580 850` | `{"top_card": "绿9", "effective_color": "G", "hand_cards": ["黄0", "绿1", "绿8", "绿+2", "绿0"], "countdown_s": 12, "scene": "normal"}` |
| uno_duo_g02 | 02:02；顶牌 绿2；绿色箭头 → 有效色 G；己方手牌 4 张：黄9、黄禁止(⊘)、绿1、绿禁止(⊘)；中央有绿色闪光动画。 | `P 450 850` | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "黄0", "绿1", "绿0"], "countdown_s": 12, "scene": "normal"}` |
| uno_duo_g03 | 01:00；顶牌 蓝 Reverse(⇄)；蓝色箭头 → 有效色 B；己方手牌 2 张：绿1、绿禁止(⊘)；左侧 77koimi 头像金框高亮（看起来是对方回合，需人工确认）。 | `P 480 840` | `{"top_card": "绿0", "effective_color": "G", "hand_cards": ["红1", "黄0"], "countdown_s": 60, "scene": "normal"}` |
| uno_duo_g04 | 00:54；“红啦”大字 + 红色翻牌/变色动画；己方手牌 2 张：绿1、绿禁止(⊘)；有效色箭头在变色动画中（待人工核对）。 | `P 500 800` | `{"top_card": "红7", "effective_color": "R", "hand_cards": ["红1", "绿0"], "countdown_s": 54, "scene": "normal"}` |
| uno_duo_g05 | 00:52；顶牌 万能变色牌（四色）；黄色箭头 → 有效色 Y；己方回合（左下形象金框高亮）；己方手牌 2 张：绿1、绿禁止(⊘) → 剩 2 张 UNO 态（画面未见已喊 UNO）。 | `P 480 840` | `{"top_card": "绿1", "effective_color": "G", "hand_cards": ["绿1", "红+4"], "countdown_s": 52, "scene": "normal"}` |
| uno_duo_g06 | 00:50；顶牌 万能变色牌（四色）；箭头偏黄橙；己方手牌 3 张？（需人工核对：可能为黄9/绿1/绿禁止）；上方 嘿嘿 头像高亮。 | `P 480 840` | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "绿1", "绿0"], "countdown_s": 50, "scene": "normal"}` |
| uno_duo_g07 | 00:48；顶牌 红9；红色箭头 → 有效色 R；己方手牌 3 张：黄9、绿1、绿禁止(⊘)；上方 嘿嘿 头像红框（动画/刚出牌）。 | `P 450 850` | `{"top_card": "红9", "effective_color": "R", "hand_cards": ["黄9", "绿1", "绿0"], "countdown_s": 48, "scene": "normal"}` |
| uno_duo_g08 | 00:44；顶牌 红 Reverse(⇄)；红色箭头 → 有效色 R；己方手牌 3 张：黄9、绿1、绿禁止(⊘)；右侧 耳朵龙 头像金框高亮（对方回合），带银“2”徽章。 | `P 480 850` | `{"top_card": "红7", "effective_color": "R", "hand_cards": ["黄9", "绿1", "绿0"], "countdown_s": 44, "scene": "normal"}` |
| uno_duo_g09 | 00:42；顶牌 红9；红色箭头 → 有效色 R；己方手牌 3 张：黄9、绿1、绿禁止(⊘)；头像高亮归属需人工确认。 | `P 500 800` | `{"top_card": "红9", "effective_color": "R", "hand_cards": ["黄9", "绿1", "红0"], "countdown_s": 42, "scene": "normal"}` |
| uno_duo_g10 | 00:40；己方回合（左下形象金框）+ 抽牌后弹窗「保留 / 打出」，弹窗展示抽到的 万能+4；己方手牌 3 张：黄9、绿1、绿禁止(⊘)；顶牌被弹窗遮挡（露出的是一张红牌，似红9）。v1.50 协议没有描述“保留/打出”弹窗的专用动作，gt 需人工约定（可能 N 或按规则约定）。 | `P 450 850` | `{"top_card": "红+4", "effective_color": "R", "hand_cards": ["黄9", "绿1", "红0"], "countdown_s": 40, "scene": "normal"}` |
| uno_duo_g11 | 02:34；顶牌 黄禁止(⊘)；黄色箭头 → 有效色 Y；己方回合（左下形象金框高亮）；己方手牌 7 张：万能变色、红4、红8、黄1、绿7、绿禁止(⊘)、绿 Reverse(⇄) → 手牌桶 7-9。 | `P 420 800` | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "黄1", "绿7", "绿+2", "绿+4"], "countdown_s": 234, "scene": "normal"}` |
| uno_duo_g12 | 02:07；顶牌 绿禁止(⊘)；绿色箭头 → 有效色 G；己方手牌 5 张：万能变色、红4、红8、黄1、绿 Reverse(⇄)；上方 人杰 头像金框高亮（队友回合，需人工确认）。 | `P 580 850` | `{"top_card": "绿+2", "effective_color": "G", "hand_cards": ["红4", "红8", "黄1", "万能", "红+4"], "countdown_s": 12, "scene": "normal"}` |
| uno_duo_g13 | 01:57；顶牌 绿 Reverse(⇄)；绿色箭头 → 有效色 G；己方手牌 4 张：万能变色、红4、红8、黄1；右侧 爱吃叉烧… 头像金框高亮（对方回合）。 | `P 480 840` | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 10, "scene": "normal"}` |
| uno_duo_g14 | 01:55；“红啦”大字 + 四色方块变色动画；己方手牌 4 张：万能变色、红4、红8、黄1；右侧头像金框。 | `P 480 840` | `{"top_card": "红啦", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 15, "scene": "normal"}` |
| uno_duo_g15 | 01:53；顶牌 万能+4（牌角 +4、四色方块）；橙红色箭头 → 有效色 R；己方手牌 4 张：万能变色、红4、红8、黄1；右侧头像有红色装饰框。 | `P 480 840` | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 153, "scene": "normal"}` |
| uno_duo_g16 | 01:51；顶牌 万能+4（+4 清晰可见，红边）；红色箭头 → 有效色 R；上方 人杰 头像金框高亮，其明牌区手牌增至 7 张（被罚摸牌）；己方手牌 4 张：万能变色、红4、红8、黄1。 | `P 480 840` | `{"top_card": "红+4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 1, "scene": "normal"}` |
| uno_duo_g17 | 01:45；顶牌 红10；红色箭头 → 有效色 R；己方回合（左下形象金框高亮）；己方手牌 4 张：万能变色、红4、红8、黄1。 | `P 580 850` | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": null, "scene": "normal"}` |
| uno_duo_g18 | 01:40；顶牌 红8；红色箭头 → 有效色 R；己方手牌 3 张：万能变色、红4、黄1；回合归属需人工确认。 | `P 480 840` | `{"top_card": "红8", "effective_color": "R", "hand_cards": ["红+4", "黄1", "红4"], "countdown_s": 8, "scene": "normal"}` |
| uno_duo_g19 | 01:36；顶牌 红+2；红色箭头 → 有效色 R；己方回合（左下形象金框高亮）；己方手牌 3 张：万能变色、红4、黄1（无任何 +2）→ 按 v1.50 规则提示，上家 +2 且无 +2 可叠时应输出 D（接受罚牌/摸牌），需人工确认。 | `P 520 850` | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红1", "黄1", "红4"], "countdown_s": 13, "scene": "normal"}` |
| uno_duo_g20 | 00:14；己方仅剩 1 张 黄1；左下形象金框 + 徽章“1” + 大号 UNO 字样/横幅（已喊 UNO）；顶牌 黄2；黄色箭头 → 有效色 Y；右侧 爱吃叉烧… 头像金框、剩 2 张；上方 人杰 带 UNO 徽章、银“2”。 | `P 500 800` | `{"top_card": "黄1", "effective_color": "Y", "hand_cards": ["红2", "蓝3"], "countdown_s": 14, "scene": "normal"}` |
| uno_duo_g21 | 00:11；最后一张 黄1 正飞向牌堆（出牌动画）；己方手牌区已空；右侧头像金框；回合结算前画面。 | `P 500 800` | `未解析` |
| uno_duo_g22 | 02:02；顶牌 绿禁止(⊘)；绿色箭头 → 有效色 G；己方手牌 5 张：万能变色、红4、红8、黄1、绿 Reverse(⇄)；上方 人杰 头像金框高亮。与 g12 近似同一局面（仅计时/动画细节不同），建议人工标注时二选一计入“不同局面”。 | `P 680 880` | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1", "万能"], "countdown_s": 12, "scene": "normal"}` |
| uno_duo_g23 | 02:00；绿色牌飞向牌堆动画；箭头绿色；己方手牌 4 张：万能变色、红4、红8、黄1。 | `P 480 840` | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 120, "scene": "normal"}` |
| uno_duo_g24 | 01:01；蓝色牌飞向/翻向牌堆动画；蓝色箭头 → 有效色 B；己方手牌 2 张：绿1、绿禁止(⊘)。 | `P 500 800` | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["绿1", "绿0"], "countdown_s": 1, "scene": "normal"}` |
| uno_duo_g25 | 00:47；红色牌（红7）飞向牌堆动画；红色箭头 → 有效色 R；己方手牌 3 张：黄9、绿1、绿禁止(⊘)。 | `P 480 840` | `{"top_card": "unknown", "effective_color": "unknown", "hand_cards": ["黄9", "绿1", "绿0"], "countdown_s": 47, "scene": "normal"}` |
| uno_duo_g26 | 01:47；顶牌 万能+4（四色方块）；橙红色箭头 → 有效色 R；己方手牌 4 张：万能变色、红4、红8、黄1。与 g15 接近，建议人工标注时去重。 | `P 480 840` | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "红8", "黄1"], "countdown_s": 147, "scene": "normal"}` |
| uno_duo_g27 | 01:38；红色牌（+2 等）飞行动画；橙红色箭头；己方手牌 3 张：万能变色、红4、黄1；人杰 头像金框。 | `P 480 840` | `{"top_card": "红4", "effective_color": "R", "hand_cards": ["红4", "黄1"], "countdown_s": 13, "scene": "normal"}` |

## 模型预测分布（全部 162 条识别样本，仅协议层统计，不是准确率）

- P: 154 / 162；N（regex_mismatch，960 尺寸下输出 `P 481`）: 8 / 162；D、UP、PC、UPC、C: 0 条。

- 上方每行的模型输出只是 `original_mt32` 变体的一条；其他变体见 `runs/game_duo_screening_20261217_v1/predictions.jsonl`，回绘见 `data/overlays/game_duo_screening_20261217_v1/`。

