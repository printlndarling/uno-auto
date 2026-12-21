# Phase 5 真机三局故障取证与定向修复报告（212333 / 212805 / 213018）

- 取证对象：`runs/agent_auto_20261219_212333`、`runs/agent_auto_20261219_212805`、`runs/agent_auto_20261219_213018`
- 对比图：`runs/phase5_diag_213018/f144_compare.png`（左：f144 触发帧；右：f144 `timeout.png` 原始抓帧 + 四色坐标实测）
- 定向回归：`tests/test_phase5_diag_213018.py`（20 项）
- 说明：本报告全部结论来自历史日志/抓图只读取证与离线回放；未启动游戏、未发送真机 `adb input tap`、未调用外部付费 API。

---

## 0. 结论摘要（先看这里）

1. **`213018` `f144` `frame_000144_timeout.png` 的真实画面是 3D 四色立方体选色器，不是平面 2D 色轮，也不是无 UI 动画残帧。**
   - 旧闸门按平面扇形判红扇：`aspect=1.867` 超出旧范围 `1.20~1.65` → `wheel_red_shape_ok=False` → inline 轮询一直不认 `color_select` → 3.2s 超时且没有发选色点击。
   - 实机 `f144` 的两次手牌点击已成功（手牌 4→3，f145 进入 animation），失败点只在“识别选色器 + 点颜色”。
2. **六次“出牌后 7–10 帧秒点 D”全部是出牌后余波里的假 D，不是没出出去：** 每次都已扣手牌、顶牌就是刚打出的牌；游戏忽略 D 点击；旧 `D` 去抖在尾段无条件出 D。新 `post_play_draw_guard`（4.5s + 顶牌变化提前解除）在六段回放中全部抑制；合法 D（`212805 f335`、`213018 f348`）和真实无牌 D（约 0.3s/2 帧）仍正常触发。
3. **`212805 f209–265` 真卡死根因：** `f229–f260`（32 帧）顶牌 `红+2`、己方可操作且 3 张红牌明确上浮，但旧 +2 tracker 一直保持 `plus2_stack_active=True`，引擎输出 `N: plus2_auto_penalty_wait`，直到非操作帧把 tracker 冲刷掉才在 `f265` 出 `红4`。新 float-truth 判定：己方多张手牌、浮牌全是已知非 +2/非万能牌时，将 `+2` 视为已结算。
4. **`213018 f144–348` 58 秒无动作根因分两段：** 前段是 `f144` 选色超时（已由立方体候选修复）+ `f174–184` 顶 `万能+4` 零浮牌的**安全等待**（不应出 D）；真正长时间失声是 `f260–f302`（43 帧）己方回合手牌 3 张全上浮、1 张标签 `unknown`，旧引擎用 `hand_card_unparsed:unknown` 把整手牌锁死，直到 `f303–305` 游戏托管自动出牌。新逻辑在浮牌真值存在时忽略未知牌、只打已识别的合法上浮牌。
5. **`213018 f55/f80` 连续选绿不是 tap 失败也不是超时默认值：** 点击 `(852,420)` `color_G` 实际已送达且被游戏接受；根因是 `_tactical_context` 把队友颜色重复拼了 3 遍，`_tactical_color_choice` 在“队友主色/己方无该色”时错误回退到 `active_color_fallback`（f55/f80 活跃色 G、f144 活跃色 B），无视己方 3 张黄牌 0 张绿牌。修复后 f55/f80/f144 均改为 `Y / tactical_color_balance`。
6. **队友牌数 `7→12→15→18` 核验：** f55/f80 `7` 正常；f144 旧事件 `12` 含有 2 个重复/桥接框（IoU 0.492/0.508），原始 `timeout.png` 干净检测为 **11** 张；f348 `15`、f366 `14`、f420 `18` 是真实紧密扇形（相邻最大 IoU 0.169/0.162/0.189，远低于 NMS 0.45），NMS 全部保留。修复只去重，不压缩真实宽手牌。
7. **验证结果：** 新回归 20 passed；全仓 `288 passed in 39.84s`；Gold-43 `effective_color 41/41`、协议 43/43 及 r02 全部语义指标与基线逐字段一致（零语义退化）；100 次压测 compute P50/P95/P99=`62.8/74.2/77.7ms`（P95<100ms）；VRAM reserved `98.0MB`（<200MB）；冻结 `annotations.jsonl` SHA256 前后均为 `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`。

