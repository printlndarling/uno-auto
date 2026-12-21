# 人工标注进度报告

- 标注文件：`data/annotations/annotations.jsonl`（生成时间 2026-12-18T15:40:17+08:00）
- 真值规则：只有 `annotated_by == "human"` 且经人工确认写入的字段才是真值（常规途径 `annotate set`，或经用户明确授权后按同一 schema 批量落盘的记录）；本报告只统计该文件的字段状态，不读取模型输出、探针或 `docs/annotation_review_sheet.md`。
- 状态定义：**未标注** `annotated_by=null`；**部分标注** 已有人工写入但仍有核心字段未填或校验有误；**完整标注** 所有核心字段已由人工明确填写（确实无法辨认的文本字段可显式写 `unknown`）且无校验错误。

## 1. 总体进度

| 状态 | 数量 | 占比 |
|:--|--:|--:|
| 未标注 (unannotated) | 0 | 0.0% |
| 部分标注 (partial) | 7 | 16.3% |
| 完整标注 (complete) | 36 | 83.7% |
| 合计 | 43 | 100.0% |

- 有人工字段触碰的记录（`annotated_by=human`）：43 / 43

## 2. 字段覆盖（仅统计人工显式写入；`human_touched`）

| 字段 | 含义 | 取值 | 完整标注要求 | 已填/触达 |
|:--|:--|:--|:--|--:|
| `split` | 数据集划分 | screening \| acceptance | 是 | 43/43 |
| `scene` | 当前 UI 状态（画面实际状态，不猜未出现的弹窗） | animation \| challenge_prompt \| color_select \| draw_penalty \| draw_result \| normal \| other \| plus2_stack \| round_end \| uno_two_cards | 是 | 43/43 |
| `hand_count` | 己方手牌数量（整数；不确定时先留空） | int >= 0 | 是 | 41/43 |
| `hand_cards` | 己方手牌中可辨认的牌面列表（从左到右，如 ["黄9","绿1"]）；若已手填但不确定是否完整须配 hand_cards_complete=false；完全无法辨认可写 unknown | JSON 列表 / @文件 / 逗号分隔 / unknown | 是 | 43/43 |
| `hand_cards_complete` | hand_cards 是否列出了全部手牌（true/false；无法判断写 unknown） | true \| false \| unknown | 是 | 43/43 |
| `top_card` | 桌面顶牌（颜色+牌面，如 红9 / 绿Reverse / 万能 / 万能+4）；被遮挡写 unknown | 任意文本 / unknown | 是 | 43/43 |
| `effective_color` | 当前有效颜色（中央箭头/环颜色） | R \| B \| G \| Y \| unknown | 是 | 43/43 |
| `countdown_s` | 左上角对局总倒计时换算为秒（mm:ss → 秒，如 02:46 → 166）；无/不可见写 unknown | 数字 / unknown | 是 | 43/43 |
| `gt_action_kind` | 按 v1.50 规则应输出的正确动作类型 | P \| UP \| PC \| UPC \| C \| D \| N | 是 | 43/43 |
| `gt_color` | 正确选色（仅 PC/UPC/C 必填；其他可写 null） | R \| B \| G \| Y \| null | 条件必填 | 43/43 |
| `need_uno` | 本回合出牌前是否需要先喊 UNO | true \| false \| unknown | 是 | 43/43 |
| `clickable_boxes` | 可点击手牌/目标区域（裁剪画布像素坐标，1706×960 整图坐标）；P/UP/PC/UPC 必填至少一个 | JSON: [{"label":"绿1","x":..,"y":..,"w":..,"h":..}] | 坐标类动作必填 | 43/43 |
| `turn_owner` | 当前回合归属（仅按画面实际高亮记录） | self \| teammate \| opponent \| unknown | 否（建议） | 43/43 |
| `teammate_cards` | 队友明牌区可见内容（仅记录画面实际可见；无则留空） | 任意文本 | 否（建议） | 16/43 |
| `opponents_info` | 对手可见信息（手牌张数/徽章/高亮等画面实际可见内容；无则留空） | 任意文本 | 否（建议） | 26/43 |
| `special_rules` | 特殊规则场景标签/说明（+2叠加、+4质疑、同色全出、高倍率、残局≤30s 等） | JSON 列表 / 逗号分隔 / 留空 | 否（建议） | 43/43 |
| `notes` | 备注（不确定点、遮挡说明、多个可行动作、协议外弹窗等） | 任意文本 | 否（建议） | 43/43 |

核心字段（完整标注必须人工明确处理）：`split`、`scene`、`hand_count`、`hand_cards_complete`、`hand_cards`、`top_card`、`effective_color`、`countdown_s`、`gt_action_kind`、`need_uno`，以及 `gt_action_kind` 为 PC/UPC/C 时的 `gt_color`、为 P/UP/PC/UPC 时的 `clickable_boxes`。其余字段（`turn_owner`、`teammate_cards`、`opponents_info`、`special_rules`、`notes`）为建议填写；不确定/被遮挡的字段可以留空，或将文本字段写为 `unknown`。

