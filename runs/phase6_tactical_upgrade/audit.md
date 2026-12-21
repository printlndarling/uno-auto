# Phase 6 取证审计（真实设备 3 局：234748 / 235122 / 235350）

范围：只读审计现有 `runs/agent_auto_20261219_234748/`、`..._235122/`、`..._235350/`
的审计/事件/截图，不启动游戏、不发送任何真机 adb input tap、不改冻结标注与历史报告。

## 1. `234748 f62` 首回合「命中下家缺色绿」来源与可信度

**结论：不可信，属于开局发牌/动画期计数跳变导致的假缺色；已从生命周期与可信度账本两层根除。**

证据链：

- `234748 agent_audit.jsonl` 中，`f45–f55` 处于 `WAITING_FOR_MATCH`（进入对局前），
  发牌动画使手牌识别数从 3 张增长到 7 张；`f54–f60` 顶牌稳定为 `绿3`。
- 生命周期在 **f56** 才进入 `IN_MATCH`；f62 时两侧手牌计数都是 5 张。
- 旧 `MatchTracker` 从第一帧（含 `WAITING_FOR_MATCH`）就无条件运行且无确认/冷静期。
  旧 `draw_events` 在开局阶段产生伪事件：
  `{turn_seq: 2, seat: "right", color: "G", from: 4, to: 5}` —— 这是首回合前
  对手计数从 4 跳到 5 的过渡噪声，被当成「下家面对绿色时主动摸牌」，
  写入 `lacks_color["right"] = ["G"]`。
- 因此 f62 推荐理由里的 `命中下家缺色绿` 完全来自这条开局伪证据，而不是真实
  对手缺色；f62 本身还在双方 5 张、无有效历史出牌的首回合。

修复（Task 2 实现于 `runtime/match_tracker.py` + `track_a_v3/pipeline_v3.py`）：

1. 生产管线每帧向 tracker 传 `lifecycle_state`；只有 `IN_MATCH` 才允许推理/写事件。
2. 首次进入 `IN_MATCH` 时 `reset()` 清空赛前全部计数/事件/缺色，并进入
   `opening_stabilize_frames=8` 开局稳定期；稳定期内只播种计数与 active_seat，
   **严格禁止**写 `opponent_lacks_color`、draw 事件、方向翻转与出牌事件。
3. 计数采用连续 2 帧一致确认（`count_confirm_frames=2`）；draw 推断严格只接受
   当前行动方在面向颜色 C 时手牌 **恰好 +1** 的非罚牌主动摸牌（`delta == 1`）。
4. 缺色写入 confidence 账本（初始 0.80，重复 +0.08 上限 0.95），并记录
   `last_frame/reason/evidence_count`；低于 0.50 不进入决策用的 `lacks_color`。

## 2. `234748` 方向翻转 `f62→f91→f110→f187`

**结论：f62→f91 的顺时针翻转是噪声；f91 的 `上家(右):2张` 不是真实计数。**

- 轨迹：f62 `ccw/next=right`；f91 `cw/next=left`；f110 又回 `ccw`；
  f187 再 `cw`。该段我方没有打出过 Reverse。
- 真实顶牌时间线（截图/识别）：
  f63 绿8（我方出牌）→ f76 黄8 → f84 黄1 → f89 黄+2 → f92 黄0（我方）
  → f93 黄9 → f96 黄禁止 → f97 黄9 → f102 黄3 → **f104 黄Reverse（动画）**
  → f111 黄1（我方）→ … → f156 蓝Reverse → f181 蓝禁止 → f185 蓝禁止。
- f91 顶牌仍是黄+2 动画/过渡期，尚未出现任何 Reverse；旧 tracker 在 active-seat
  过渡抖动时把 `right→left` 的噪声当成方向翻转。f104 真 Reverse 出现后，旧逻辑
  又因为 `_turn_reverse_seen` 锁存/重复消费在 f110 反向翻回 `ccw`，之后 f156/
  f298 真 Reverse 与 active-seat 噪声叠加，造成 f187/f301 翻转持续不同步。
- f91 截图 `frame_000091_rec.png` 人工核对：右侧牌扇明显有约 4–5 张牌背，
  `上家(右):2张` 是密集牌扇检测器在该帧的 false-low 计数噪声，并非真实 2 张；
  左侧 4 张检测正常。因此 f91 的 `上家(右):2张` 不可作为残局威胁依据。

修复：

- 方向只允许两种确认来源：
  1) 每张可见 Reverse 顶牌令牌**只消费一次**（`via_reverse_or_active="reverse"`）；
  2) 连续 ≥2 次已提交行动方与当前方向顺序不符（`direction_mismatch_frames=2`，
     `via_reverse_or_active="active_seat"`）。
- 单帧 active_seat 抖动不提交、不翻方向；开局稳定期不产生方向事件。
- 计数 2 帧确认 + 开局抑制，避免把牌扇单帧误检当作威胁计数。

## 3. `234748 f538` 与 `f565` 抽牌弹窗原始取证

### 3.1 `f538`（`DRAW_KEEP 黄6 不可出`）

- 原始截图 `runs/agent_auto_20261219_234748/frame_000538_rec.png`：
  弹窗大牌面是 **黄色 6**，弹窗后方可见红色牌角（被遮挡）。