---

## 1. 任务 1：`213018 f144` `timeout.png` 解剖与 `万能+4` 选色卡死

### 1.1 `timeout.png` 实际画面与量化实测

`frame_000144_timeout.png` 为 1706×960 原始抓帧，画面中央是 **3D 四色立方体菱形**（下红、左蓝、上绿、右黄），不是 2D 平面四色扇形轮盘；顶部/头像/计时器仍在，倒计时 `02:22`，己方手牌仅剩 `黄3/黄6/黄8`。

| 指标 | 实测值（`timeout.png`） | 旧平面扇形判据 | 新立方体候选判据 | 判定 |
|---|---:|---|---|---|
| `scene`（旧闸门） | `animation` | — | 场景语义保持不动 | 未误报 color_select |
| `gate_operable` | `False` | — | — | — |
| 红扇面积 `wheel_red_area` | **36067** | — | `>= 20000` | 通过 |
| 红扇长宽比 `wheel_red_aspect` | **1.867** | `1.20 ~ 1.65` | `1.75 ~ 2.05` | 旧判失败 / 新判通过 |
| 红扇实心度 `wheel_red_solidity` | **0.783** | `0.65 ~ 0.93` | `0.70 ~ 0.85` | 通过 |
| 红扇质心 `wheel_red_cx, cy` | **872.7, 563.1** | — | `cx 840~905`, `cy 540~610` | 通过 |
| `wheel_red_shape_ok`（旧平面轮盘） | **False** | 平面扇形 | — | 旧闸门拒绝 |
| `wheel_cube_shape_ok` | **True** | — | 立方体候选 | 命中 |
| `cube_color_select_candidate` | **True** | — | 四色 + 立方体 + 自环 + 非结算面板 + 倒计时 | 命中 |
| `wheel_color_pixels` R/Y/G/B | **36035 / 23404 / 16086 / 35881** | 四色均 >= 阈值 | 同左 | 四色齐全 |
| `ring_strip_count` | **816** | `>= 200` 己方行动环 | — | 己方活跃环成立 |
| `panel_count` | **9554** | `< panel_draw_result_min` | — | 不是结算面板 |
| `timer_bright` | **6968** | `>= timer_min_bright` | — | 倒计时可见 |

四色点击坐标在 `timeout.png` 上的像素实测（坐标由 `config/waydroid_buttons_1706x960.json` + `norm_to_pixel` 换算，见 `f144_compare.png` 右图标注）：

| 颜色角色 | norm 坐标 | 像素坐标（1706×960） | 实测 RGB | 实测 HSV | 命中 |
|---|---:|---:|---|---|---|
| 红 `color_R` | (500, 628) | (852, 602) | (231, 49, 25) | H 7.0°, S 89.2%, V 90.6% | ✅ 下红立方体 |
| 蓝 `color_B` | (442, 526) | (754, 504) | (42, 132, 207) | H 207.3°, S 79.7%, V 81.2% | ✅ 左蓝立方体 |
| 绿 `color_G` | (500, 438) | (852, 420) | (36, 234, 44) | H 122.4°, S 84.6%, V 91.8% | ✅ 上绿立方体 |
| 黄 `color_Y` | (558, 527) | (951, 505) | (248, 240, 9) | H 58.0°, S 96.4%, V 97.3% | ✅ 右黄立方体 |

结论：四色坐标在 timeout 帧全部准确落在对应色块中心；`timeout.png` 是完整可交互的己方选色窗口，应当发送颜色 tap。

### 1.2 `f140–f160` 审计 / guard / taps 证据链

- `agent_audit.jsonl`：
  - `f143`: `scene=normal`, `gate_operable=True`, `hand_count=4`, `top=万能+4`, `floated_count=1`, `action_kind=PC`, `reason=tactical_midgame`, `recommend=False`, `stable=False`
  - `f144`: 同上但 `stable=True`, `recommend=True`, `locked_turn=True`，`execution={"status":"timeout","blocked_reason":"popup_timeout:color_select","taps":2,"retry":false}`，`timeout_frame=runs/agent_auto_20261219_213018/frame_000144_timeout.png`
  - `f145`: `scene=animation`, `hand_count=3`, `action_kind=N`（手牌已从 4 变 3，说明手牌点击成功）
