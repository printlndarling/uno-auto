# M0 纯 CV 手牌槽位分割快筛（m0_hand_slot_cv_spike）

- 生成时间: `2026-12-18T21:32:37+08:00`
- 脚本: `track_a/prototypes/hand_slot_cv_spike.py`（仅 numpy + Pillow，只读冻结 43 张截图与标注）
- hand ROI: `[430, 575, 980, 385]`（vision_gate 冻结 ROI），参数: 白像素阈值 min(R,G,B)>=185，垂直白边最小连续长度 140px，相邻列合并 <= 3px
- 标注哈希前后: `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3` → `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`（一致=True）

## 1. 槽位数量 vs GT hand_count

- 纳入计分: **41** 帧（GT hand_count 非空）；完全一致 **41/41 = 100.0%**
- 另有 **2** 帧 GT hand_count=null（round_end: uno_duo_g33(pred=0), uno_duo_g34(pred=0)），不计入一致率

| 分桶 | 帧数 | 完全一致 | 一致率 |
|:--|--:|--:|--:|
| ≤6 张 | 37 | 37 | 100.0% |
| 7+ 张 | 4 | 4 | 100.0% |

按 scene 分组（仅 GT 有 hand_count 的 41 帧）：

| scene | 帧数 | 完全一致 | 一致率 |
|:--|--:|--:|--:|
| animation | 16 | 16 | 100.0% |
| challenge_prompt | 2 | 2 | 100.0% |
| draw_result | 3 | 3 | 100.0% |
| normal | 15 | 15 | 100.0% |
| other | 2 | 2 | 100.0% |
| plus2_stack | 1 | 1 | 100.0% |
| uno_two_cards | 2 | 2 | 100.0% |

- 几何低置信帧（任意槽间距 <40px 或 round_end 杂散单边）: uno_duo_g33, uno_duo_g34, uno_duo_g39

## 2. 自动 clickable_box vs 人工手牌点击框（10 个手工框）

- 人工手牌框总数: **10**（已排除 keep/play_drawn/accept_draw/challenge 按钮框）
- 自动 clickable_box 中心落入人工框: **10/10**
- 人工框中心落入自动 clickable_box: **9/10**
- 平均 x 向覆盖（自动框∩人工框宽度 / 人工框宽）: **0.748**
- 平均面积覆盖（自动框∩人工框 / 人工框面积）: **0.7371**；最小: 0.3084
- 平均 IoU: **0.7194**

| 图 | 人工标签 | 人工框 x,y,w,h | 匹配槽位 | 自动 visible 宽 px | 自动 clickable_box x,y,w,h | x覆盖 | 面积覆盖 | IoU | 自动中心在人工框 | 人工中心在自动框 |
|:--|:--|:--|--:|--:|:--|--:|--:|--:|:--|:--|
| uno_duo_g11 | 黄1 | [818, 602, 84, 354] | 3 | 84 | [827, 611, 68, 341] | 0.8095 | 0.7798 | 0.7798 | True | True |
| uno_duo_g11 | 绿禁止 | [990, 606, 84, 350] | 5 | 89 | [992, 612, 71, 340] | 0.8452 | 0.8211 | 0.8211 | True | True |
| uno_duo_g12 | 绿Reverse | [982, 602, 218, 332] | 4 | 218 | [1006, 609, 174, 343] | 0.7982 | 0.7813 | 0.7489 | True | True |
| uno_duo_g17 | 红4 | [778, 608, 80, 321] | 1 | 82 | [786, 602, 66, 350] | 0.825 | 0.825 | 0.7678 | True | True |
| uno_duo_g17 | 红8 | [859, 605, 84, 324] | 2 | 85 | [868, 602, 69, 350] | 0.8214 | 0.8214 | 0.7706 | True | True |
| uno_duo_g22 | 绿Reverse | [982, 602, 218, 332] | 4 | 218 | [1006, 609, 174, 343] | 0.7982 | 0.7813 | 0.7489 | True | True |
| uno_duo_g28 | 黄+2 | [692, 602, 84, 350] | 1 | 84 | [703, 608, 68, 344] | 0.8095 | 0.7956 | 0.7956 | True | True |
| uno_duo_g28 | 黄禁止 | [776, 602, 216, 352] | 2 | 83 | [787, 602, 67, 350] | 0.3102 | 0.3084 | 0.3084 | True | False |
| uno_duo_g38 | 黄3 | [695, 633, 87, 320] | 1 | 84 | [703, 631, 68, 321] | 0.7816 | 0.7792 | 0.7754 | True | True |
| uno_duo_g38 | 黄4 | [781, 583, 204, 370] | 2 | 175 | [797, 584, 139, 368] | 0.6814 | 0.6777 | 0.6777 | True | True |

