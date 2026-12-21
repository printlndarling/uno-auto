# Phase 7 回放审计与修复报告

- 生成日期：2026-12-20
- 实战基线：`runs/agent_auto_20261220_100707/`（真实对局 1 局，实际结算 **WIN / 第 1 名**，队友 Ronaldo 最后出 `绿1`，排行榜 `恭喜！第1名`：Ronaldo 170 / 繁星_逐梦 170 / gee姐 -173 / 随陌 -167）
- 回放录屏：`/home/darling/视频/Kooha/Kooha-2026-12-20-10-21-07.webm`（VP8，1722×958，30 fps）
- 本轮未启动游戏、未发送任何 `adb input tap`、未调用外部付费 API；未修改任何历史 `runs/` 目录与既有评测报告。

## 1. 素材口径与审计边界

| 用途 | 真相来源 | 说明 |
|---|---|---|
| 真实牌局事件、出牌顺序、开局方向、UNO 时点、牌面与弹窗遮挡 | 回放录屏抽帧 `runs/phase7_replay_audit/keyframes/` | 回放帧会显示左右对手正面明牌并带回放控制条，**仅作事件/牌面真相**，不用于标定视觉阈值 |
| `WIN` 结算模板与判定阈值 | 实战存图 `runs/agent_auto_20261220_100707/frame_result.png` 及既有 UI 负样本 | 实战存图为胜利特写（`胜利 / 170 / 点击跳过`），并非排行榜页；`frame_leaderboard_png` 在该历史记录中为 `null` |
| 对手牌背计数、`vision_gate` 阈值、手牌/顶牌识别阈值 | 实战存图 `runs/agent_auto_20261220_100707/frame_*_rec.png` 与实战 JSONL | 不从回放正面明牌反推阈值，不针对回放调参 |
| 历史基线 | `runs/phase6_tactical_upgrade/eval_track_a_v31_phase6/` | 离线 Gold-43 / r02 对比基线；语义差异忽略耗时字段后为 0 |

说明：用户确认“排行榜‘再来一局’ `(322,921)` 会返回原房间”，因此排行榜页不应被当作新开局起点；本轮也保持胜利特写页不触发“继续/再来一局”点击。

## 2. ffmpeg 关键帧抽取清单

抽取命令（每个时间戳一次；输出到新建目录，不写历史 `runs/`）：

```bash
ffmpeg -y -ss <MM:SS> -i "/home/darling/视频/Kooha/Kooha-2026-12-20-10-21-07.webm" \
  -frames:v 1 "runs/phase7_replay_audit/keyframes/kf_<MMSS>.png"
```

视频探测：`vp8 / 1722x958 / 30 fps`；共抽取 **43** 张关键帧，均为 1722×958：