- `taps.jsonl` `f144` 仅两条手牌点击（两次 `hand_card`, line `PC 432 821 B`, mono `547374.7808` / `547374.9789`，跨度 0.1981s），**没有第三条颜色 tap**。
- `agent_summary.json` `213018`：`frames=494`, `recommendations=9`, `executed=8`, `timeouts=1`, `actual_taps=14`，唯一 timeout 即 `f144: popup_timeout:color_select`；executor 未 suspended（guard 日志无 suspend/fuse）。
- 时间线：f144 点击手牌后进入 3.2s popup 轮询；轮询期间抓到的就是 `timeout.png`，`analyze_rgb` 返回 `scene=animation`（旧平面轮扇不匹配）→ 3200ms 后超时；随后几帧 animation 过渡，游戏在约 4s 后自动结束/转换（f145–f169 animation）。
- 结论：**不是手牌坐标没点中、不是 180ms 两次点击间隔问题、也不是没有选色 UI；唯一断点是闸门不认 3D 立方体选色器。**

### 1.3 根因修复（上下文门控，保证 Gold-43 / r02 零语义变化）

- `vision_gate/gate.py:114` 新增 `GateConfig` 立方体候选边界（aspect 1.75–2.05、solidity 0.70–0.85、area>=20000）。
- `vision_gate/gate.py:403` `_color_select_wheel_shape` 额外计算 `cube_ok`；旧 `ok`（平面扇形）语义完全不变。
- `vision_gate/gate.py:617` 新增 `is_cube_color_selector_candidate()`；`analyze_rgb` 顶层新增 `cube_color_select_candidate`（`gate.py:653`），**不改 `scene`**。
- `runtime/waydroid_executor.py:497` `_poll_for_popup` 内联 `_probe`：仅当本轮在等 `color_select` 且抓到 `cube_color_select_candidate=True` 时，临时返回 `{"scene":"color_select","operable":True}`，从而继续执行颜色 tap，不改变独立 `C` 接管语义。
- `track_a_v3/pipeline_v3.py:447` 新增 `arm_color_select_expectation(frames=8/12)`；只有己方 `PC/UPC` 执行超时后由 `tools/run_uno_agent_waydroid.py:544` 显式 arm，下一次预测才允许把立方体候选提升为 `color_select`（`pipeline_v3.py:987/1339`）。离线逐帧评测/独立立方体帧（`cap312/313`、r02 `cap119/120`）不会被提升，避免 r02 `scene_vs_gate_fused` 从 99/107 掉分。
- 回归验证：`timeout.png` 上 `cube_color_select_candidate=True`；旧门 `scene` 仍 `animation`；独立 `cap313` 预测仍非 `color_select`；己方 f144 PC 超时后 arm 再读 `timeout.png` 得 `scene=color_select, action=C Y`，手牌 `['黄3','黄6','黄8']`；executor 内联轮询在 `timeout.png` 上直接发 3 次 tap（手牌×2 + `color_Y (951,505)`），状态 `ok`，无超时等待。

### 1.4 `f55/f80` 连续选绿（及 f144 选蓝）的根因：颜色评分回退 bug，不是 tap/超时

- `taps.jsonl`：f55 与 f80 都实际发送了 `color_G` 点击 `(852,420)`（配置 `color_G` norm (500,438)），随后 `guard` 记录 `turn_unlock scene=color_select` 与 `standalone_color_cooldown`，说明选色弹窗被正常处理、颜色点击已送达；不是 timeout 默认值。
- 审计/事件旧值：

| 帧 | 手牌（己方颜色计数） | 队友颜色（单份原值） | 旧选择 | 旧 `color_reason` | 新选择 | 新 `color_reason` | 新策略文本 |
|---|---|---|---|---:|---|---:|---|---|
| `213018 f55` | `万能+4,万能,万能,黄3,黄6,黄8`（Y3，G0） | `R,Y,G,G,B,B,B`（B3） | G | `active_color_fallback` | **Y** | `tactical_color_balance` | 综合手牌/队友颜色选黄 |
| `213018 f80` | `万能+4,万能,黄3,黄6,黄8`（Y3，G0） | `R,Y,G,G,B,B,B`（B3） | G | `active_color_fallback` | **Y** | `tactical_color_balance` | 综合手牌/队友颜色选黄 |
| `213018 f144` | `万能+4,黄3,黄6,黄8`（Y3，G0） | `R,R,Y,G,G,G,G,G,G,B,B,B`（G6） | B | `active_color_fallback` | **Y** | `tactical_color_balance` | 队友主色绿己方无牌,改选手牌多数色黄 |
| `212805 f36`（对照） | `万能,黄1,蓝5,绿Reverse,蓝5,蓝7,蓝禁止`（B4） | `R,Y,Y,G,G,B,B`（B2） | B | `tactical_color_balance` | **B** | `tactical_color_balance` | 综合手牌/队友颜色选蓝（保持） |