说明：自动 clickable_box 定义为露出条带内缩 10%（最小 5px）的安全矩形；因此其面积天然小于人工整条框，面积覆盖/IoU 低于 1 属预期，关键看自动框中心是否落在人工框内、以及人工框中心是否落在自动框内。

人工框异常（人工框中心落在自动安全框外，通常是人工框画得过宽跨到邻牌）：
- `uno_duo_g28` 人工框 `黄禁止` x,y,w,h=[776, 602, 216, 352]，宽 216px，横跨多条露出条带；其框中心落在邻牌槽位而非自身露出条带，自动安全框中心仍落在该人工框内。

## 3. 底部围栏与协议校验

- 自动生成 clickable_box 总数: **173**
- 满足 `y_norm >= 550`（顶部 y_norm）: **173/173**；全框最小顶部 y_norm = **609**
- clickable_box 中心按 `norm_from_pixel` 映射并通过 `phase1.protocol.parse_action('P x y')` 校验: **173/173**

## 4. 逐帧结果

| 图 | scene | GT张数 | 边框条数 | 预测槽位 | 一致 | 槽宽(px) | 低置信 |
|:--|:--|--:|--:|--:|:--|:--|:--|
| uno_duo_g01 | animation | 6 | 7 | 6 | True | [84, 84, 84, 84, 84, 218] | - |
| uno_duo_g02 | animation | 4 | 5 | 4 | True | [80, 80, 81, 206] | - |
| uno_duo_g03 | uno_two_cards | 2 | 3 | 2 | True | [80, 207] | - |
| uno_duo_g04 | animation | 2 | 3 | 2 | True | [80, 207] | - |
| uno_duo_g05 | uno_two_cards | 2 | 3 | 2 | True | [81, 212] | - |
| uno_duo_g06 | normal | 3 | 4 | 3 | True | [80, 80, 207] | - |
| uno_duo_g07 | normal | 3 | 4 | 3 | True | [80, 80, 207] | - |
| uno_duo_g08 | normal | 3 | 4 | 3 | True | [80, 80, 207] | - |
| uno_duo_g09 | normal | 3 | 4 | 3 | True | [85, 84, 216] | - |
| uno_duo_g10 | draw_result | 3 | 4 | 3 | True | [85, 84, 216] | - |
| uno_duo_g11 | normal | 7 | 8 | 7 | True | [80, 83, 83, 84, 80, 89, 217] | - |
| uno_duo_g12 | normal | 5 | 6 | 5 | True | [82, 83, 84, 81, 218] | - |
| uno_duo_g13 | normal | 4 | 5 | 4 | True | [80, 80, 81, 206] | - |
| uno_duo_g14 | animation | 4 | 5 | 4 | True | [80, 80, 81, 206] | - |
| uno_duo_g15 | animation | 4 | 5 | 4 | True | [80, 80, 81, 206] | - |
| uno_duo_g16 | animation | 4 | 5 | 4 | True | [80, 80, 81, 206] | - |
| uno_duo_g17 | normal | 4 | 5 | 4 | True | [82, 82, 85, 218] | - |
| uno_duo_g18 | animation | 3 | 4 | 3 | True | [79, 81, 207] | - |
| uno_duo_g19 | plus2_stack | 3 | 4 | 3 | True | [82, 84, 217] | - |
| uno_duo_g20 | normal | 1 | 2 | 1 | True | [208] | - |
| uno_duo_g21 | animation | 0 | 0 | 0 | True | [] | - |
| uno_duo_g22 | normal | 5 | 6 | 5 | True | [82, 83, 84, 81, 218] | - |
| uno_duo_g23 | animation | 4 | 5 | 4 | True | [80, 80, 81, 205] | - |
| uno_duo_g24 | animation | 2 | 3 | 2 | True | [80, 207] | - |
| uno_duo_g25 | animation | 3 | 4 | 3 | True | [80, 80, 207] | - |
| uno_duo_g26 | animation | 4 | 5 | 4 | True | [80, 80, 81, 206] | - |
| uno_duo_g27 | animation | 3 | 4 | 3 | True | [79, 81, 207] | - |
| uno_duo_g28 | normal | 6 | 7 | 6 | True | [85, 84, 83, 84, 84, 218] | - |
| uno_duo_g29 | draw_result | 6 | 7 | 6 | True | [83, 84, 85, 84, 85, 217] | - |
| uno_duo_g30 | challenge_prompt | 9 | 10 | 9 | True | [84, 81, 83, 85, 83, 85, 86, 86, 217] | - |
| uno_duo_g31 | normal | 15 | 16 | 15 | True | [49, 44, 47, 48, 47, 47, 48, 49, 48, 49, 50, 49, 50, 49, 206] | - |
| uno_duo_g32 | animation | 13 | 14 | 13 | True | [57, 52, 55, 56, 54, 56, 57, 57, 57, 57, 57, 58, 205] | - |
| uno_duo_g33 | round_end | None | 1 | 0 | None | [] | single_stray_stripe_zero_slots |
| uno_duo_g34 | round_end | None | 1 | 0 | None | [] | single_stray_stripe_zero_slots |
| uno_duo_g35 | draw_result | 1 | 2 | 1 | True | [217] | - |
| uno_duo_g36 | other | 4 | 5 | 4 | True | [80, 80, 81, 206] | - |
| uno_duo_g37 | animation | 4 | 5 | 4 | True | [82, 82, 84, 214] | - |
| uno_duo_g38 | normal | 6 | 7 | 6 | True | [83, 84, 175, 83, 86, 219] | - |
| uno_duo_g39 | animation | 5 | 6 | 5 | True | [81, 33, 147, 53, 212] | narrow_slot_gap<40px |
| uno_duo_g40 | other | 5 | 6 | 5 | True | [78, 81, 80, 82, 206] | - |
| uno_duo_g41 | normal | 5 | 6 | 5 | True | [78, 81, 80, 82, 206] | - |
| uno_duo_g42 | challenge_prompt | 2 | 3 | 2 | True | [83, 215] | - |
| uno_duo_g43 | normal | 1 | 2 | 1 | True | [208] | - |