| 时间 | 文件 | 尺寸 | 字节数 |
|---|---|---|---:|
| 00:12 | `kf_0012.png` | 1722x958 | 1416738 |
| 00:13 | `kf_0013.png` | 1722x958 | 1411568 |
| 00:14 | `kf_0014.png` | 1722x958 | 1501801 |
| 00:15 | `kf_0015.png` | 1722x958 | 1563415 |
| 00:20 | `kf_0020.png` | 1722x958 | 1525145 |
| 00:21 | `kf_0021.png` | 1722x958 | 1495181 |
| 00:22 | `kf_0022.png` | 1722x958 | 1499400 |
| 00:24 | `kf_0024.png` | 1722x958 | 1526932 |
| 00:25 | `kf_0025.png` | 1722x958 | 1553920 |
| 00:26 | `kf_0026.png` | 1722x958 | 1542320 |
| 00:27 | `kf_0027.png` | 1722x958 | 1540642 |
| 00:28 | `kf_0028.png` | 1722x958 | 1535549 |
| 00:29 | `kf_0029.png` | 1722x958 | 1542703 |
| 00:30 | `kf_0030.png` | 1722x958 | 1435961 |
| 00:31 | `kf_0031.png` | 1722x958 | 1460804 |
| 00:32 | `kf_0032.png` | 1722x958 | 1499287 |
| 00:48 | `kf_0048.png` | 1722x958 | 1474830 |
| 01:28 | `kf_0128.png` | 1722x958 | 1419619 |
| 01:29 | `kf_0129.png` | 1722x958 | 1421279 |
| 01:30 | `kf_0130.png` | 1722x958 | 1429604 |
| 01:31 | `kf_0131.png` | 1722x958 | 1396130 |
| 01:52 | `kf_0152.png` | 1722x958 | 1425898 |
| 01:53 | `kf_0153.png` | 1722x958 | 1380201 |
| 02:02 | `kf_0202.png` | 1722x958 | 1422614 |
| 02:03 | `kf_0203.png` | 1722x958 | 1386856 |
| 02:04 | `kf_0204.png` | 1722x958 | 1381709 |
| 02:05 | `kf_0205.png` | 1722x958 | 1391794 |
| 02:06 | `kf_0206.png` | 1722x958 | 1386710 |
| 02:07 | `kf_0207.png` | 1722x958 | 1373606 |
| 02:08 | `kf_0208.png` | 1722x958 | 1369163 |
| 02:09 | `kf_0209.png` | 1722x958 | 1369791 |
| 02:10 | `kf_0210.png` | 1722x958 | 1376843 |
| 02:11 | `kf_0211.png` | 1722x958 | 1383853 |
| 02:12 | `kf_0212.png` | 1722x958 | 1325258 |
| 02:21 | `kf_0221.png` | 1722x958 | 1420621 |
| 02:22 | `kf_0222.png` | 1722x958 | 1447668 |
| 02:23 | `kf_0223.png` | 1722x958 | 1441714 |
| 02:24 | `kf_0224.png` | 1722x958 | 1431316 |
| 02:28 | `kf_0228.png` | 1722x958 | 1394546 |
| 02:29 | `kf_0229.png` | 1722x958 | 1394832 |
| 02:30 | `kf_0230.png` | 1722x958 | 1401071 |
| 02:31 | `kf_0231.png` | 1722x958 | 660104 |
| 02:32 | `kf_0232.png` | 1722x958 | 685435 |

辅助审计产物（均位于新目录 `runs/phase7_replay_audit/`，不改历史）：
- 诊断裁剪：`keyframes/dbg_f381.png`、`dbg_f435.png`、`dbg_f455.png`、`dbg_f489.png`（370×300）
- 对照图：`contact_sheet_1.png`、`frame455_draw_crop.png`、`frame489_draw_crop.png`、`f124_hand_crop.png`、`f124_slot1.png`、`f124_slot2.png`、`f124_top_hand.png`、`kf0012_hand_crop.png`、`kf0012_top_hand.png`、`f381/f455/f489_{left,right}_roi.png`

## 3. 关键帧与实战存图对照结论

### 3.1 开局方向与行动方翻转（P1-5）

- 回放真相：开局为 **顺时针（cw）**——右侧 `随陌` 行动后轮到己方 `繁星_逐梦`；己方打出 `绿Reverse` 后方向由 cw 翻为 ccw。
- 实战旧日志：初始无条件按 `ccw` 处理，且 `10:07:56` 在无 Reverse 时因行动方/计数抖动误报 `DIRECTION_FLIPPED(cw→ccw)`。
- 修复：`MatchTracker` 进入对局后方向置为 `pending/unknown`，由首个稳定的 `active_seat` 转换或 Reverse 推断真实方向（推断为 cw 时反转事件直接给出 to=ccw）；已知方向下只有 Reverse 才翻转，并对非 Reverse 的转换抖动做确认去抖，避免 10:07:56 类假翻转。

### 3.2 抽牌后伪“自己出牌”与顶牌动画（P1-6）

- 回放/实战对照：`10:07:57`、`10:08:38` 己方 `D` 抽牌后顶牌动画闪烁，旧 tracker 把同座位同数量变化误记成 `自己 出 X (己:N→N张)` 的伪事件。
- 修复：己方抽牌后仅当最新顶牌与记录到的 `drawn_card` 标签一致时，才允许同数量顶牌变化提交为真实出牌；`_self_drawn_pending` 在轮到其他座位或真实出牌后清除。真实 `DRAW_PLAY` 仍正常提交。