- 根因：旧 `_tactical_context` 把队友颜色重复追加 3 次（f55/f80 7 项→21 项；f144 12 项→36 项），`_tactical_color_choice` 在队友主色（B）己方无牌且 `team_n>3` 时跳过平衡候选，直接 `active_color_fallback` 返回当前有效色（f55/f80 为 G，f144 为 B），完全压过己方 3 张黄牌。
- 修复：`uno_engine/engine.py:111` `_tactical_context` 改为单一权威来源（优先 `st.table_context["teammate_colors"]`，否则 `st.teammate_colors`，否则 `tm_cards.color`，规范化为大写，不再重复拼接）；`_tactical_color_choice`（`engine.py:182`）在队友主色己方无牌时改选己方手牌多数色并给 `tactical_color_balance`/`hand_majority`，不会掉到 `active_color_fallback`。另保留 `st_same` 队友花色齐时奇偶策略并加 wild 惩罚（`engine.py:482-485`），避免去重后 wild 分数反超普通数字牌。

---

## 2. 任务 2：六次“出牌后 7–10 帧秒点 D”核查与修复

### 2.1 六段窗口逐项判定（全部是“已出牌后的尾段假 D”，不是牌没出去）

判定依据：每段出牌后 `hand_count` 都下降、`top_card_label` 等于刚出的牌；尾段 `scene=normal, gate_operable=True, floated_count=0, hand_count` 不变（牌未变），引擎据此给 `D/no_legal_*draw`，但游戏忽略 D 点击；随后状态已被对方/动画改变。`floated_count=0` 时旧逻辑把“没有浮牌”当成可立刻抽牌，却没有区分“这张刚出的牌动画尚未结束、实际还不是我们的抽牌回合”。

| # | Run | 出牌帧/动作/牌 | 手牌变化 | 尾段状态（首次/复发假 D） | 假 D 帧 | 出牌完成→D tap 间隔 | 顶牌/浮牌/动作 |
|---|---|---|---|---|---|---:|---|
| 1 | 212333 | `f115 P 黄Reverse`（hand 5） | 5→4（f117 animation） | f121 首次 D（opTrue, flt0, top 黄Reverse），f122 rec | f122 | **2.154s**（546961.2529-546959.0985） | top 黄Reverse=刚出牌，flt0 |
| 2 | 212333 | `f208 UP 红禁止`（hand 2） | 2→1（f210 hc1, animation） | f214 首次 D，f215 rec | f215 | **2.154s**（546987.8325-546985.6787） | top 红禁止=刚出牌，flt0 |
| 3 | 212805 | `f36 PC 万能→B`（hand 7） | 7→6（f38） | f44 首次 D，f45 rec | f45 | **2.821s**（547212.1912-547209.3698） | top 万能=刚出牌，flt0 |
| 4 | 212805 | `f308 P 绿Reverse`（hand 6） | 6→5（f310） | f314 首次 D，f315 rec | f315 | **2.300s**（547287.9919-547285.6914） | top 绿Reverse=刚出牌，flt0 |
| 5 | 213018 | `f55 PC 万能→G`（hand 6） | 6→5（f57） | f64 首次 D，f65 rec | f65 | **3.115s**（547351.5426-547348.4278） | top 万能=刚出牌，flt0 |
| 6 | 213018 | `f80 PC 万能→G`（hand 5） | 5→4（f82） | f89 首次 D，f90 rec | f90 | **3.216s**（547359.8518-547356.6361） | top 万能=刚出牌，flt0 |

注：间隔为真实日志中“出牌完成最后一次 tap mono → 假 D tap mono”；与用户观察的 7–10 帧（帧间隔约 0.3s）一致。每次假 D 的 `hand_count` 未增长（没有真的抽到牌），证明 D tap 被游戏忽略；真正出牌已生效。

### 2.2 修复：`post_play_draw_guard` + 非动作 N 不占锁