- 旧记录：`drawn_card_info = 黄6`（mode `synthetic_glyph`，glyph topology `8->6`，
  tight_color=Y，tight_conf=0.1874，confidence=0.5703）；
  top 检测 `红8`，`top_det.score=0.4689`（低于可靠阈值），有效色 R。
- 规则：`黄6` 与 `顶 红8 / 有效色 R` 既不同色也不同数字/动作 → 判非法 KEEP。
- 真实原因有两层：
  1) 顶牌被居中抽牌弹窗遮挡/误识别（低分 0.4689，且与弹窗可出态矛盾）；
  2) 客户端既然显示「打出/保留」弹窗，抽到的牌在当前客户端状态**必然可出**。
- 旧逻辑只信 stale 顶牌标签，没有利用弹窗可出态，导致误 KEEP。

### 3.2 `f565`（`unknown`）

- 原始截图 `frame_000565_rec.png`：弹窗大牌面清晰是 **红色 4**。
- 旧记录：top_det `found=False`，top label `红Reverse`，eff R；
  `drawn_card_info = unknown`（legacy_wide_crop 读到 WILD/7，tight_color UNKNOWN，
  tight_conf=0.0925）。
- 像素取证（紧裁 `(825,385,1065,562)`）：红 mask 占比 **0.5404**，黄 0.0646、
  绿 0.0815、蓝 0.0560；HSV 高饱和占比 0.6966。颜色本身非常明确，是缩小的
  tight color head 低置信度导致降级 unknown。
- 修复后 `pixel_color=R`，合成字形识别为红4，顶牌红Reverse/有效色 R 下合法
  `DRAW_PLAY`。

### 3.3 修复（保留既有拓扑修复）

- `track_a_v3/pipeline_v3.py` 新增 `_dominant_drawn_pixel_color()`：在紧裁抽牌
  牌面用 RGB/饱和度区域占比做主色校准；当 tight color head 为 UNKNOWN 或
  低置信度（<0.5）或与像素主色冲突时采用像素主色。对 f538 得 Y、f565 得 R；
  同时对历史真实弹窗 212333 f291 得 G（旧模型误读蓝）。
- 保留并继续使用 `_synthetic_drawn_card` + `_correct_drawn_symbol_topology`：
  `200804 f391=红8`（holes 2）、`200804 f454=红9`（holes 1, `8->9`）、
  `184805 f577=红6`（holes 1, `8->6`）全部不退化。
- `GameState` 新增 `draw_result_popup_hint` / `draw_result_top_occluded`；
  pipeline 在 draw_result 场景识别到有效抽牌牌面时提供弹窗可出提示，顶牌
  found=False / score<0.55 / label unknown 时标记 occluded。引擎
  `_draw_result_tactical` 在显式 hint/occluded 且非 wild 牌被 stale 标签判
  非法时，明确以「弹窗可出态」放行 PLAY，并在理由中写明
  `弹窗可出提示生效: 顶牌被遮挡/误读, 信任客户端可出态`；默认字段 False，
  不改变离线/单测的无 hint 非法 KEEP 语义。

## 4. 其他相关缺色证据可信度（235122 / 235350 / 234748）

- `235350 f222`：C 理由 `封锁下家缺色蓝`，旧 lacks right B 来自 turn3/7 两次
  同型 `4→5` 计数抖动以及我方 turn12 `8→12`（罚牌式跳变，不应推断缺色）→
  全部为新账本过滤项（非严格 +1 主动摸牌不计；开局/计数确认抑制）。
- `235122 f380`：C 理由 `下家(右仅剩2张)改缺色红封锁出牌`，旧 lacks right
  `[R,Y]` 来自 turn24/33 的 `1→2` 主动摸牌（可信度中等，须由 confidence
  账本记录并可被后续出红清除）；f288 旧文案「避开其1张回合」在仅剩2张时
  硬编码错误，已改为动态 `仅剩{nc}张 ... 阻止其立即出牌`。
- `234748 f354`：C 理由 `封锁下家缺色蓝`，旧 lacks left B 来自 turn17/turn30
  两次相同 `3→4` 跳变（疑似计数回弹）；新账本记录 evidence_count/confidence
  并按连续摸牌衰减、按回合衰减/过期，且不再对同一跳变反复累加为高可信。
- `234748 f222`（audit 帧，顶蓝8，active unknown，无推荐）与 `235122 f380`
  （动画帧顶 unknown、eff G，无出牌事件）均无可用真实出牌事件；新 tracker
  在动画/无关帧不编造 CARD_PLAYED/DIRECTION_FLIPPED/缺色事件。

## 5. 红线与验收对照

- 冻结 `data/annotations/annotations.jsonl`、原始 43 截图、协议 v1.50、既有
  `runs/` 与评测报告均未修改（SHA256 前后校验一致）。
- 现有 `color_select`（轮盘+立方体）、`post_play_draw_guard`、`popup_timeout`
  抓图、`WAITING_FOR_MATCH -> IN_MATCH -> MATCH_ENDED` 默认路径保持不变。
- 本轮不启动游戏、不发送任何真机 adb input tap、不调用外部付费 API。
