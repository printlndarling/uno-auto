# 助手逐图目视标注草稿（复核记录／历史留档；已写入正式标注）

> 生成时间：2026-12-18T10:39:03+08:00  
> 草稿文件：`data/annotations/annotations_assistant_draft_pending_confirmation.jsonl`（27 条，`annotated_by="assistant_pending_confirmation"`）  
> **复核与落盘结果（2026-12-18）**：用户要求助手用视觉逐图复核草稿，若无问题即推进。复核发现 **g09 原草稿误标 P/黄9**（顶牌红9、有效色红，己方黄9/绿1/绿禁止均不满足同色/同数字/同类型，应主动揭牌 **D**，已删黄9框并改 notes）；其余 26 条复核通过。随后按用户授权，草稿已写入官方 `data/annotations/annotations.jsonl`（`annotated_by="human"`，26 complete / 1 partial g10（协议缺口），0 校验错误；写入前备份 `logs/annotations_backup_before_confirmation_20261218_113332.jsonl`）。正式准确率见 `reports/PHASE1_METRICS_SNAPSHOT_AFTER_ANNOTATION_20261218.md`。本文件保留为复核/确认记录。  
> 草稿已按 `phase1/annotations.py` 的字段/校验逻辑在内存中模拟 `annotated_by="human"` 校验：0 个校验错误；26 条 complete、1 条 partial（仅 `uno_duo_g10` 因冻结协议 v1.50 无“保留/打出”动作而按约定将 `gt_action_kind` 留空）。
> **2026-12-18 计时圈颜色补充更正（用户说明）**：头像外圈计时圈起始为金黄色条纹，随倒计时缩短变橙色、临近结束变鲜红色；颜色表示时间进度而非上家出牌颜色。以下历史记录中的回合判定仍只依据“是否存在计时圈及顺时针进度”。

> **回合判定口径（2026-12-18 按用户说明修订）**：轮到某位玩家出牌时，该玩家头像外圈会出现一圈彩色计时圈（颜色可为红/黄/绿等，随上家打出颜色变化），从12点位置开始顺时针走一圈表示该回合出牌倒计时；有计时圈的头像才是当前行动方。据此已确认/修正：g07 顶部嘿嘿红色计时圈约在表盘6点→**队友回合/N**（此前误标己方P）；g09 己方红色计时圈约在6点→**己方回合**；其后规则复核纠正为 **D**（此前草稿误标 P/黄9，见下）；g18 为“刚打完红色转向牌、下一人计时圈尚未出现”的过渡帧→**animation/N**；g22 己方计时圈从12点顺时针几乎绕完一圈（约到11点），顶牌绿0，绿Reverse/万能靠上泛金光可出→**己方回合/P**。

## 1. 草稿分布

| 维度 | 分布 |
|:--|:--|
| 模拟状态 | complete: 26、partial: 1 |
| gt_action_kind | N: 19、P: 4、D: 3、(blank:pending protocol): 1 |
| scene | animation: 13、normal: 10、uno_two_cards: 2、draw_result: 1、plus2_stack: 1 |
| turn_owner | self: 11、unknown: 7、opponent: 5、teammate: 4 |

## 2. 逐图草稿字段