## 3. 手牌数量分层覆盖（仅已填 `hand_count` 的人工记录）

| 手牌桶 | 已填数量 | 其中完整标注 |
|:--|--:|--:|
| ≤6 | 37 | 33 |
| 7-9 | 2 | 1 |
| 10-14 | 1 | 1 |
| >14 | 1 | 1 |

## 4. 逐图状态

| image_id | 状态 | split | scene | hand_count | bucket | 核心已填 | 错误 | 缺失 |
|:--|:--|:--|:--|:--|:--|--:|--:|:--|
| uno_duo_g01 | complete | screening | animation | 6 | ≤6 | 10/10 | 0 | - |
| uno_duo_g02 | complete | screening | animation | 4 | ≤6 | 10/10 | 0 | - |
| uno_duo_g03 | complete | screening | uno_two_cards | 2 | ≤6 | 10/10 | 0 | - |
| uno_duo_g04 | complete | screening | animation | 2 | ≤6 | 10/10 | 0 | - |
| uno_duo_g05 | complete | screening | uno_two_cards | 2 | ≤6 | 10/10 | 0 | - |
| uno_duo_g06 | complete | screening | normal | 3 | ≤6 | 10/10 | 0 | - |
| uno_duo_g07 | complete | screening | normal | 3 | ≤6 | 10/10 | 0 | - |
| uno_duo_g08 | complete | screening | normal | 3 | ≤6 | 10/10 | 0 | - |
| uno_duo_g09 | complete | screening | normal | 3 | ≤6 | 10/10 | 0 | - |
| uno_duo_g10 | partial | screening | draw_result | 3 | ≤6 | 9/10 | 0 | gt_action_kind |
| uno_duo_g11 | complete | screening | normal | 7 | 7-9 | 11/11 | 0 | - |
| uno_duo_g12 | complete | screening | normal | 5 | ≤6 | 11/11 | 0 | - |
| uno_duo_g13 | complete | screening | normal | 4 | ≤6 | 10/10 | 0 | - |
| uno_duo_g14 | complete | screening | animation | 4 | ≤6 | 10/10 | 0 | - |
| uno_duo_g15 | complete | screening | animation | 4 | ≤6 | 10/10 | 0 | - |
| uno_duo_g16 | complete | screening | animation | 4 | ≤6 | 10/10 | 0 | - |
| uno_duo_g17 | complete | screening | normal | 4 | ≤6 | 11/11 | 0 | - |
| uno_duo_g18 | complete | screening | animation | 3 | ≤6 | 10/10 | 0 | - |
| uno_duo_g19 | complete | screening | plus2_stack | 3 | ≤6 | 10/10 | 0 | - |
| uno_duo_g20 | complete | screening | normal | 1 | ≤6 | 10/10 | 0 | - |
| uno_duo_g21 | complete | screening | animation | 0 | ≤6 | 10/10 | 0 | - |
| uno_duo_g22 | complete | screening | normal | 5 | ≤6 | 11/11 | 0 | - |
| uno_duo_g23 | complete | screening | animation | 4 | ≤6 | 10/10 | 0 | - |
| uno_duo_g24 | complete | screening | animation | 2 | ≤6 | 10/10 | 0 | - |
| uno_duo_g25 | complete | screening | animation | 3 | ≤6 | 10/10 | 0 | - |
| uno_duo_g26 | complete | screening | animation | 4 | ≤6 | 10/10 | 0 | - |
| uno_duo_g27 | complete | screening | animation | 3 | ≤6 | 10/10 | 0 | - |
| uno_duo_g28 | complete | screening | normal | 6 | ≤6 | 11/11 | 0 | - |
| uno_duo_g29 | partial | screening | draw_result | 6 | ≤6 | 9/10 | 0 | gt_action_kind |
| uno_duo_g30 | partial | screening | challenge_prompt | 9 | 7-9 | 9/10 | 0 | gt_action_kind |
| uno_duo_g31 | complete | screening | normal | 15 | >14 | 10/10 | 0 | - |
| uno_duo_g32 | complete | screening | animation | 13 | 10-14 | 10/10 | 0 | - |
| uno_duo_g33 | partial | screening | round_end | - | - | 8/10 | 0 | hand_count, gt_action_kind |
| uno_duo_g34 | partial | screening | round_end | - | - | 8/10 | 0 | hand_count, gt_action_kind |
| uno_duo_g35 | partial | screening | draw_result | 1 | ≤6 | 9/10 | 0 | gt_action_kind |
| uno_duo_g36 | complete | screening | other | 4 | ≤6 | 10/10 | 0 | - |
| uno_duo_g37 | complete | screening | animation | 4 | ≤6 | 10/10 | 0 | - |
| uno_duo_g38 | complete | screening | normal | 6 | ≤6 | 11/11 | 0 | - |
| uno_duo_g39 | complete | screening | animation | 5 | ≤6 | 10/10 | 0 | - |
| uno_duo_g40 | complete | screening | other | 5 | ≤6 | 10/10 | 0 | - |
| uno_duo_g41 | complete | screening | normal | 5 | ≤6 | 10/10 | 0 | - |
| uno_duo_g42 | partial | screening | challenge_prompt | 2 | ≤6 | 9/10 | 0 | gt_action_kind |
| uno_duo_g43 | complete | screening | normal | 1 | ≤6 | 10/10 | 0 | - |