- `tools/shadow_mode_waydroid.py:52` `StabilityDebouncer`：
  - 新增可注入 `clock`（默认 `time.monotonic`）与 `post_play_draw_guard_ms=4500.0`；记录 `_last_play_card/_last_play_kind/_last_play_ts`。
  - 对 `P/UP/PC/UPC/DRAW_PLAY` 推荐真正发出时写 guard；`note_play_completed(res)`（`shadow_mode_waydroid.py:247`）在 executor 实际 tap 完成后刷新时间戳。
  - `_post_play_draw_guard_blocks(res)`（`shadow_mode_waydroid.py:263`）：当引擎给出 `D` 且 guard 仍有效、顶牌仍是刚出的牌（含 `万能`/`万能+4` 等价）或顶牌未知时，直接抑制 `D`（`update` 返回 `(True, False)`，不锁回合、不生成假推荐）；一旦顶牌变为另一张牌则提前清除 guard，允许合法 D；超过 4.5s 兜底解除，避免永久阻止。
  - `kind in ("N","WAIT","")` 的可操作自回合帧不再占据 `last_turn_key`/不产生假推荐（避免历史审计里 f230/f261/f302 等 N 帧 `recommend=True` 假阳性）。
- `tools/run_uno_agent_waydroid.py:542` executor 执行 `P/UP/PC/UPC/DRAW_PLAY` 成功或超时且有点击后调用 `debouncer.note_play_completed(p_res)`（`f144` 超时也有两次手牌点击，因此同样进入尾段保护）。
- 离线回放（真实审计行 + tap mono 跨度 + 真实 0.3s 帧节奏）结果：

| 窗口 | 回放推荐（窗口内） | 假 D 是否归零 | 说明 |
|---|---|---|---|
| 212333 f115–125 | P f115（+同牌重复 P f116）、无 D | ✅ | 合法重复 P 非 D；旧 f122 假 D 消失 |
| 212333 f208–218 | UP f208、无 D | ✅ | 旧 f215 假 D 消失 |
| 212805 f36–48 | PC f36、无 D | ✅ | 旧 f45 假 D 消失 |
| 212805 f308–338 | P f308（+f309 重复 P）、**D f335** | ✅（f315 消失，f335 保留） | 顶牌由刚出 `绿Reverse` 变为 `绿0`，解除 guard，真无牌 D 正常执行 |
| 213018 f55–68 | PC f55、无 D | ✅ | 旧 f65 假 D 消失 |
| 213018 f80–93 | PC f80、无 D | ✅ | 旧 f90 假 D 消失 |
| 213018 f343–352 | **D f348** | ✅ 合法 D 保留 | top `红0`，flt0，hand3；tap 成功，f353 手牌变 4 证明抽牌生效 |

- 真实无牌 D 时效回归：无 guard 时，连续两帧约 0.3s 即触发 `D`（`test_guard_is_active_mechanism_and_true_d_fires_under_one_second`），满足 ~1s 内出牌/抽牌要求；关掉 guard 的对照回放会在 f122 复现假 D，证明 guard 是实际生效机制。

---

## 3. 任务 3：两段真正卡死的时间线解剖与根因修复

### 3.1 `212805 f209–265`（含 `f229–260` 红+2 等待卡死）

| 帧段 | 状态摘要 |
|---|---|
| f205–207 | 对手回合 `op=False` |
| f208–210 | 己方操作 `op=True hand=8 flt=2→3/5 top=黄禁止→黄9`；`f209` 发出 `P 黄7` 并完成两次手牌 tap；`f210` 仍在上一次状态（hand=8），`f211` 更新为 hand=7、top=黄7、op=False，证明出牌生效 |
| f211–228 | `hand=7`，先是 `op=False top=黄7`，f218 起 `top=红7`，f224–228 `animation` |
| **f229–260** | **`normal op=True hand=7 flt=3 top=红+2 eff=R plus2_stack_active=True`，`action_kind=N reason=plus2_auto_penalty_wait`，连续 32 帧** |
| f261–263 | `op=False`，f261 p2=True，f262/263 p2=False（tracker 因非己方帧开始结算） |
| f264–266 | `op=True top=红+2 p2=False`，`P tactical_next_threat_caution`，`f265` 出 `红4` 成功（hand 7→6，f267 top 红4） |