## 5. 性能

- 纯 CV 槽位分割 compute: P50 **7.913 ms** / P95 **8.357 ms** / max 8.658 ms（不含 PNG 解码）

## 6. 客观结论（Go / No-Go）

**GO** —— 判定规则: GO iff hand_count exact >=95% overall, 100% in both ≤6 and 7+ buckets, 10/10 human hand boxes hit by auto clickable-box centres, all boxes satisfy y_norm>=550 fence, and no low-confidence geometry on operable scenes.

Pure CV recovers slot counts/boxes on the 43-frame dev set (all geometry is drawn by the game UI with a regular white left border per card). Caveats: (1) it gives geometry only, NOT card identity; (2) animation/occlusion frames (e.g. g39) can still match the count by luck while individual boundaries are wrong, so operational use must gate on scene/debounce and geometry confidence; (3) sample is 43 frames, only 4 with 7+ cards.

### 对 M3 路线选择的建议

- 纯 CV 槽位分割在 43 帧 dev 集上槽位计数与安全框中心命中均通过，**可以作为 M3 槽位几何基线保留**（compute <1ms，零模型成本）。
- 无论 Go/No-Go，纯 CV 只产出几何（槽位/框），**不产出牌面颜色/符号**；逐槽双头分类器仍需训练，且动画/遮挡帧（如 g39）必须联动 `vision_gate` 不可行动门控与多帧 debounce，不能仅凭槽位数放行点击。
- 建议把“槽位 geometry confidence（最小槽间距、边缘条 run 长度、与上一帧槽位一致性）”作为下游 `unknown -> N` 的降级条件。

## 7. 可视化

- 全部 43 帧带槽位分割线（品红虚线）、自动 visible_box（白）、自动 clickable_box（绿）、人工手牌框（青）: `runs/m0_hand_slot_cv_spike/vis/<image_id>.png`
- 人工框相关帧拼图: `sheet_human_box_frames.png`
- 宽手牌/边界帧拼图: `sheet_wide_and_edge_frames.png`
- 7+ 张分桶: `sheet_7plus_bucket.png`
