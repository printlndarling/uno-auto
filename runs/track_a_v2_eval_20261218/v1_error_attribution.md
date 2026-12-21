# Track A v1 误差归因（只读诊断）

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