## 5. 可点击手牌区域及归一化坐标（人工像素框 → 0..1000 归一化，逆 §5.3 换算，仅供参考）

| image_id | label | 像素框 x,y,w,h（裁剪画布） | 框角归一化 (x,y)-(x2,y2) | 中心归一化 (x,y) |
|:--|:--|:--|:--|:--|
| uno_duo_g10 | keep_button | 653,589,178,68 | (383,614)-(487,684) | (435,650) |
| uno_duo_g10 | play_drawn_button | 882,589,178,68 | (517,614)-(621,684) | (570,650) |
| uno_duo_g11 | 黄1 | 818,602,84,354 | (480,628)-(528,996) | (504,812) |
| uno_duo_g11 | 绿禁止 | 990,606,84,350 | (581,632)-(629,996) | (605,814) |
| uno_duo_g12 | 绿Reverse | 982,602,218,332 | (576,628)-(703,973) | (640,801) |
| uno_duo_g17 | 红4 | 778,608,80,321 | (456,634)-(503,968) | (480,801) |
| uno_duo_g17 | 红8 | 859,605,84,324 | (504,631)-(552,968) | (528,800) |
| uno_duo_g22 | 绿Reverse | 982,602,218,332 | (576,628)-(703,973) | (640,801) |
| uno_duo_g28 | 黄+2 | 692,602,84,350 | (406,628)-(455,992) | (430,810) |
| uno_duo_g28 | 黄禁止 | 776,602,216,352 | (455,628)-(581,994) | (518,811) |
| uno_duo_g29 | keep_button | 653,590,178,70 | (383,615)-(487,687) | (435,652) |
| uno_duo_g29 | play_drawn_button | 882,590,178,70 | (517,615)-(621,687) | (570,652) |
| uno_duo_g30 | accept_draw_button | 508,650,264,70 | (298,678)-(452,750) | (375,714) |
| uno_duo_g30 | challenge_button | 938,650,264,70 | (550,678)-(704,750) | (628,714) |
| uno_duo_g35 | keep_button | 654,587,178,76 | (384,612)-(487,690) | (436,652) |
| uno_duo_g35 | play_drawn_button | 882,587,175,76 | (517,612)-(619,690) | (569,652) |
| uno_duo_g38 | 黄3 | 695,633,87,320 | (408,660)-(458,993) | (433,827) |
| uno_duo_g38 | 黄4 | 781,583,204,370 | (458,608)-(577,993) | (518,801) |
| uno_duo_g42 | accept_draw_button | 508,650,264,70 | (298,678)-(452,750) | (375,714) |
| uno_duo_g42 | challenge_button | 938,650,264,70 | (550,678)-(704,750) | (628,714) |

## 6. 逐张标注方法

```bash
# 查看某张图当前记录与状态
venv/bin/python -m phase1 annotate set uno_duo_g01
# 可分批写入（先写部分字段即为 partial，之后再补全）：示例
venv/bin/python -m phase1 annotate set uno_duo_g01 \
  split=screening scene=normal hand_count=6 \
  hand_cards='["黄9","黄禁止","绿1","绿8","绿+2","绿禁止"]' hand_cards_complete=true \
  top_card='万能+4' effective_color=G countdown_s=166 \
  gt_action_kind=P gt_color=null need_uno=false \
  clickable_boxes='[{"label":"绿1","x":800,"y":750,"w":110,"h":210}]' \
  turn_owner=self teammate_cards='红5、绿Reverse' opponents_info='左侧 2 张' \
  special_rules='' notes='框内为露出的可点击条'
venv/bin/python -m phase1 annotate validate          # 汇总 未标注/部分/完整
venv/bin/python -m phase1 annotate progress --out docs/annotation_progress.md
```
- 坐标：`clickable_boxes` 使用 1706×960 裁剪画布像素（x,y,w,h）；`P/UP/PC/UPC` 至少 1 个框；`PC/UPC/C` 必须给 `gt_color`（R/B/G/Y）。
- 不确定：不要猜。留空 = 尚未处理（partial）；文本字段写 `unknown` = 已确认不可辨认（仍可 complete，但该字段不参与相应指标分母）；`countdown_s` 支持直接写 `mm:ss`（会存为秒）或 `unknown`。
- 可写字段：`hand_count`、`scene`、`split`、`gt_action_kind`、`gt_color`、`top_card`、`effective_color`、`countdown_s`、`clickable_boxes`、`notes`、`hand_cards`、`hand_cards_complete`、`need_uno`、`turn_owner`、`teammate_cards`、`opponents_info`、`special_rules`（`annotated_by`/`annotated_at`/`hand_count_bucket`/`human_touched` 由工具维护，不可手写）。