### 3.3 同色出牌后同秒“缺色”矛盾（P1-6）

- 实战旧日志：`10:08:22`、`10:08:40`、`10:09:27` 等座位刚打出颜色 X，同一秒计数回弹又记录该座位 `lacks X`。
- 修复：严格模式下，若本回合起始顶牌颜色与刚打出牌颜色相同，抑制该次 PLAYER_DREW/缺色推断；并在座位打出某颜色时清除/压制该颜色的矛盾缺色信念。仅 `strict` 运行时启用，保持既有离线/Phase3 测试语义。

### 3.4 `+2`/`+4` 惩罚与失败质疑 `+6` 结算（P1-6）

- 回放 02:21–02:24 显示惩罚/质疑失败结算期间的手牌滑入动画会被误当成普通摸牌。
- 修复：当回合起始顶牌或当前顶牌为 `+2`/`+4`，或本回合出现过 `challenge_prompt` 时，禁止将 PLAYER_DREW/缺色作为新信念来源；下次真实提交后清除 `_challenge_seen`。

### 3.5 UNO 告警真假对照（P1-6）

- 回放真实 UNO 时点：**01:27 左家、01:40 右家、01:58 上家（队友）、02:00 左家**。
- 实战旧日志出现 12 条 `UNO_ALERT`（如左家多次误报、3–5 张手牌时持续重复），其中不少为假阳性。
- 修复：
  - `read_uno_alert` 仅在检测到 **≥3 个字母连通域、面积 350–1800、宽高 28–70、y 35–140** 时判真；实测 live 489/381 左家为真（3 连通域），live 175/254/331 与多个 UI 负样本为假。
  - 左右家仅在已确认手牌数 `None` 或 `<=2` 时允许告警，并要求连续帧确认；同一状态仅上升沿触发一次，避免持续重复。
  - 新增上家（队友）UNO 告警：已确认队友手牌数 `<=1` 的上升沿触发，手牌回到 `>2` 后复位。

### 3.6 独立 `C` 抢对手选色（P0-2 / frame175）

- 实战 frame175 为左家 `gee姐` 打出 `万能` 后的选色轮，旧逻辑独立 `C` 兜底会在己方未触发变色时抢点。
- 修复：runner 维护 `self_color_owned_until / turn / top` 短 TTL（6.0s）。仅在己方主动执行 `PC`/`UPC` 或 `DRAW_PLAY 万能/万能+4` 成功后 arm；独立 `C` 仅在窗口内允许，点击一次选色、TTL 过期、行动方转为其他座位、或非 `color_select` 场景下回合变化/顶牌离开后立即清除。frame175 场景 `color_owned=False`，发送 0 次 `C` 点击。

### 3.7 `蓝0` 保留/打出总分不一致与重复终局行（P1-3 / frame381）

- 实战 frame381：识别为 `蓝0`（tight synthetic_glyph，conf 0.6656；legacy wide crop 会误读 `蓝2`），`KEEP total=0.0` 高于 `PLAY total=-2.0`（`avoid_feed=-25`、`deck_bias=-7`），旧实现仍执行 `DRAW_PLAY`。
- 修复：`engine._draw_result_tactical` 统一按 `candidate_scores` 各行总分取最大：
  - `KEEP > PLAY` 时返回 KEEP（`draw_result_tactical_keep_higher_total`）；
  - `PLAY > KEEP` 时返回 PLAY 并按最优颜色选色（`draw_result_tactical_play_higher_total`）。
- 运行时弱 legacy 识别（confidence <0.60 且非万能）会复跑 tight/synthetic 路径，frame381 rec 图稳定给出 `蓝0`。
- 终局输出：`_candidate_rows` 对同卡同 option/color/total/selected 行去重，不再同时打印 `蓝0` 与 `PLAY:蓝0` / `红4` 与 `PLAY:红4`。

### 3.8 半遮挡抽牌 `蓝Reverse`（P2-7 / frame455）