| image_id | scene | turn_owner | countdown_s | top_card | eff_color | hand_count | hand_cards（complete） | gt_action_kind | gt_color | need_uno | clickable_boxes（1706×960 px） | notes（含不确定点/规则依据） |
|:--|:--|:--|--:|:--|:--|--:|:--|:--|:--|:--|:--|:--|
| uno_duo_g01 | animation | self | 166 | 万能+4 | G | 6 | `["黄9", "黄禁止", "绿1", "绿8", "绿+2", "绿禁止"]`（True） | N | null | False | — | 画面中央有“绿啦”大字与绿色箭头动画，顶牌万能+4、有效色绿；己方头像外圈计时圈高亮。动画帧无法确定可点击动作，按规则8记N（若为稳定己方回合，绿1/绿8/绿+2/绿禁止均可出）。 |
| uno_duo_g02 | animation | unknown | 122 | 绿2 | G | 4 | `["黄9", "黄禁止", "绿1", "绿禁止"]`（True） | N | null | False | — | 绿色3D箭头/闪光动画帧，四方头像均未见头像计时圈高亮；顶牌绿2、有效色绿。无法确认行动方，按规则8记N。 |
| uno_duo_g03 | uno_two_cards | opponent | 60 | 蓝Reverse | B | 2 | `["绿1", "绿禁止"]`（True） | N | null | False | — | 左侧77koimi头像外圈计时圈高亮=对方回合；顶牌蓝Reverse、有效色蓝；己方手牌2张但非己方行动，按规则1/8记N。 |
| uno_duo_g04 | animation | unknown | 54 | unknown | R | 2 | `["绿1", "绿禁止"]`（True） | N | null | False | — | “红啦”大字+四色块翻牌动画遮住顶牌，顶牌记unknown；有效色按红色动画记R。动画帧且行动方不明，记N。 |
| uno_duo_g05 | uno_two_cards | self | 52 | 万能 | R | 2 | `["绿1", "绿禁止"]`（True） | D | null | False | — | 己方头像外圈计时圈高亮=己方回合；顶牌万能（四色牌），中央箭头为橙红色→有效色R（不是黄）；手牌绿1/绿禁止均不匹配颜色或类型，无合法出牌，按规则4/8应主动揭牌D；本回合不是出牌，无需先喊UNO。 |
| uno_duo_g06 | normal | teammate | 50 | 万能 | R | 3 | `["黄9", "绿1", "绿禁止"]`（True） | N | null | False | — | 顶部嘿嘿头像外圈计时圈高亮=队友回合；顶牌万能、橙红色箭头→有效色R；己方手牌3张。非己方回合记N。 |
| uno_duo_g07 | normal | teammate | 48 | 红9 | R | 3 | `["黄9", "绿1", "绿禁止"]`（True） | N | null | False | — | 顶部嘿嘿头像外圈有红色计时圈（按12小时钟表顺时针推进，进度约在6点位置，边缘有星光）→当前是队友回合（用户确认）；己方头像无计时圈，之前误把己方角标/闪光当作回合高亮。顶牌红9、有效色红；非己方回合按规则1/8记N，不再标黄9可出。 |
| uno_duo_g08 | normal | opponent | 44 | 红Reverse | R | 3 | `["黄9", "绿1", "绿禁止"]`（True） | N | null | False | — | 右侧耳朵龙头像外圈计时圈高亮=对方回合；顶牌红Reverse、有效色红；己方3张手牌不出牌。记N。 |
| uno_duo_g09 | normal | self | 42 | 红9 | R | 3 | `["黄9", "绿1", "绿禁止"]`（True） | D | null | False | — | 己方头像外圈有红色计时圈（顺时针进度约在表盘6点位置，带星光）→当前轮到己方（用户确认）；顶牌红9、有效色红；己方手牌黄9/绿1/绿禁止均不满足同色、同数字或同类型（黄9颜色/数字均不匹配，绿1颜色/数字均不匹配，绿禁止为功能牌但顶牌是数字牌）。无合法出牌，按规则4/8应主动揭牌D；本回合不出牌，无需先喊UNO。 |
| uno_duo_g10 | draw_result | self | 40 | 红9 | R | 3 | `["黄9", "绿1", "绿禁止"]`（True） | **（空：partial 待协议）** | null | False | keep_button (653,589,178,68); play_drawn_button (882,589,178,68) | 己方抽牌后弹出「保留 / 打出」，展示抽到的 万能+4（尚未入手，手牌仍3张）；顶牌被弹窗/抽牌遮挡，仅左侧红牌角标可辨为红9；有效色R。v1.50无KEEP/PLAY_DRAWN*动作，按约定gt_action_kind暂留空（记录为partial），期望动作为保留或打出抽到的万能+4（后者需选色，待协议确认）；clickable_boxes标出两按钮像素框。 |
| uno_duo_g11 | normal | self | 154 | 黄禁止 | Y | 7 | `["万能", "红4", "红8", "黄1", "绿7", "绿禁止", "绿Reverse"]`（True） | P | null | False | 黄1 (818,602,84,354); 绿禁止 (990,606,84,350) | 己方头像外圈计时圈高亮=己方回合；顶牌黄禁止、有效色黄（黄色箭头环）。合法出牌：P 黄1（同色）、P 绿禁止（同类型可无视颜色）、PC 万能（需选色）。本记录以P为基准动作，clickable_boxes覆盖两张合法P目标；万能需PC不在P框内。右前绿Reverse虽被放大/发光，但顶牌为禁止、不同色，按规则不合法，未计入。 |
| uno_duo_g12 | normal | self | 127 | 绿0 | G | 5 | `["万能", "红4", "红8", "黄1", "绿Reverse"]`（True） | P | null | False | 绿Reverse (982,602,218,332) | 己方头像外圈计时圈高亮=己方回合；顶牌绿0（非禁止/非+2）、有效色绿。合法出牌：P 绿Reverse（同色；牌面被头像计时圈高亮放大）、PC 万能（需选色）。以P为基准，框标绿Reverse整张可点击区域；PC为备选合法动作。 |
| uno_duo_g13 | normal | opponent | 117 | 绿Reverse | G | 4 | `["万能", "红4", "红8", "黄1"]`（True） | N | null | False | — | 右侧爱吃叉烧头像外圈计时圈高亮=对方回合；顶牌绿Reverse、有效色绿；己方4张手牌。记N。 |
| uno_duo_g14 | animation | opponent | 115 | unknown | R | 4 | `["万能", "红4", "红8", "黄1"]`（True） | N | null | False | — | “红啦”大字+四色立方体翻牌动画遮住顶牌，顶牌记unknown；有效色按红色动画记R；右侧爱吃叉烧头像外圈计时圈高亮=对方回合，动画帧记N。 |
| uno_duo_g15 | animation | unknown | 113 | 万能+4 | R | 4 | `["万能", "红4", "红8", "黄1"]`（True） | N | null | False | — | 橙红色3D箭头环动画帧，四方均未见头像计时圈高亮；顶牌万能+4、有效色R；动画且行动方不明，记N。 |
| uno_duo_g16 | animation | teammate | 111 | 万能+4 | R | 4 | `["万能", "红4", "红8", "黄1"]`（True） | N | null | False | — | 顶牌万能+4（红色底、大号+4覆盖），红色箭头→有效色R；黄色牌从顶部队友方向飞向中央（飞牌动画），顶部人杰头像外圈计时圈高亮=队友回合；动画帧记N。 |
| uno_duo_g17 | normal | self | 105 | 红9 | R | 4 | `["万能", "红4", "红8", "黄1"]`（True） | P | null | False | 红4 (778,608,80,321); 红8 (859,605,84,324) | 己方头像外圈计时圈高亮=己方回合；顶牌红9（旋转后确认为带下划线的9）、有效色红。合法：P 红4、P 红8（同色）、PC 万能（需选色）。以P为基准，框标红4/红8各自露出区域；PC为备选。 |
| uno_duo_g18 | animation | unknown | 100 | 红8 | R | 3 | `["万能", "红4", "黄1"]`（True） | N | null | False | — | 用户确认：某人刚打完红色转向牌后的一瞬间截的图，下一位玩家头像的彩色计时圈尚未出现（过渡/动画帧）。顶牌红8、有效色红；无计时圈无法确认可行动方，按规则8记N。 |
| uno_duo_g19 | plus2_stack | self | 96 | 红+2 | R | 3 | `["万能", "红4", "黄1"]`（True） | D | null | False | — | 己方头像外圈计时圈高亮=己方回合；顶牌确认为 红+2，有效色红；手牌万能/红4/黄1，无任何+2。按规则3只能出+2叠加，无+2时输出D接受罚牌。红4/万能看起来同色合法但+2规则优先，记D。 |
| uno_duo_g20 | normal | opponent | 14 | 黄2 | Y | 1 | `["黄1"]`（True） | N | null | False | — | 右侧爱吃叉烧头像外圈计时圈高亮=对方回合，不是己方回合；顶牌黄2、有效色黄；己方仅剩黄1（已喊UNO）。因为非己方行动记N；若轮到己方，黄1同色可直接出完。 |
| uno_duo_g21 | animation | self | 11 | 黄1 | Y | 0 | `[]`（True） | N | null | False | — | 牌堆顶牌为黄1、有效色黄；己方手牌区为空（0张），有飞牌动画（疑似刚打出最后一张黄1），己方头像计时圈+徽章1+UNO。未出现结算界面，按动画帧记N；top_card按当前可见牌堆顶黄1记录。 |
| uno_duo_g22 | normal | self | 122 | 绿0 | G | 5 | `["万能", "红4", "红8", "黄1", "绿Reverse"]`（True） | P | null | False | 绿Reverse (982,602,218,332) | 用户确认：己方头像计时圈从12点开始顺时针已几乎绕完一整圈（走到约表盘11点位置，马上回到最顶端），当前是己方回合；顶牌为绿0（绿色0）。手牌中 绿Reverse（绿色转向牌）与 万能（变色道具牌）靠上并泛金光，提示两张都可出：P 绿Reverse（同色普通牌）、PC 万能（需选色）。本记录以P为基准，clickable_boxes 只标绿Reverse整张可点击区域；PC 万能作为备选合法动作。 |
| uno_duo_g23 | animation | self | 120 | unknown | G | 4 | `["万能", "红4", "红8", "黄1"]`（True） | N | null | False | — | 绿色3D飞牌/箭头动画遮挡牌堆，顶牌无法辨认记unknown；绿色箭头→有效色G；己方头像外圈计时圈高亮。动画帧记N。 |
| uno_duo_g24 | animation | unknown | 61 | unknown | B | 2 | `["绿1", "绿禁止"]`（True） | N | null | False | — | 蓝色3D箭头/飞牌动画遮挡牌堆，顶牌记unknown；蓝色箭头→有效色B；四方均未见头像计时圈高亮，行动方不明。动画帧记N；己方手牌2张。 |
| uno_duo_g25 | animation | unknown | 47 | unknown | R | 3 | `["黄9", "绿1", "绿禁止"]`（True） | N | null | False | — | 红色3D箭头/飞牌动画遮挡牌堆，顶牌记unknown；红色箭头→有效色R；未见整圈头像计时圈（己方仅有角标/徽章），行动方不明。动画帧记N。 |
| uno_duo_g26 | animation | unknown | 107 | 万能+4 | R | 4 | `["万能", "红4", "红8", "黄1"]`（True） | N | null | False | — | 与g15相近（计时107 vs 113）的橙红色3D箭头环动画帧；顶牌万能+4、有效色R；未见金色头像高亮，行动方不明。记N。 |
| uno_duo_g27 | animation | teammate | 98 | 红+2 | R | 3 | `["万能", "红4", "黄1"]`（True） | N | null | False | — | 红色3D飞牌动画部分遮挡牌堆，但可见顶牌为红+2；有效色R；顶部人杰头像外圈计时圈高亮=队友回合。动画帧记N。 |