- 表现：从 f209 出牌完成（mono 547257.5703）到 f265 下一次出牌（547273.2672）间隔 **15.70s**；其中 f229–260 是己方明确可操作、手牌 7 张、3 张红牌上浮却零动作。旧 tracker 直到两个非操作帧（f261–263）才清掉 `plus2_stack_active`，属于规则状态机卡死，不是识别慢。
- 浮牌实证：`frame_000265_rec.png` 上三张红牌明显上浮（检测框 `cy≈600–611, h≈342–357`），其余四张未上浮（`cy≈719–736, h≈211–230`）；f265 事件手牌 `['红1','红4','红4','黄1','绿Reverse','蓝9','蓝禁止']`（上浮红牌标签在红4/红7间有识别抖动，但均明确非 +2、非万能）。官方上浮真值已经说明 `红+2` 惩罚已在本回合前结算，当前是正常可出牌回合。
- 修复：`track_a_v3/pipeline_v3.py:310` 新增 `resolve_plus2_by_float_truth()`，在 `predict_rgb`（`pipeline_v3.py:1277`）调用：仅当 `plus2_active=True` 且顶牌是 draw2、`gate_operable=True`、`scene∈{normal,plus2_stack,uno_two_cards}`、`floated_count>0`、手牌槽 `>=4`、所有上浮标签已知且**没有任何 +2 或 万能/WILD** 时，将 `plus2_stack_active` 置 False 并打 `plus2_resolved_by_float_truth` 标志。Gold g19 的 3 张手牌/含万能上浮场景被 `>=4` 与禁 wild 双重保护保持严格等待（`test_g19_plus2_stack_stays_strict_with_three_cards_or_floated_wild`）。
- 修复后：f229–260 状态首帧即可解析为已结算 +2，引擎在正常可操作帧直接评估手牌并输出红色上浮牌 `P`（单测用 f265 事件手牌得到 `P 红4, reason=plus2_resolved_normal`），不再等 12s 直到 tracker 被非操作帧冲刷。

### 3.2 `213018 f140–360`（f144–348 58 秒失声至托管）

| 帧段 | scene / gate | hand / top / flt | 动作/原因 | 说明 |
|---|---|---|---|---|
| f140–144 | normal `op=True` | hand4 top 万能+4 flt1 | `f143–144 PC tactical_midgame` | f144 出万能+4（手牌点击成功），选色超时 |
| f144 | timeout | — | `popup_timeout:color_select` | `timeout.png` 立方体选色器，3.2s 轮询未识别；无颜色 tap |
| f145–169 | animation `op=False` | hand3 top unknown flt0 | N not_self | 手牌 4→3；过渡/动画约 25 帧 |
| f170–189 | animation / normal | hand3 | f174–184: `op=True flt0 top=万能+4 reason=plus4_effect_zero_floated_wait`（N，不锁/无动作） | **安全等待**：+4 效果/跳过回合暂态零浮牌不能出 D；其余为动画/非操作 |
| f190–259 | normal/animation `op=False` | hand3 flt0 | N not_self_turn | 对手回合与动画，共 70 帧 |
| **f260–302** | **normal `op=True`（37/43 帧）** | **hand=3 flt=3 top=黄7(42)/黄0(1) eff=Y** | **N `hand_card_unparsed:unknown`** | **真卡死段：43 帧（约 12–15s）**；1 张 unknown 标签让整手牌拒绝决策；旧审计有 2 个 N 帧 `recommend=True` 但无法执行 |
| f303–305 | normal `op=False` | hand 3→2→0→1 top 黄7/黄8 flt0 | N not_self | 游戏托管/系统自动出牌（非己方执行），手牌被系统打空又进牌 |
| f306–342 | animation/normal `op=False` | hand 1/0 flt0 | N not_self | 对手/动画过渡 |
| f343–347 | normal | hand3 top 红+2→红0 flt0 | D 引擎出但未稳/或 opFalse | top 红+2 后出现红0，目标为可抽牌回合 |
| f348 | normal `op=True` | hand3 top 红0 flt0 | **D `no_legal_play_draw`，执行 ok** | 合法抽牌：tap 成功；f349 cooldown；f353 手牌变 4 证明抽到牌 |
| f349–360 | normal/animation | hand4 | N | 回到循环 |