- 回放 01:52–01:53 真相：顶牌确为 `红Reverse`，抽到的 `蓝Reverse` 与顶牌同类型合法可出。
- 实战 frame455：`draw_result` 弹窗遮住抽牌下半部分，synthetic 仅得 `glyph_symbol=1 conf 0.328` → `unknown`，旧决策 `DRAW_KEEP unknown`。
- 修复：runtime tight 路径在标签仍 unknown 且颜色可靠（B）时，新增 `_detect_occluded_reverse`：在抽牌 ROI 中找 ≥2 个孤立白色箭头连通域（面积 250–600、宽高 22–36、不触边，面积比 ≤1.6、垂直堆叠 12–40px、顶底 cx 对角偏移 3–24px），实测 frame455 两连通域面积 411/398、位置 (39,38,29,29)/(30,61,27,29)，输出 `蓝Reverse`，mode `occluded_reverse_fallback`。
- 非遮挡抽牌结果保持：`黄6 / 红4 / 红8 / 红9 / 红6`、`蓝0`、`万能+4` 等既有 draw_result 帧输出不变；仅运行时 `enable_table_context=True` 生效，离线 Gold/r02 语义不变。

### 3.9 `DRAW_PLAY 万能/万能+4` 选色链（P0-1 / frame489）

- 实战 frame489：识别 `万能+4`（legacy conf 0.7123），`PLAY total=86.0 > KEEP 0.0`，选中色 G。
- 修复：`WaydroidExecutor.plan_action` 对 `DRAW_PLAY` 先 `tap(draw_result_play_btn)`，若抽到牌为 `万能/万能+4/wild`，则强制包含 `wait_for_popup="color_select"`（超时 `color_select_timeout_ms`，默认 ≤3200ms）与 `tap(color_<best_color>)`，颜色非法时抛 `ExecutorSafetyError`；非万能仍保持单次点击。runner 在万能 `DRAW_PLAY` 后立即 arm 3D 立方体选色候选期待（`arm_color_select_expectation(frames=12)`）并设置 `C` 所有权，frame489 可在轮盘出现时主动完成选色而非等待 8–9s 超时。

### 3.10 `WIN` 胜利结算（P1-4 / 回放 02:28–02:32）

- 回放 02:28–02:32：胜利展示后排行榜 `恭喜！第1名`，Ronaldo 170 / 繁星_逐梦 170 / gee姐 -173 / 随陌 -167；用户确认实际第 1 名。
- 实战口径：`runs/agent_auto_20261220_100707/frame_result.png` 是 **胜利特写页**（`胜利 / 170 / 点击跳过`），不是排行榜；旧 `validate_result_leaderboard` 将其判为 UNKNOWN，`match_record.json` 记为 `outcome: UNKNOWN`。
- 修复：
  - 从实战 `frame_result.png` 裁剪新模板 `data/templates/result_win_splash_1706x960.png`（仅用 live 存图，不用回放）。
  - `validate_result_leaderboard` 新增加速度特征 ROI：`yellow_logo` (680,340,1130,600)、`green_logo` (500,330,1300,720)；仅当 `dark_overlay>=0.65 & yellow_logo>=0.25 & green_logo>=0.20` 才计算模板匹配，胜利特写判据为 `dark_overlay>=0.70 & yellow_logo>=0.28 & green_logo>=0.22 & splash_template>=0.72`。
  - 实测 live `frame_result.png`：dark=0.8007、yellow_logo=0.3735、green_logo=0.3219、template=1.0；负样本 u06 dark=0.841、u07 dark=0.755 均不误判；排行榜页 dark≈0.53 提前短路，仍走原排行榜判定。
  - 新字段 `is_victory_splash`、`splash_template_score`、`splash_reasons`、`is_result_page`；`is_leaderboard` 对胜利特写为 `False`，避免 lifecycle 误点“继续/再来一局”。
  - `MatchArchive.update_settlement` 接受 `is_result_page/is_victory_splash` 的非 UNKNOWN 结果；`MatchLifecycle` 在 POST_MATCH_RESULT 仅对明确 `is_leaderboard is True` 执行 continue 点击。未见的 `LOSS`/`DRAW` 仍返回 `UNKNOWN`、数值字段为 `null`，不瞎猜。

### 3.11 开局 7 张紧凑手牌误读（P2-8 / frame124）

对照 live `frame_000124_rec.png` / `decision_trace.jsonl` 与回放 `kf_0012.png` 真相：