## 3. 按用户说明已确认/修订与仍待确认的点

1. **已按用户说明修订的 3 张（g07/g09/g18）**：① g07：顶部嘿嘿头像外圈有红色计时圈（约走到表盘6点位置，带星光）→轮到队友，`turn_owner=teammate`、`gt_action_kind=N`，已删除原先误标的黄9可出框；② g09：己方头像外圈红色计时圈（约6点位置）→轮到己方，`turn_owner=self`；2026-12-18 复核纠正为 `gt_action_kind=D`（顶牌红9/有效色红；己方黄9、绿1、绿禁止均不合法；删除原黄9框）；③ g18：用户确认是某人刚打完红色转向牌后的一瞬间、下一人彩色计时圈尚未出现，改 `scene=animation`、`turn_owner=unknown`、`gt_action_kind=N`。
2. **回合判定准则更新**：不再只看“金色框”：任何颜色（红/黄/绿/蓝等）围绕头像、带星光/顺时针进度的彩色计时圈都表示当前行动方与回合倒计时；当前草稿已按“存在彩色计时圈的头像”复核 27 张图的 turn_owner。
3. **仍需您确认的轻微歧义（不影响已定 N 的动画帧）**：g04（“红啦”翻牌动画，左侧77koimi与己方均见红色角标）、g25（红色飞牌动画，己方见角标/徽章但无完整计时圈）暂记 `turn_owner=unknown`、`gt_action_kind=N`；g22 已由用户确认：己方头像计时圈从12点顺时针已几乎绕完一整圈（约到11点位置），顶牌为绿色0；绿Reverse（绿色转向牌）与万能（变色道具牌）靠上泛金光提示可出 → 己方回合、`gt_action_kind=P`；clickable_boxes 只标 P 目标绿Reverse，万能作为 PC 备选需另选色。
4. **动画帧统一记 N**：g01、g02、g04、g14、g15、g16、g18、g21、g23、g24、g25、g26、g27 按 `scene=animation`、`gt_action_kind=N`。完全被遮挡顶牌写 unknown（g04/g14/g23/g24/g25）；g27 红+2 部分遮挡但牌面可辨；g10 为弹窗不是动画。
5. **g10 抽牌后「保留 / 打出」弹窗**：`scene=draw_result`，`top_card=红9`（被弹窗与抽到的万能+4大部分遮挡，仅左角红9可辨），`effective_color=R`，己方手牌3张（抽到的万能+4尚未入手）；冻结 v1.50 无对应动词，`gt_action_kind` 留空→partial；`clickable_boxes` 已标 keep_button (653,589,178,68)、play_drawn_button (882,589,178,68)。
6. **多合法出牌的单标签口径（g11/g12/g17/g22）**：同时有普通牌 P 与万能 PC 合法动作。草稿统一取 `gt_action_kind=P`，clickable_boxes 只标合法普通牌 P 目标（不含万能），notes 列 PC 备选：g11 黄1(P)/绿禁止(P)/万能(PC)；g12、g22 绿Reverse(P)/万能(PC)；g17 红4(P)/红8(P)/万能(PC)。g11 前景绿Reverse虽被放大发光，但顶牌黄禁止、不同色，按规则不合法，未计入框（顶牌黄禁止、绿Reverse 为不同类别功能牌，不合法）。
7. **g19 +2 罚牌与 g05 无牌可出**：g19 顶牌确认红+2、己方无 +2 → 按规则3接受罚牌 `D`（scene=plus2_stack）；g05 顶牌万能、有效色R（按橙红箭头校正，不再是Y），手牌绿1/绿禁止无可匹配 → 主动揭牌 `D`（己方剩2张但不出牌，need_uno=false）。
8. **旧复核辅助表错误已校正**：g12/g22 顶牌绿0；g17 红9；g07/g09 红9；g13 绿Reverse；g19 红+2；g02 绿2；g05/g06 有效色R；g11 有效色Y。旧 docs/annotation_review_sheet.md 未改动。