- 时长核对：`f144` tap mono `547374.7808` → `f348` tap mono `547432.6934` = **57.91s**，帧差 204（f144→f348 无任何己方动作），与“58 秒/204 帧失声进托管”一致；期间 executor 仅 1 次 `popup_timeout:color_select`（f144），无 suspended/fuse/retry，guard 无污染锁。
- 根因两处：
  1. f144 卡死是任务 1 的立方体选色器识别缺失（已修）。
  2. f260–302 卡死是引擎对“部分未知手牌”过度保守：旧代码只要 `bad` 非空就返回 `N hand_card_unparsed`，即使 3 张浮牌真值存在且至少已识别出合法可出的黄牌。
- 修复：`uno_engine/engine.py:1022-1050` 新增部分未知浮牌处理：当浮牌真值存在、`any_raw_floated=True` 且至少有一张已解析手牌时，不再整手拒绝；`total_hand_count = len(known)+len(bad)`，仅从已解析牌中找合法牌并正常出牌，打 `partial_hand_unparsed` 标志；若已解析牌中没有合法牌但仍有上浮未知牌，则返回 `N hand_card_unparsed_partial_floated` 安全等待（不乱出 D）。无浮牌真值时仍保持原 `N hand_card_unparsed` 保守语义。
- 修复后：用 f260–302 状态（top 黄7 effY，黄3/黄6 已识别且上浮、1 张 unknown 上浮）调用 `decide` 得 `P 黄3`（`partial_hand_unparsed=['unknown']`），不会进入 `hand_card_unparsed:unknown` 死锁；f174–184 顶万能+4 零浮牌仍准确 `N plus4_effect_zero_floated_wait`（不误出 D）；f348 合法 D 保留。

---

## 4. 任务 4：队友计数与颜色 feed 核验

| 帧 / 事件 | 审计 `teammate_count` / 检测框数 | 相邻框最大 IoU | NMS 后 | 结论 |
|---|---:|---:|---:|---|
| `213018 f55` | 7 | 0.063 | 7 | 正常 7 张 |
| `213018 f80` | 7 | 0.050 | 7 | 正常 7 张 |
| `213018 f144`（事件原始框） | 12 | **0.508**（框 836 w23 vs 842 w28 IoU 0.492；框 977 w38 vs 992 w30 IoU 0.508） | **10** | 旧 12 含 2 个重复/桥接框，且该触发帧检测本身漏了最左 793；去重后 10，不再虚增队友颜色权重 |
| `213018 f144`（`timeout.png` 干净重检） | **11**（含最左框 793） | <0.45 | **11** | 真实队友手牌约 11 张；修复后无重复框 |
| `213018 f348` | 15 | 0.169 | 15 | 真实密集扇形（框间距 18–19px），非重复 |
| `213018 f366` | 14 | 0.162 | 14 | 真实 |
| `213018 f420` | 18 | 0.189 | 18 | 真实密集扇形（框间距 14–16px），非重复 |
| Gold `g42` | 8 | — | 8 | 冻结基准保持 8/8 |

- 修复：`track_a_v3/pipeline_v3.py:584` 新增 `_dedupe_teammate_boxes(items)`：按 YOLO score 降序做 NMS，IoU 阈值 0.45；`_classify_teammate_hand` 传入 `(box, score)` 并输出按 x 排序结果。真实 18 张紧密扇形最大 IoU 仅 0.189，不会被误删；f144 两个重复检测（~0.5 IoU）被去除。
- 颜色 feed 影响：旧 f144 12 个框含重复 `R`/`G` 标签导致队友颜色频次被重复计数；NMS 去重 + `_tactical_context` 单一来源修复后，队友颜色计数用于选色时不再被重复框或三重拼接扭曲；f55/f80/f144 的选色均由“队友主色（B/G）”回退 bug 改为己方 Y3 多数色。

---

## 5. 修改清单与验证

### 5.1 代码修改