| 位置 | 真实牌面（回放/人工核对） | live 识别结果 | 结论 |
|---|---|---|---|
| 己方 slot1 | `黄3` | `红1`（conf 0.841，floated 高亮） | 颜色/数字均误读 |
| 己方 slot2 | `黄9` | `蓝5`（conf 0.779） | 颜色/数字均误读 |
| 己方 slot3/4 | `黄+2` / `黄禁止` | `黄+2` / `黄禁止` | 类别正确，但置信度仅 0.370 / 0.381（重叠遮挡） |
| 己方 slot5/6 | `绿Reverse` / `蓝5` | `绿Reverse` / `蓝5` | 正确 |
| 队友（上家） | 含 `黄禁止`、`绿2` | `蓝禁止`、`绿6` | 2 处颜色/数字误读 |

根因：
1. **紧凑扇形 + 浮起卡片几何异常**：slot1 `visible_box=[657,629,80,324]` 高度 324px，远高于普通手牌约 215–225px；slot6 `visible_box=[1068,741,212,212]` 宽度 212px，捕获到相邻重叠区域。开局 7 张手牌横向重叠最大，裁剪框包含邻牌边缘与黄色/蓝色混合背景。
2. **分类器对低置信重叠裁片无一致性约束**：slot3/4 color_conf 仅约 0.45–0.47，说明颜色头在重叠边缘已不稳；当颜色与符号同时低置信时，直接输出 top-1 导致 `黄3→红1`、`黄9→蓝5` 这类同时错色错点。不是单纯“裁剪过窄”：扩框会带入更多邻牌，实测 tight crop 对开局的收益有限且可能破坏既有回放/离线帧。
3. **离线零退化约束**：该误读发生在运行时 table_context/手牌 slot 分类路径；本轮未对 classifier 阈值/训练集做改动（避免影响冻结 Gold-43/r02 语义）。

建议（后续单独小步验证）：
- 在 `enable_table_context=True` 运行时增加开局几何约束：对 slot 高度 > 280px 或宽度 > 150px 的异常框，优先按邻牌等宽边界重构紧凑 crop，再做颜色主导 + 符号分类。
- 增加“颜色像素主导与分类颜色冲突时回退到主导颜色”的运行时校验（例如 frame455 这类 B 通道 fraction 0.52 的可靠颜色可约束符号解析），但需先收集开局 7 张带标注裁片做回归集。
- 不建议本轮直接改离线分类模型或放宽阈值。

## 4. 代码改动摘要

| 优先级 | 文件 | 改动 |
|---|---|---|
| P0-1 | `runtime/waydroid_executor.py` | `normalize_action` 兜底 `selected_color/color`；`DRAW_PLAY` 万能/万能+4 追加 `draw_result_play` → `wait_for_popup=color_select` → `color_<best>` 链；非法颜色抛 `ExecutorSafetyError` |
| P0-1/P0-2/P2-9 | `tools/run_uno_agent_waydroid.py` | 万能 `DRAW_PLAY` 后 arm 3D 选色期待；`self_color_owned_*` 6s TTL 所有权与点击/回合/顶牌清除；终局候选行去重；移除旧 `[战场]`/`[auto] 理由` 重复输出；同一行动 1.5s 块级去抖（忽略顶牌动画期间的牌数/手牌抖动） |
| P1-3 | `uno_engine/engine.py` | `_draw_result_tactical` 的 KEEP/PLAY 统一按总分取最大并选择最优颜色 |
| P1-4 | `runtime/ui_detectors.py`、`runtime/match_archive.py`、`runtime/match_lifecycle.py`、`data/templates/result_win_splash_1706x960.png` | 胜利特写模板与 ROI 判据；`is_victory_splash/is_result_page`；存档记录 WIN；lifecycle 不误点排行榜继续 |
| P1-5/P1-6 | `runtime/match_tracker.py`、`table_context/extractor.py` | 方向 pending 推断与去抖；抽牌后伪出牌抑制；同色矛盾缺色抑制；+2/+4/质疑失败期间缺色抑制；UNO 字符连通域校验与手牌数/上升沿去抖、上家 UNO 告警 |
| P2-7 | `track_a_v3/pipeline_v3.py` | runtime 弱 legacy 复跑 tight/synthetic；`_detect_occluded_reverse` 半遮挡蓝 Reverse 兜底 |
| P2-8 | 仅报告 | 根因与建议见 3.11，未做高风险模型/阈值改动 |