## 4. 框坐标可视化校验

已把草稿 `clickable_boxes` 画回原图（只写副本，不改原图）：
- ~~uno_duo_g09 box overlay~~：历史草稿曾标黄9框；复核已删除该框（g09 改 D），旧 overlay 已不适用
- [uno_duo_g11 box overlay](../logs/visual_checks/draft_boxes/uno_duo_g11_boxes.png)
- [uno_duo_g12 box overlay](../logs/visual_checks/draft_boxes/uno_duo_g12_boxes.png)
- [uno_duo_g17 box overlay](../logs/visual_checks/draft_boxes/uno_duo_g17_boxes.png)
- [uno_duo_g22 box overlay](../logs/visual_checks/draft_boxes/uno_duo_g22_boxes.png)
- [uno_duo_g10 box overlay](../logs/visual_checks/draft_boxes/uno_duo_g10_boxes.png)

## 5. 确认后流程（2026-12-18 已执行）

1. 用户确认流程并要求助手逐图视觉复核；复核纠正 g09（P→D）后其余通过。
2. 已按用户授权写入官方 `data/annotations/annotations.jsonl`（`annotated_by="human"`、`annotated_at`、`human_touched`；g10 `gt_action_kind` 留空保持 partial）。
3. 已重算 `docs/annotation_progress.md`、`reports/PHASE1_METRICS_SNAPSHOT_AFTER_ANNOTATION_20261218.md`、`docs/MODEL_ERROR_ANALYSIS.md`、`runs/model_error_analysis_20261217/*`、`docs/RESOLUTION_PERFORMANCE_REVIEW_20261217.md`、README、EXPERIMENT_LOG；未改原 `runs/game_duo_screening_20261217_v1/`。
4. 未实现协议修改、未进入阶段二/三、未做任何自动操作。阶段一验收结果为 No-Go（各项准确率远低于 §7.4），按规范不进入阶段二。