| 文件 | 修改 |
|---|---|
| `vision_gate/gate.py` | `GateConfig` 立方体候选边界（:114）；`_color_select_wheel_shape` 增 `cube_ok`（:403）；新增 `is_cube_color_selector_candidate`（:617）；`analyze_rgb` 输出 `cube_color_select_candidate`（:653），场景语义不变 |
| `runtime/waydroid_executor.py` | `_poll_for_popup` 内联轮询识别己方立方体选色候选（:497–508） |
| `track_a_v3/pipeline_v3.py` | `arm_color_select_expectation`（:447）+ 上下文门控 cube 提升（:987/1339）；`resolve_plus2_by_float_truth`（:310/1277）；`_dedupe_teammate_boxes`（:584） |
| `uno_engine/engine.py` | `_tactical_context` 单源队友颜色（:111）；`_tactical_color_choice` 己方多数色回退（:182）；队友花色齐 wild 惩罚（:482–485）；部分未知浮牌可出牌（:1022–1050） |
| `tools/shadow_mode_waydroid.py` | 可注入 clock；`post_play_draw_guard_ms=4500`（:64）；`note_play_completed`（:247）；`_post_play_draw_guard_blocks`（:263）；N/WAIT 不锁回合 |
| `tools/run_uno_agent_waydroid.py` | 执行后 `note_play_completed`（:542）；PC/UPC timeout 后 `arm_color_select_expectation`（:544） |
| `tests/test_phase5_diag_213018.py` | 新增 20 项基于真实 run 审计数据的回归测试 |

### 5.2 测试、评测与性能验证

- 定向回归：`venv/bin/python -m pytest -q tests/test_phase5_diag_213018.py` → **20 passed in 5.45s**
- 全仓测试：`venv/bin/python -m pytest -q tests` → **288 passed in 39.84s**
- 官方离线评测：新目录 `runs/track_a_v31_eval_20261219_phase5_fixes/`，对照基线 `runs/track_a_v31_eval_20261219_after_real_fixes/summary.json`：

| 指标 | 基线 | 本轮 | 变化 |
|---|---:|---:|---|
| Gold-43 protocol compliance | 1.0 (43/43) | 1.0 (43/43) | 0 |
| Gold-43 effective_color | 1.0 (41/41) | 1.0 (41/41) | 0 |
| Gold-43 top_card strict | 0.6944 (25/36) | 0.6944 (25/36) | 0 |
| Gold-43 action type | 0.9722 | 0.9722 | 0 |
| Gold-43 key hand exact | 0.775 (31/40) | 0.775 (31/40) | 0 |
| Gold-43 hand_count | 0.9756 (40/41) | 0.9756 (40/41) | 0 |
| Gold-43 ui_state | 0.7907 (34/43) | 0.7907 (34/43) | 0 |
| r02 hand_count | 0.9907 (106/107) | 0.9907 (106/107) | 0 |
| r02 wide (DS>=7) hand_count | 0.9756 (40/41) | 0.9756 (40/41) | 0 |
| r02 aligned key hand | 0.920 (69/75) | 0.920 (69/75) | 0 |
| r02 aligned key wide | 0.900 (18/20) | 0.900 (18/20) | 0 |
| r02 top vs fused silver | 0.747 (62/83) | 0.747 (62/83) | 0 |
| r02 top vs DS raw silver | 0.7857 (55/70) | 0.7857 (55/70) | 0 |
| r02 scene vs gate fused | 0.9252 (99/107) | 0.9252 (99/107) | 0 |
| r02 effective_color vs gate fused | 0.9439 (101/107) | 0.9439 (101/107) | 0 |

> 自动化逐字段比较 summary：除 wall latency（系统调度波动）外所有语义/准确率字段完全一致；`cap119/120`、`cap312/313` 等立方体帧的离线 scene/action 语义保持不变（上下文门控仅在运行期己方 PC/UPC 超时 arm 后提升）。

- 100 次预热压测（Route B，r02 真实帧，`latency_vram_benchmark_routeB.json`）：
  - compute P50/P95/P99 = **62.8 / 74.2 / 77.7 ms**，max 78.3ms → **P95 < 100ms：True**
  - VRAM allocated 48.86MB / max_allocated 63.57MB / reserved **98.0MB** → **< 200MB：True**
  - stage P95：hand_strip_yolo 11.7ms，top_card_cls 7.9ms，hand_slot_cls 8.2ms（全部在预算内）
- 冻结文件校验：`sha256sum data/annotations/annotations.jsonl` 前后均为 `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`；评测 `metadata.gold_sha_before == gold_sha_after == 90109a...2e3`，`gold_unchanged=true`。
- 红线遵守：未改冻结 Gold-43 标注、原始 43 张截图、协议 v1.50、历史 `runs/` 与既有报告；本轮未启动游戏、未发送真机 `adb input tap`、未调用外部付费 API。仅新增本诊断目录、新评测目录与测试/代码补丁。