## 5. 验证结果

### 5.1 单元/集成测试

- 新增 `tests/test_phase7_replay_fixes.py`：**17 passed**
  - P0-1：万能/万能+4 `DRAW_PLAY` 计划链、执行等待 `color_select` 后点颜色、runner arm 立方体候选
  - P0-2：未拥有 `C` 拒绝（frame175）、点击后/TTL/回合变化清除、executor 单测兼容
  - P1-3：frame381 `蓝0` 高总分 KEEP、终局候选行去重
  - P1-4：live 胜利特写判 WIN 非排行榜、存档更新且不点 continue
  - P1-5：开局 pending 推断 cw、Reverse 仅翻转一次
  - P1-6：抽牌后无伪出牌但真实 DRAW_PLAY 保留、同色缺色抑制、+4 惩罚/失败质疑无缺色、假 UNO 抑制与 extractor 假环
  - P2-7：frame455 半遮挡 `蓝Reverse` 与既有 draw_result 帧不退化
  - P2-9：无旧 `[战场]`/`[auto] 理由` 重复、同回合块级去抖
- 全量测试：`venv/bin/python -m pytest -q tests` → **319 passed in 50.28s**

### 5.2 Gold-43 / r02 离线语义零退化

- 基线：`runs/phase6_tactical_upgrade/eval_track_a_v31_phase6/`
- 本轮输出：`runs/phase7_replay_audit/eval_track_a_v31_phase7/`（`eval_phase7.log` 同步保留）
- 忽略耗时字段（`ms`/`*_ms`/`timings_ms`/`wall_ms` 等）逐条对比：
  - Gold-43：43/43 语义差异 **0**
  - r02：107/107 语义差异 **0**
- 指标与 Phase 6 一致：
  - Gold-43：top strict 69.4%，key hand exact 77.5%，effective color 100%，fence 100%，protocol 100%
  - r02：hand count 99.1%，DS>=7 wide 97.6%，aligned key 92.0%（DS>=7 90.0%），top vs fused 74.7%

### 5.3 100 次预热性能/显存基准

`latency_vram_benchmark.json`（r02 真实 1706×960 帧，warmup 20 + 100 次）：

- compute P50/P95/P99：**63.2 / 75.9 / 77.7 ms**（P95 < 100ms 通过）
- with_decode P50/P95/P99：100.0 / 109.1 / 113.0 ms
- VRAM alloc / max_alloc / reserved / max_reserved：**48.86 / 63.57 / 98.0 / 98.0 MB**（< 200MB 通过）
- 预算布尔：`compute_p95_under_100ms=true`、`vram_under_200mb=true`

### 5.4 冻结文件与红线校验

- 冻结 `data/annotations/annotations.jsonl` SHA256 前后均为：
  `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`
- 原始 43 张截图、协议 v1.50、历史 `runs/` 与既有评测报告未修改；所有新产物仅写入 `runs/phase7_replay_audit/` 与代码/测试/新模板文件。
- 本轮未执行真机 `adb input tap`、未启动游戏、未调用外部付费 API。

## 6. 剩余风险与后续建议

1. 未见的 `LOSS`/`DRAW` 结算模板仍返回 `UNKNOWN`；本轮只标定实战 `WIN` 胜利特写，不猜测未知结果。后续如需支持 LOSS/DRAW，应采集各自真实存图后以同样方式标定。
2. 历史 run 只有胜利特写存图、无排行榜页存图；排行榜“再来一局”返回原房间的语义已由用户确认，后续若启用 `--auto-queue` 需结合房间状态/返回原房间行为单独验证，避免误循环。
3. P2-8 开局紧凑手牌误读保留为已知视觉问题；建议按 3.11 的运行时几何约束 + 开局标注裁片回归方案单独迭代，勿直接用回放正面牌面调分类阈值。
