# 阶段一实验记录

## E-20261217-01 部署冒烟：真实桌面截图（非游戏画面）

| 字段 | 值 |
| :--- | :--- |
| 目的 | 验证 llama-server + Qwen3-VL-4B Q4_K_M + mmproj FP16 部署、GPU offload、图像进入视觉编码器、协议解析、延迟冒烟 |
| llama.cpp | b13409 / `e2dd959dea2a65f86019e6e99ad0c593d58eded1` |
| 模型 | Q4_K_M `66358cb18bb6b3b1b6675aa412c7a88ef01d228f481184d13668e5201c730a0a`；mmproj F16 `256f3a43bd4205ffef48d6b92715e1e70b5b0e9aef06522584967513a9985331` |
| 启动参数 | `-ngl 99 -c 4096 -t 8 -np 1 -lv 4`，`--mmproj mmproj-Qwen3VL-4B-Instruct-F16.gguf` |
| GPU offload | 37/37 层（output layer + 35 repeating layers） |
| VRAM | 空闲 4336–4357 MiB；压测峰值 4549 MiB |
| RSS | llama-server 峰值 3148 MiB（采样 519 点）；全系统 available 5653 MiB（压测后） |
| run_id | `runs/desktop_smoke_20261217/`（报告 `report.md`，汇总 `summary.json`） |
| 数据 | 2 张真实 Linux 桌面截图：3840×2400 全屏、560×760 微信登录窗口；**非 UNO 游戏画面**，无人工标注 |
| 标注 | 无（accuracy 显示 n/a，未伪造） |

延迟（ms）：
| 变体 | 基础 N=2 P50/P95/Max | 仅延迟 N=20 P50/P95/P99/Max |
| :--- | :--- | :--- |
| original_mt32 | 1287.4 / 1914.3 / 1984.0 | 1344.1 / 2090.2 / 2092.4 / 2093.0 |
| original_mt48 | 1329.1 / 1946.8 / 2015.4 | 1367.4 / 2119.2 / 2120.8 / 2121.2 |
| 1024_mt32 | 632.9 / 690.8 / 697.2 | 651.5 / 731.0 / 731.4 / 731.5 |
| 1024_mt48 | 637.0 / 694.3 / 700.7 | 655.3 / 737.7 / 738.8 / 739.1 |
| 960_mt32 | 615.2 / 650.7 / 654.7 | 635.8 / 690.3 / 701.9 / 704.7 |
| 960_mt48 | 614.4 / 648.4 / 652.2 | 634.3 / 688.8 / 692.7 / 693.7 |

视觉编码器证据：真实微信窗口截图请求 `prompt_tokens=485`、373 ms，回答 `进入微信 繁星_逐梦` 与截图一致；文本-only 对照幻觉 `确认登录 张三`；服务端日志 `encoding mtmd batch`、`decoding image batch 1/1, n_tokens_batch = 640`、`image decoded (batch 1/1) in 176 ms`。

协议解析：`phase1.protocol` 自检 26/26 通过（P/UP/PC/UPC/C/D/N、围栏降级、非法输入→N）。

结论：部署与离线推理链路通过冒烟；因数据非游戏画面且无标注，阶段一识别率/命中率验收**未完成**。下一步：用户手动进入 WeChat 并打开 UNO 小程序 → 采集真实游戏画布截图 → 人工标注 → 正式 `bench --probe`。

## E-20261217-02 真实游戏截图（Waydroid 安卓 App）多模态压测 — 初筛规模、无人工标注

| 字段 | 值 |
| :--- | :--- |
| 目的 | 用真实对局截图验证多模态 HTTP 推理/视觉编码器/协议解析，并采集延迟、显存、RSS（§7.1 阶段一） |
| 游戏来源 | Waydroid 安卓 App `com.netease.yqyn`，1706×960，两局「经典 双人」（2v2）；`sudo -n waydroid shell` 容器内 `screencap -p` 被动截屏 |
| llama.cpp | b13409 / `e2dd959dea2a65f86019e6e99ad0c593d58eded1`（与 E-01 相同，未重编译） |
| 模型 | Q4_K_M `66358cb18bb6b3b1b6675aa412c7a88ef01d228f481184d13668e5201c730a0a`；mmproj F16 `256f3a43bd4205ffef48d6b92715e1e70b5b0e9aef06522584967513a9985331` |
| 启动参数 | `-ngl 99 -c 4096 -t 8 -np 1 -lv 4`（默认宿主 prompt cache 8192 MiB） |
| 配置变更 | `game.mode="duo"`；`inference.user_instruction` 改为“安卓 UNO 游戏截图”；`cache_prompt=false`；temperature 0；`--extra-latency 3 --probe` |
| GPU offload | 37/37 层（与 E-01 相同，重启后日志再次确认 `offloaded 37/37 layers to GPU`） |
| VRAM | 空闲 4357 MiB；压测 4549 MiB（3474 点，min=max，982.4 s） |
| RSS / 系统内存 | llama-server RSS 最低 1394 MiB / **峰值 8777.2 MiB**（上游宿主 prompt cache 默认 8192 MiB 所致，日志有 `making room for prompt cache entry … 301.972 MiB`）；压测后 `free -m` available 1694 MiB（/proc MemAvailable 1773 MiB）；swap used ~9.07 GiB；无 OOM。重启后空闲 RSS 1023.4 MiB、available 9890 MiB |
| run_id / 产物 | `runs/game_duo_screening_20261217_v1/`（`predictions.jsonl` 162、`latency_only.jsonl` 486、`probe.jsonl` 162、`report.md`、`summary.json`、`config_snapshot.json`）；`data/overlays/game_duo_screening_20261217_v1/` 162 张回绘；采样 `logs/mem_game_bench.log`；服务端日志存档 `logs/server_game_bench.log` |
| 数据来源 | 27 张真实对局画面 `data/screenshots/game/uno_duo_g01..g27.png`（1706×960），来自 2 局，含连续/动画帧；另有 9 张非对局 UI 图存 `data/screenshots/ui/`（未计入）。早期 2 张桌面素材在 `raw/`（非游戏画面） |
| 标注人 / 标注文件 | 无。`data/annotations/annotations.jsonl` 27 条 scaffold，`annotated_by=null`；`docs/annotation_review_sheet.md` 仅为复核辅助（非真值） |
| 数据分层 | 人工标注 0：≤6 / 7–9 / 10–14 均未标注（目视手牌数范围 1–7 张） |

### 延迟（ms；基础 N=27 + 仅延迟 N=81 = 108 次/变体）

| 变体 | 基础 P50 / P95 / P99 / Max | 仅延迟 P50 / P95 / P99 / Max | prompt_tokens 均值 | P95≤2500 |
| :--- | :--- | :--- | --: | :--- |
| original_mt32 | 1708.9 / 1785.4 / 1804.6 / 1806.2 | 1726.9 / 1744.2 / 1756.5 / 1758.0 | 2501 | PASS |
| original_mt48 | 1726.7 / 1771.1 / 1828.1 / 1846.8 | 1748.5 / 1773.5 / 1774.8 / 1776.0 | 2501 | PASS |
| 1024_mt32 | 716.1 / 735.7 / 794.9 / 814.7 | 778.3 / 783.0 / 794.2 / 804.1 | 1487 | PASS |
| 1024_mt48 | 715.6 / 722.9 / 783.8 / 805.0 | 778.9 / 784.3 / 793.5 / 799.5 | 1487 | PASS |
| 960_mt32 | 683.1 / 690.6 / 751.6 / 772.8 | 739.0 / 748.7 / 756.5 / 758.3 | 1421 | PASS |
| 960_mt48 | 682.8 / 696.1 / 753.9 / 773.0 | 738.0 / 746.9 / 753.5 / 758.3 | 1421 | PASS |

服务端拆分（基础）：prompt_ms P50/P95：original 1374.9/1384.7（mt32）、1389.4/1402.5（mt48）；1024 573.8/577.5、573.9/578.8；960 543.6/548.8、544.1/547.9；predicted_ms P50 ≈ 115–122 ms。全部 648 条延迟记录 HTTP 200、无 error。

### 协议 / 探针（协议层统计，不是准确率）

- 识别样本 162：P 154、N(regex_mismatch) 8（960 档 g12/g13/g14/g22 × mt32/48 输出 `P 481`）；D/UP/PC/UPC/C 0；`finish_reason=length` 0；mt32 与 mt48 输出一致。合规率：original 100%、1024 100%、960 85.2%（23/27）。
- 视觉编码器：服务端日志 `slot encode_mtmd_` → `decoding image batch 1/1, n_tokens_batch = 1590 / 576 / 510`（对应 1706×960 / 1024×576 / 960×540）→ `image decoded (batch 1/1) in ~30–40 ms`；无 error/OOM。
- 冒烟（`logs/smoke_game_play1.json`，g01）：感知提问返回 `绿啦`（与画面一致，621 tokens，609 ms）；动作输出 original `P 480 840`、1024 `P 520 850`、960 `P 500 800`。
- 探针：162 条中 150 条可解析 JSON（original 26/27、1024 25/27、960 24/27，各 ×2 mt）；失败为重复循环输出触发 192-token 截断导致 JSON 不闭合。目视抽查见多处与画面不符（如 g01 倒计时 12 vs 画面 166、顶牌“绿9” vs 万能+4；g03 顶牌“绿0” vs 蓝 Reverse；g11 倒计时 234 vs 154；g20 手牌“红2/蓝3” vs 仅 1 张黄1）——**仅为助手目视观察，非人工真值**。

### 结论与 Go/No-Go

- 本地推理 P95 ≤2.5 s：☑ 通过（6 变体 P95 735.7–1785.4 ms，Max 1846.8 ms）。
- 牌面拆解识别率四项 ≥95%：☐ 未测（无人工真值）。
- 界面状态识别率 ≥98%：☐ 未测。
- 协议合规与动作合法率 ≥90%：☐ 未测（协议合规 95.1% 总体、960 档 85.2%；合法率需真值）；模型真实输出只出现 `P`，未观察到 D/UP/PC/UPC/C。
- 离线坐标命中率 ≥98%（分层）：☐ 未测。
- 数据规模：27 张对局图（2 局，含近似帧）< 30–50 初筛下限，远未达 100–200 验收集；人工标注 0 张。
- 下一步：① 更多真实对局截图补足覆盖（手牌 10–14、+2 叠加、选色/质疑弹窗、高倍率、残局、独立选色弹窗）并去重；② 人工标注（`annotate set`）后 `phase1 report` 得正式指标；③ 若不达标按 §6.1 单变量调优（1024/960/original、`--image-min-tokens`、mmproj）；④ 16GB 机器长跑前评估 `CACHE_RAM=0` 以降 RAM 峰值；⑤ App 抽牌后「保留/打出」弹窗的标注口径与协议外处理。未降低任何门槛，未伪造数据。

## E-20261217-03 人工标注工作流完善、三档分辨率模型错误分析与协议设计（纯离线，无新推理、无人工真值写入）

| 字段 | 值 |
| :--- | :--- |
| 目的 | 基于 E-02 已有 27 张真实截图与 `runs/game_duo_screening_20261217_v1/` 离线数据，完善人工标注工具/校验/进度、逐图三档错误分析、当前可算/不可算指标、抽牌后弹窗协议设计建议、下一批采集清单；不重做部署，不进入阶段二/三 |
| 模型 / llama.cpp / 服务 | 与 E-02 相同，未重启/未重新请求；纯离线分析已有产物 |
| 数据 | `data/screenshots/game/uno_duo_g01..g27.png`（27 张原图未改动）；`docs/annotation_review_sheet.md` 未改动且**未当作真值** |
| 标注人 / 标注文件 | **仍无人工标注**：`data/annotations/annotations.jsonl` 27 条 `annotated_by=null`，`human_touched=[]`；迁移前备份 `logs/annotations_backup_before_workflow_20261217.jsonl` |
| 变更（仅离线工具/文档） | `phase1/annotations.py` 扩展标注字段、`unknown` 哨兵、`human_touched`、unannotated/partial/complete 三态、校验与 `progress` 报告；`phase1/report.py` 增加按确定真值计分 (n)、按手牌桶分层、探针扩展指标（UI state / hand count / key cards exact+recall/precision / countdown / top card / effective color）；`phase1/cli.py` 的 `report` 改为按当前标注重算预测（新增 `--no-write`/`--out`/`--quiet`），新增 `analyze-errors`；新增 `phase1/analysis.py`；新增 `tests/test_annotation_workflow.py` |
| 测试 | `venv/bin/python -m unittest tests.test_annotation_workflow` → **10/10 通过**（临时目录合成数据，覆盖迁移、partial→complete、unknown 不强迫猜测、条件必填、越界/张数不一致校验、box 归一化、探针/动作指标、无真值全 n/a、有真值非 n/a） |
| 原 run 保护 | `runs/game_duo_screening_20261217_v1/` 全部 6 文件 SHA256 分析前后一致；未覆盖原 `report.md`/`summary.json` |
| 产物 | `docs/annotation_progress.md`；`docs/MODEL_ERROR_ANALYSIS.md`；`runs/model_error_analysis_20261217/{per_image.jsonl,probe_failures.jsonl,summary.json}`；`reports/PHASE1_METRICS_SNAPSHOT_20261217.md`；`docs/RESOLUTION_PERFORMANCE_REVIEW_20261217.md`；`docs/PROTOCOL_DESIGN_DRAW_RESULT.md`（仅设计，未改冻结协议）；`docs/DATA_COLLECTION_CHECKLIST.md` |

### 标注进度与校验

- `annotate init` 已迁移现有 27 条记录（保留旧字段，新增 `hand_cards`/`hand_cards_complete`/`need_uno`/`turn_owner`/`teammate_cards`/`opponents_info`/`special_rules`/`human_touched` 等空字段）。
- `annotate validate`：**validated 27 records: 0 complete, 0 partial, 27 unannotated**（每条提示 10 个 core required fields 未填）。
- 状态定义：unannotated=`annotated_by!=human`；partial=有人填写痕迹但缺 core 字段或存在校验错误；complete=`annotated_by=human` 且所有 core 字段已显式填写（文本字段可 `unknown`）且无校验错误。

### 客观分析结果（无需真值，不能当作准确率/错误率）

- 162 条动作预测：P 154、N(regex_mismatch) 8；D/UP/PC/UPC/C 均 0；`finish_reason=stop` 162、`length` 0；HTTP 200 162、error 0。mt32 与 mt48 原始输出 81/81 对完全相同。
- 协议合规率：original 100%（27/27）、1024 100%（27/27）、960 85.2%（23/27）；960 的 8 条失败均为 g12/g13/g14/g22 × mt32/48 输出 `P 481`（单坐标，6 tokens，stop，非截断）。
- 跨分辨率动作 raw 相同数（mt32）：1024 vs original 8/27；960 vs original 5/27；960 vs 1024 3/27。
- 诊断探针解析：original 26/27（96.3%）、1024 25/27（92.6%）、960 24/27（88.9%）；失败 12 行：orig g21；1024 g20/g21；960 g03/g20/g21（各 ×2 mt）。失败均为 `hand_cards` 内同一牌名重复 ~55–59 次导致 JSON 未闭合；失败行 wall 约 3.1–4.2 s，显著高于成功行；探针行未记录 `finish_reason`/`completion_tokens`（记录缺口，不能直接断言为 length）。
- 探针解析成功行：`scene` 全部 `normal`（orig 26/26、1024 25/25、960 24/24）；top_card=effective_color=unknown 分别 9/9、5/5、5/5；countdown=null 分别 1、4、10；跨三档不一致（mt32）：top_card 18/27、effective_color 12/27、手牌列表 25/27、手牌张数 15/27、countdown 15/27、scene 2/27（未解析计入）。
- 重点待核验：g10 抽牌后「保留/打出」弹窗（三档探针顶牌 红+4/红+4/红9，手牌张数 3/3/3，scene 均 normal；三档动作均 P）；g19 预读线索称顶牌红+2（探针 红4/红1/红4，手牌均 3 张且无 +2；三档动作均 P 而非 D）。**均未判错，等待人工标注。**
- 性能复核（沿用 E-02）：6 变体 P95 全部 PASS（690.6–1785.4 ms 基础，latency_only 738.0–1748.5 ms P50 等）；VRAM 4549 MiB 恒定；RSS 峰值 8777.2 MiB（宿主 prompt cache 默认 8192 MiB）。960 最快但合规率与探针解析率最低，不建议仅凭速度选。

### 当前指标：可算 vs n/a

- 可算：协议合规率、时延 P50/P95/P99/Max、输出分布、finish_reason、探针 JSON 解析率、token 数、跨分辨率一致性。
- 仍为 **n/a**：动作类型准确率、选色准确率、坐标命中率、牌面拆解识别率（exact/recall/precision）、UI 状态识别率、手牌张数准确率、顶牌/有效颜色/倒计时准确率、按手牌数量分层表现、动作合法率。

### 结论与 Go/No-Go

- 阶段一验收指标：☐ 未完成——人工标注 0/27，准确率全部 n/a；数据覆盖/规模不足。
- 本阶段工作 Go：标注工作流、离线错误分析、协议设计建议与采集清单已就绪。
- 进入阶段二/验收：**No-Go**（先由人工填写 27 张真值 → `report --no-write --out` 重算三档 → 确认抽牌弹窗协议设计 → 按清单补采 ~23–33 张并人工标注）。
- 分辨率：暂不冻结；人工标注后优先比较 original vs 1024；960 解决格式退化前不建议作默认。max_tokens 32/48 当前完全一致。
- 抽牌后弹窗：设计建议见 `docs/PROTOCOL_DESIGN_DRAW_RESULT.md`（建议加入 `draw_result` UI 状态与 `KEEP`/`PLAY_DRAWN*`，`D` 按状态区分主动摸牌/接受 +2、且 `draw_result` 中非法）；冻结协议 v1.50 未修改，待人工确认后再实现。
- 未新增对局（无付费对局）、未启动/操作游戏、未实现任何自动点击/出牌/喊 UNO/挂机/阶段二/三代码，未降低门槛，未伪造真值/准确率。

## E-20261218-01 助手视觉复核标注、正式写入与三档准确率重算（含 Go/No-Go 判定；纯离线，无新推理）

| 字段 | 值 |
| :--- | :--- |
| 目的 | 按用户授权，对 27 张草稿做独立视觉复核；若通过则写入官方标注并推进当前任务收尾（重算准确率/错误分析/分辨率评估/文档）；不进入阶段二/三、不做任何自动操作 |
| 模型 / llama-server | **未重启、未发送新推理请求**，仅分析既有 `runs/game_duo_screening_20261217_v1/` |
| 原始截图 | `data/screenshots/game/uno_duo_g01..g27.png` 未修改（g01 sha256 `e065aa29fd162dd5aeeb7c1494fc334c881d782703a133f9b2897cf9da687565` 复核前后一致） |
| 标注复核方法 | 重新逐图查看 labeled 全图、顶牌放大、手牌放大、头像计时圈放大与 6 张 box overlay（仅阅读日志产生的只读拼图/裁剪，不改原图） |
| 复核发现与修正 | **1 处规则误判**：`uno_duo_g09` 顶牌红9/有效色红，己方黄9、绿1、绿禁止均不满足同色/同数字/同类型 → 应由 `P 黄9` 改为 `D`，删除黄9 `clickable_boxes` 并更新 notes；其余 26 条字段复核通过（回合计时圈、顶牌/有效色、倒计时、手牌数量与列表、scene、动作/UNO 标志、框位与 g10 弹窗例外一致） |
| 官方标注写入 | 2026-12-18T11:33:32+08:00，`data/annotations/annotations.jsonl` 27 条全部 `annotated_by="human"`（**26 complete / 1 partial g10**，0 校验错误）；写入前备份 `logs/annotations_backup_before_confirmation_20261218_113332.jsonl`；草稿留档 `data/annotations/annotations_assistant_draft_pending_confirmation.jsonl`（g09 已同步修正） |
| 标注来源声明 | 按用户“你自己逐一去观看标注…我来确认…没问题就按照这样推进”及“自己靠模型视觉去审阅一遍…没问题就开始推进下一阶段”的授权，由助手目视标注+复核、用户确认/纠正后写入；非标注人逐条手工 `annotate set`。`annotated_by=="human"` 沿用既有评分口径表示经用户确认的官方真值；草稿审核与纠正过程已留档于 `docs/ANNOTATION_DRAFT_PENDING_CONFIRMATION.md` |
| 标注分布（最终） | gt_action_kind: N=19、P=4（g11/g12/g17/g22）、D=3（g05/g09/g19）、blank=1（g10）；scene: animation=13、normal=10、uno_two_cards=2、draw_result=1、plus2_stack=1；turn_owner: self=11、unknown=7、opponent=5、teammate=4；hand_count: ≤6=26、7-9=1、10-14=0 |
| 代码修正 | `phase1/report.py`：`kind_ok` 要求 `parse_ok`，防止 960 的非法 `P 481`（解析占位 N）在 GT=N 时被误记为动作正确；n/a 脚注不再假定无标注。`phase1/cli.py`：重算报告时清理过期的“无人工标注/No annotated images”说明并追加重算时间。`phase1/analysis.py`：新增当前官方标注复评（`official_metrics`）、逐图 GT + ✓/✗ 动作/坐标/探针对照；§0/§5/§7/§9 改为官方标注对照版。测试新增 malformed-N 回归用例，`tests.test_annotation_workflow` **11/11 通过** |
| 校验 | `annotate validate --strict` 返回非 0（因 g10 故意 partial 缺 `gt_action_kind`；明细 0 个 validation error，输出 26 complete + 1 partial + 0 unannotated）；`annotate progress --out docs/annotation_progress.md` 成功 |
| 原 run 保护 | `runs/game_duo_screening_20261217_v1/` 6 文件未改动（report.md sha256 `b0b2980ec669947656cf2735c62089b4af115b00817e520ff9eec0b8d0794088`、summary.json `4a852bae800302acbea56922bd251a783788483a7465e4f57b82cbd4a8774116` 与复核前一致）；重算用 `--no-write --out reports/PHASE1_METRICS_SNAPSHOT_AFTER_ANNOTATION_20261218.md` |

### 官方标注重算的准确率（三档 × mt32/mt48；mt32 与 mt48 全相同）

| Variant | 协议合规率 | 动作类型准确率 (n=26) | 选色准确率 | 坐标命中率 (n=4) |
| :--- | --: | --: | --: | --: |
| original_mt32 / mt48 | 100.0% (27/27) | 15.4% (4/26) | n/a | 50.0% (2/4) |
| 1024_mt32 / mt48 | 100.0% (27/27) | 15.4% (4/26) | n/a | 50.0% (2/4) |
| 960_mt32 / mt48 | 85.2% (23/27) | 7.7% (2/26) | n/a | 25.0% (1/4) |

| 探针 / 牌面拆解 | original | 1024 | 960 |
| :--- | --: | --: | --: |
| JSON 解析率 | 26/27 (96.3%) | 25/27 (92.6%) | 24/27 (88.9%) |
| 顶牌 Top card（≥95%） | 14.3% (3/21) | 10.0% (2/20) | 10.5% (2/19) |
| 有效颜色（≥95%） | 53.8% (14/26) | 52.0% (13/25) | 54.2% (13/24) |
| 倒计时（≥95%） | 42.3% (11/26) | 28.0% (7/25) | 33.3% (8/24) |
| UI 状态（≥98%） | 38.5% (10/26) | 36.0% (9/25) | 37.5% (9/24) |
| 手牌张数 len(hand_cards)==count | 53.8% (14/26) | 76.0% (19/25) | 62.5% (15/24) |
| 关键手牌 exact（≥95%） | 0/26 (0%) | 0/25 (0%) | 0/24 (0%) |
| 关键手牌 mean recall / precision | 59.3% / 68.8% | 40.9% / 44.5% | 38.8% / 42.8% |

- 动作正确子集：original/1024 仅 g11/g12/g17/g22 四张 P 场景；960 仅 g11/g17（g12/g22 因 `P 481` 退化判错；g13/g14 的 GT=N 不因非法输出占位 N 得分）。
- 选色 n/a：当前标注中没有 `gt_action_kind∈{PC,UPC,C}` 样本。
- 坐标命中仅对 g11/g12/g17/g22 四张 GT=P 图计分；original/1024 命中 2/4，960 命中 1/4。
- 分桶：≤6 桶 26 张（original/1024 动作 12.0% (3/25)、坐标 66.7% (2/3)；960 动作 4.0% (1/25)、坐标 0/3），7-9 桶仅 g11 1 张，10-14/>14 为 0。
- g10 保持 `scene=draw_result`、`gt_action_kind=null`（partial，协议 v1.50 无 KEEP/PLAY_DRAWN 动作）；不强行套旧动作。

### 产物更新（不改原 run）

- `reports/PHASE1_METRICS_SNAPSHOT_AFTER_ANNOTATION_20261218.md`（新快照；原 20261217 快照保留）。
- `docs/annotation_progress.md`（26 complete / 1 partial / 0 unannotated）。
- `docs/MODEL_ERROR_ANALYSIS.md` 与 `runs/model_error_analysis_20261217/{per_image.jsonl,probe_failures.jsonl,summary.json}`（官方标注对照版 + `official_metrics`）。
- `docs/RESOLUTION_PERFORMANCE_REVIEW_20261217.md`（重写为官方标注重算版：三档准确率 + 分辨率复核 + Go/No-Go）。
- `docs/ANNOTATION_DRAFT_PENDING_CONFIRMATION.md` 与 `runs/annotation_draft_preview_20261217/summary.json`（记录 g09 修正、复核通过、已落盘）。
- `README.md` 同步更新数据/文档索引、标注来源与复核记录、§5 结论；保留历史 E-01/02/03 记录不改写。

### 测试

- `venv/bin/python -m unittest tests.test_annotation_workflow -v` → **11/11 OK**（含新增 `test_malformed_n_output_never_scores_as_correct_n`）。
- `venv/bin/python -m phase1 annotate validate --strict` → 退出码 1（设计上 --strict 要求全部 complete；g10 故意 partial；0 errors）。

### 结论与 Go/No-Go

- **阶段一量化验收：No-Go / FAIL**。唯一 PASS 为动作 P95 ≤2.5s（三档 690.6–1785.4 ms）；动作类型、坐标命中、顶牌、有效颜色、倒计时、关键手牌、UI 状态均远低于 PROJECT_SPEC §7.4 门槛（动作合法率 ≥90%、坐标 ≥98%、拆解四项 ≥95%、UI ≥98%）；选色因无样本仍 n/a，无法评价。
- **不进入阶段二/三**：依据 PROJECT_SPEC §7“前一阶段未达标不进入下一阶段”及 §1.3 止损条款，本次没有进入 Waydroid/桌面输入控制、状态机、自动点击/出牌/UNO 或闭环压测；未修改冻结 v1.50 协议。
- **分辨率**：960 虽最快但协议合规率最低、动作/坐标/探针更差，不作默认；original 与 1024 均未过门槛（动作同 15.4%、坐标同 50%；1024 快约 1.05s 且手牌张数准确率更高，original 顶牌/倒计时/关键手牌 recall 更高）。暂不冻结分辨率；若继续本地 4B 路线，1024 是速度/合规较优的优先试验档。
- **下一步**：按 §6.1 单变量调优或按 §1.3 止损评估云端非思考极速视觉 API；按 `docs/DATA_COLLECTION_CHECKLIST.md` 补采新对局与缺失场景（PC/UP/UPC/C、color_select、+2 叠加、+4 质疑、10–14 张高重叠、≤30s 残局等），人工复核后再做正式验收；抽牌弹窗协议设计需先拍板 `docs/PROTOCOL_DESIGN_DRAW_RESULT.md`。
- 未重做部署、未重跑推理、未修改原始截图/原 run 文件、未降低验收门槛、未伪造标注/准确率；g10 仍为 partial 并如实保留。

## E-20261218-02 新批次 g28–g43 助手标注、用户复核确认与官方写入（纯离线，无新推理）

| 字段 | 值 |
| :--- | :--- |
| 目的 | 按用户“确认，按上一批方式开始标注”及逐项复核修正，完成 g28–g43 共 16 张新截图的视觉标注、用户确认与官方写入；不进入阶段二/三，不自动操作游戏 |
| 截图与采集 | `data/screenshots/game/uno_duo_g28..g43.png`（16 张，1706×960，原始 PNG 未改）；采集事实见 `docs/CAPTURE_NOTES_20261218.md`；均为被动 `screencap`，无输入注入 |
| 草稿与复核 | 草稿 `data/annotations/annotations_assistant_draft_g28_g43_pending_confirmation.jsonl`（`annotated_by=assistant_pending_confirmation`，16 条）；逐图复核文档 `docs/ANNOTATION_DRAFT_G28_G43_PENDING_CONFIRMATION.md` |
| 用户确认/修正要点 | ①特殊牌确认是**同色全出牌**（扇形多牌→牌堆图标；蓝/绿/黄）；②自定义房为 **2v2**，规则自设为与正常高倍玩法一致（含同色全出牌），仅对手为机器人、界面未必显示倍率；③g39 大型Ø是禁止出牌动画残留（己方刚被对手禁止/跳过）；④g30 手牌确认 9 张：万能、红5、绿0、绿禁止、蓝5、蓝9、蓝+2、蓝禁止、蓝Reverse，右侧上家海角出+4由红改蓝；⑤g32 是刚出黄4后下一行动方计时圈尚未出现的过渡瞬间，行动方未知；⑥g35 上家万能变色为蓝，己方无可出牌摸到蓝同色全出牌；若打出则手牌2→1，系统会自动喊UNO，按右侧UNO更保险（`need_uno=true`）；⑦2v2 判断看顶部玩家手牌是否明牌可见，队友上下排列 |
| 官方写入 | 2026-12-18T15:40:17+08:00，备份 `logs/annotations_backup_before_g28_confirmation_20261218_154017.jsonl` 后更新 `data/annotations/annotations.jsonl`；`annotated_by="human"`，原 g01–g27 记录逐字段未改 |
| 校验结果 | 43 条：**36 complete / 7 partial / 0 unannotated / 0 硬校验错误**。partial：g10、g29、g35（draw_result 缺 gt_action_kind）、g30、g42（challenge_prompt 缺 gt_action_kind）、g33、g34（round_end 无手牌区/无动作，hand_count 留空与 gt_action_kind 留空） |
| 新批次标注分布 | scene：normal(g28,g31,g38,g41,g43)、animation(g32,g37,g39)、draw_result(g29,g35)、challenge_prompt(g30,g42)、round_end(g33,g34)、other(g36,g40)；turn_owner：self(g28,g29,g30,g35,g37,g38,g42)、opponent(g31,g36,g39,g41,g43)、teammate(g40)、unknown(g32,g33,g34)；hand_count：9(g30)、15(g31)、13(g32)、1(g35,g43)、4(g36,g37)、5(g39,g40,g41)、6(g28,g29,g38)、2(g42) |
| 产物更新 | `docs/ANNOTATION_DRAFT_G28_G43_PENDING_CONFIRMATION.md`（改为确认落盘记录）、`docs/annotation_progress.md`（36/7/0）、`data/annotations/annotations.jsonl`；旧草稿/备份保留 |
| 未执行 | 未重跑三档离线推理/指标（旧指标仍基于 g01–g27，Phase 1 仍 No-Go）；未修改冻结协议 v1.50、未改原始截图/原 run、未实现或执行任何自动点击/出牌/UNO/挂机/阶段二/三代码 |
| 下一步 | 用新 run-id 重跑三档离线评估并重算指标/Go-No-Go；继续按采集清单补缺失场景（+2叠加、独立选色弹窗、抽到万能/+4弹窗、胜局结算等） |


## E-20261218-03 43 张官方标注三档离线评测重跑（`game_duo_screening_20261218_v2`；纯离线，无新采集/自动操作）

| 字段 | 值 |
| :--- | :--- |
| 目的 | 按用户“继续推进，按调优方案重跑三档离线评测”，用已确认的 43 条官方标注对 original/1024/960 × max_tokens 32/48 全矩阵重跑，生成指标/错误分析/Go-No-Go；不进入阶段二/三 |
| 冻结配置与协议 | `config/phase1.toml` 未改，`config_snapshot.json` SHA256 `0f13c88af4cbe5618caed842bdcd6093c1e1fc3a0c5f3d925940260e5e8c57dd` 与旧 run 深比较一致；模型 `Qwen3-VL-4B-Instruct` Q4_K_M + FP16 mmproj、llama.cpp 固定版本、提示词、坐标/动作正则、fence `[0,0.55,1,1]`、`temperature=0`、`cache_prompt=false`、`--extra-latency 3`、`--probe` 均未改 |
| 服务与资源参数 | 重启 llama-server，**仅**增加 `CACHE_RAM=0`（`--cache-ram 0`，规避 16GB 主机默认 8GiB 宿主 prompt cache 压力；旧 run 默认 RSS 峰值 8777.2 MiB）；GPU RTX 5060、37/37 层 offload、CUDA0 vision encoder；新 PID 230182（启动时），日志 `logs/server_game_duo_20261218_v2.log`，健康检查 ok，评测后仍在运行（带 `--cache-ram 0`） |
| 数据 | 43 张原始截图 `data/screenshots/game/uno_duo_g01..g43.png` 未改；43 条官方标注全部 `annotated_by=human`（36 complete / 7 partial：g10/g29/g30/g33/g34/g35/g42，0 校验错误）；动作计分 n=36（partial 的 `gt_action_kind` 不计分）；GT 动作 P=6（g11/g12/g17/g22/g28/g38）、D=3（g05/g09/g19）、N=27、blank=7；选色 n/a（无 PC/UPC/C 样本） |
| 执行 | `venv/bin/python -m phase1 bench --run-id game_duo_screening_20261218_v2 --extra-latency 3 --probe --note "43-image human-confirmed annotations (36 complete/7 partial); frozen config/prompt/protocol; fresh server CACHE_RAM=0"`（后台退出码 0）；并发采样 `scripts/sample_resources.sh logs/mem_game_duo_20261218_v2.log 0.25 0`，结束后已停止 |
| 规模与完整性 | 43×3×2=258 条动作预测；每变体 129 条仅延迟重复（共 774）；258 条探针；每变体 1 次真实截图预热；HTTP 200 258/258 + 774/774、error 0；动作 `finish_reason=stop` 258/258、length 0；`cached_tokens=0`；mt32/mt48 原始输出 129/129 对逐字节相同 |
| 新 run 产物 | `runs/game_duo_screening_20261218_v2/`：`config_snapshot.json` `0f13c88a…6e8c57dd`、`latency_only.jsonl` `e00ecd75…e60c6997`（774 行）、`predictions.jsonl` `31624d5f…cfa88774`（258 行）、`probe.jsonl` `04995426…29e5ce53`（258 行）、`report.md` `4ef9dc4b…6a39f16`、`summary.json` `f6c7964b…2a9a6dc`（完整 SHA256 见 `report.md`） |
| 原 run 保护 | `runs/game_duo_screening_20261217_v1/` 6 文件哈希复核前后不变（config `0f13c88a…`、latency `9a6455eb…`、predictions `7cf7f421…`、probe `a5718228…`、report `b0b2980e…`、summary `4a852bae…`）；旧错误分析/快照/复核文档保留并标注历史 |

### 延迟（N=43 基础 / N=129 仅延迟；P95≤2500 ms 门槛）

| 变体 | 基础 P50 / P95 / P99 / Max (ms) | 仅延迟 P50 / P95 / P99 / Max (ms) | prompt_tokens 均值 | 结论 |
| :--- | :--- | :--- | --: | :--- |
| original_mt32 | 1562.2 / 1586.0 / 1612.5 / 1619.8 | 1685.1 / 1764.8 / 1807.5 / 1826.9 | 2501 | PASS |
| original_mt48 | 1576.9 / 1676.3 / 1697.1 / 1709.7 | 1618.6 / 1768.2 / 1808.2 / 1815.2 | 2501 | PASS |
| 1024_mt32 | 731.5 / 737.8 / 781.0 / 811.7 | 792.9 / 800.1 / 803.6 / 812.9 | 1487 | PASS |
| 1024_mt48 | 731.9 / 739.1 / 781.9 / 811.6 | 792.4 / 799.1 / 809.0 / 821.2 | 1487 | PASS |
| 960_mt32 | 688.2 / 695.6 / 742.2 / 773.2 | 742.0 / 752.5 / 756.1 / 759.3 | 1421 | PASS |
| 960_mt48 | 686.5 / 695.8 / 736.0 / 764.9 | 741.6 / 752.1 / 759.1 / 770.3 | 1421 | PASS |

服务端拆分（基础请求）：prompt_ms P50/P95 = original_mt32 1375.0/1384.4、original_mt48 1387.0/1478.5、1024_mt32 585.5/591.0、1024_mt48 586.0/591.5、960_mt32 547.0/552.2、960_mt48 546.0/550.2；predicted_ms P50/P95 ≈ 115–129 ms。资源：5,413 点 / 1,539.8 s；GPU 4357–4726 MiB；RSS 811.1–1406.4 MiB；无 OOM；结束后 MemAvailable ≈ 8,395,296 kB。

### 协议 / 动作 / 坐标（官方标注为真值）

| Variant | 协议语法合规率 | 动作类型准确率 (n=36) | 选色准确率 | 坐标命中率 (n=6) |
| :--- | --: | --: | --: | --: |
| original_mt32 / mt48 | 100.0% (43/43) | 16.7% (6/36) | n/a | 50.0% (3/6) |
| 1024_mt32 / mt48 | 100.0% (43/43) | 16.7% (6/36) | n/a | 50.0% (3/6) |
| 960_mt32 / mt48 | 90.7% (39/43) | 11.1% (4/36) | n/a | 33.3% (2/6) |

- 258 条动作预测分布：P=226、D=12、N=20（960 档含 regex_mismatch `P 481` 8 条、显式 N 12 条）；**UP/PC/UPC/C 均 0**。
- 动作类型正确子集：original/1024 g11/g12/g17/g22/g28/g38（全为 GT P）；960 g11/g17/g28/g38。**所有 27 个 GT N 与 3 个 GT D 场景均被预测为 P（正确 0）**；7 条 partial 不计分。
- 坐标命中子集：original g12/g22/g28；1024 g12/g17/g28；960 g11/g28。
- 960 协议失败仍为 g12/g13/g14/g22 × mt32/48 = 8 条 `P 481`（`finish_reason=stop`，非截断）。
- 分桶：original/1024 ≤6 桶 37 张（动作 15.2% (33)、坐标 60.0% (5)）、7-9 桶 2 张（动作 100% (1)、坐标 0% (1)）、10-14 与 >14 各 1 张（均 0%）、unknown 2 张 n/a；960 ≤6 动作 9.1% (33)、坐标 20.0% (5)，7-9 动作/坐标 100% (1)，其余同上。

### 诊断探针 / 牌面拆解（仅诊断，不直接决定动作；mt32=mt48）

| 指标（§7.4 门槛） | original | 1024 | 960 |
| :--- | --: | --: | --: |
| 探针 JSON 解析率 | 40/43 (93.0%) | 38/43 (88.4%) | 36/43 (83.7%) |
| 顶牌（≥95%） | 12.1% (33) | 9.7% (31) | 13.3% (30) |
| 有效颜色（≥95%） | 47.4% (38) | 41.7% (36) | 45.7% (35) |
| 倒计时（≥95%） | 34.2% (38) | 22.2% (36) | 25.7% (35) |
| UI 状态 Scene（≥98%） | 35.0% (40) | 31.6% (38) | 36.1% (36) |
| 手牌张数 len(hand_cards)==count | 50.0% (38) | 58.3% (36) | 45.7% (35) |
| 关键手牌 exact（≥95%） | 2.6% (38) | 0.0% (36) | 0.0% (36) |
| 关键手牌 mean recall / precision | 54.4% / 61.9% | 39.7% / 44.9% | 37.7% / 42.7% |

- 探针失败 30 行（original 6：g21/g30/g31；1024 10：g20/g21/g30/g31/g43；960 14：g03/g20/g21/g30/g31/g32/g34；各 ×2 mt）均为 `hand_cards` 重复牌名导致 JSON 未闭合、触及 192-token 预算。
- 探针 `scene` 全量仅 `normal`（222 行）与 `draw_penalty`（6 行），从未覆盖官方扩展 scene（animation/normal/draw_result/uno_two_cards/challenge_prompt/round_end/other/plus2_stack），属 v1.50 探针四类枚举覆盖缺口。
- 旧 27 张 → 新 43 张：动作 15.4/15.4/7.7 → 16.7/16.7/11.1；坐标 50/50/25 → 50/50/33.3；顶牌 14.3/10.0/10.5 → 12.1/9.7/13.3；有效颜色 53.8/52.0/54.2 → 47.4/41.7/45.7；倒计时 42.3/28.0/33.3 → 34.2/22.2/25.7；UI 38.5/36.0/37.5 → 35.0/31.6/36.1；关键手牌 exact 0/0/0 → 2.6/0/0。扩样未改变远低于门槛的结论。

### 报告工具修正与测试

- `phase1/analysis.py` 的 `render_analysis_md` 原硬编码旧 27 张/162 条文案与旧产物路径；本次改为由数据驱动（n_img/n_pred/official_metrics/partial IDs/动态表与路径），并在 `analyze_errors` 传入相对 `out_dir_label`。修改前备份 `logs/analysis_backup_before_dynamic_render_20261218.py`；未改冻结协议/提示词/模型/标注。
- `venv/bin/python -m py_compile phase1/analysis.py` 通过；`venv/bin/python -m unittest tests.test_annotation_workflow -v` → **11/11 OK**；重新生成的错误分析已核查无旧 27/162/20261217 残留。
- 新产物：`reports/PHASE1_METRICS_AFTER_RERUN_20261218.md`（`phase1 report --run-id game_duo_screening_20261218_v2 --no-write --out ...`）、`docs/RESOLUTION_PERFORMANCE_REVIEW_20261218_RERUN.md`、`docs/MODEL_ERROR_ANALYSIS_AFTER_RERUN_20261218.md` + `runs/model_error_analysis_20261218_v2/{per_image.jsonl,probe_failures.jsonl,summary.json}`；`README.md`、`docs/ENVIRONMENT.md`、旧复核文档（加历史横幅）同步更新。

### 结论与 Go/No-Go

- **阶段一量化验收：仍 No-Go / FAIL**。唯一 PASS 为各变体 P95 ≤2.5 s（最高 1676.3 ms 基础 / 1808.2 ms 仅延迟）；动作类型 16.7%/16.7%/11.1%（动作合法率门槛 ≥90%）、坐标 50%/50%/33.3%（≥98%）、顶牌 9.7–13.3% / 有效颜色 41.7–47.4% / 倒计时 22.2–34.2% / 关键手牌 exact 0–2.6%（均 ≥95%）、UI 状态 31.6–36.1%（≥98%）全部未达 §7.4；选色 n/a。
- **不进入阶段二/三**：按 PROJECT_SPEC §7 未通过不进入下一阶段；本次未做任何游戏输入、自动点击/出牌/UNO/挂机、状态机或闭环代码，未改冻结协议 v1.50。
- **分辨率**：三轮均未过门槛，不冻结；若继续本地 4B 路线，1024 为速度/合规优先试验档（P95 ~0.74 s、协议 100%、动作/坐标与 original 相同，手牌张数更准），但探针解析/拆解多项低于 original；960 因固定 4 张 `P 481` 退化不作默认；max_tokens 32 与 48 完全一致，默认 32 即可。
- **下一步**：按 §6.1 单变量调优（每次一项、新 run-id：提示词/输入构造/视觉编码分辨率或模型大小；先解决输出坍缩为 P 与探针重复循环）或按 §1.3 评估云端非思考极速视觉 API 止损；继续按 `docs/DATA_COLLECTION_CHECKLIST.md` 补采缺失场景；`draw_result`/`challenge_prompt` 等协议扩展需用户确认后另行版本化。未降低门槛、未伪造数据/标注。

## E-20261218-04 评估可靠性审计 + 单变量 Prompt 调优配对评测（v1.50 vs tuned；新 run，纯离线）

| 字段 | 值 |
| :--- | :--- |
| 目的 | 按用户本轮任务：先审计 v2 评估可信度、逐样本诊断 Prompt 失败原因；再仅改 Prompt 做单变量 A/B 配对评测，判断是否值得继续本地 4B 路线；不进入阶段二/三，不自动操作游戏 |
| 审计范围 | 43 条官方人工标注（`annotated_by=human`，36 complete / 7 partial，0 校验错误，SHA256 `90109a83…ee2e3` 未改）；核对 GT N/D/P 语义、动作映射、partial 排除分母、探针/坐标/手牌/UI 状态分母、字段默认值与数据泄漏。结论：无标注/评测泄漏；发现有 3 类口径风险：①探针当前口径把未解析行排除出分母（偏乐观），严格口径更低；②旧探针 scene 仅 4 类枚举，UI 状态结构上限 17/43=39.5%；③top_card 存在 `万能+4`/`红+4` 命名冲突与 g35/g36/g37/g40/g41 复合描述 GT，精确匹配低估语义；另 g11/g12/g17/g22 的合法 PC 备选无法由单一 `gt_action_kind` 表达，关键手牌 exact 跳过 g21 空手牌（40 vs 41） |
| 审计产物 | 只读脚本 `scripts/audit_eval_20261218.py` → `docs/EVAL_RELIABILITY_AUDIT_20261218.md`（完整混淆矩阵、1024_mt32 全部 30 条错误样本原始输出与解析、坐标 miss、探针严格口径、循环失败、Prompt 诊断）；机器可读 `runs/eval_audit_20261218_v2/{summary.json,action_error_samples.jsonl,probe_audit.jsonl}` |
| Prompt 版本与改动范围 | 原 v1.50 `phase1/prompt.py` 逐字节未改；新增 `phase1/tuned_prompts.py`（tuned system SHA256 `8c67df4b…93b8b60`，tuned probe `a33f4993…d00d73a`）；`phase1/benchmark.py`/`phase1/cli.py` 仅增加 `--prompt-version {v150,tuned}` 与 prompt 快照写入/元数据；差异全文见 `docs/PROMPT_DIFF_20261218.md`。模型/量化、分辨率 1024×576、llama.cpp、`max_tokens=32`、`temperature=0`、`cache_prompt=false`、协议/解析器/评分规则/标注全部未改 |
| 配对 runs | `runs/game_duo_prompt_v150_20261218_v3/`（原 v1.50 Prompt 配对复跑）与 `runs/game_duo_prompt_tuned_20261218_v3/`（tuned Prompt），均 43 图 × 1024 × mt32 + `--extra-latency 2` + `--probe`；config SHA256 均 `0f13c88a…6e8c57dd` 与 v2 相同。两 run 均 HTTP 200/43、error 0、finish_reason=stop 43/43，无截断 |
| 复现性 | v150 臂与 v2 `1024_mt32`：43/43 动作原始输出逐字节相同、43/43 探针原始输出逐字节相同（贪心确定性复现） |
| 动作结果（n=36） | v1.50：16.7% (6/36)，原始分布 P=39/D=2/N=2，混淆 P→P 6、D→P 3、N→P 27；tuned：72.2% (26/36)，原始分布 N=38/P=5/D=0，混淆 P→P 2、P→N 4、D→N 3、N→P 3、N→N 24；协议合规两臂均 100% (43/43)；坐标命中 v1.50 50.0% (3/6, g12/g17/g28) → tuned 16.7% (1/6, g28)。**tuned 准确率仍低于全预测 N 多数类基线 75.0% (27/36)，P recall 6/6→2/6、D recall 0/3，属 N 多数类坍缩而非决策能力提升** |
| 探针结果（严格口径，未解析视为错误） | 解析率 88.4% (38/43)→100% (43/43)，循环失败 5→0；Top card 8.3% (3/36)→19.4% (7/36)（标准单牌子集 9.7%→22.6%，7/31）；有效颜色 36.6% (15/41)→31.7% (13/41)；倒计时 19.5% (8/41)→53.7% (22/41)；UI scene 27.9% (12/43)→62.8% (27/43)；手牌张数 51.2% (21/41)→48.8% (20/41)；关键手牌 exact 0/40→1/40 (g24，2.5%)；关键手牌 mean recall/precision 35.7%/40.4%→46.0%/50.2% |
| 延迟（N=43 基础 / N=86 仅延迟） | v1.50 P50/P95=782.7/795.8 ms（仅延迟 840.4/850.2）；tuned 660.9/775.9 ms（仅延迟 702.9/826.1）；均 ≤2500 ms PASS；prompt_ms P50 622.2→616.3 ms 基本不变，tuned 略快主要因更多短 N 输出 |
| 配对报告产物 | `scripts/report_prompt_ab_20261218.py` → `docs/PROMPT_TUNING_AB_20261218.md`（总表、两类混淆矩阵、探针严格口径、延迟、全部改善/回归/仍错/partial 逐图样本、门槛对照与最终结论）；`runs/game_duo_prompt_ab_20261218_v3/{paired_summary.json,paired_predictions.jsonl,paired_probes.jsonl}` |
| 测试 | `venv/bin/python -m unittest tests.test_annotation_workflow tests.test_prompt_experiment -v` → **13/13 OK**（新增 2 项 Prompt 注册/文本差异测试）；`venv/bin/python -m phase1 selftest` → 26/26 passed；`venv/bin/python -m phase1 annotate validate` → 43 条 36 complete/7 partial/0 errors |
| 原产物保护 | 原始截图 43 张未改（mtime 仍 2026-12-17/18 采集时间）；官方标注 SHA256 `90109a83…ee2e3` 未改；`runs/game_duo_screening_20261217_v1/` 6 文件哈希与 `runs/game_duo_screening_20261218_v2/` 6 文件哈希复核不变；未删除/覆盖旧 run、旧文档或模型；未修改系统配置、未执行游戏输入 |
| 结论与下一步 | **Phase 1 仍 FAIL / No-Go，唯一 PASS 为延迟**。建议**停止当前本地 4B Q4_K_M 路线的 Prompt 迭代**（不再反复改 Prompt）：单变量调优已证明 Prompt 能修协议/JSON 循环和补枚举，但动作仍低于多数类基线、D/坐标无改善，顶牌 19.4%、有效颜色 31.7%、手牌张数 48.8%、关键手牌 exact 2.5%、UI 62.8% 是 4B 细粒度牌面 OCR/空间归属能力瓶颈。按 `PROJECT_SPEC.md` §1.3 转入云端非思考快速视觉 API 止损可行性评估（需用户另行授权，未调用任何外部服务），或经批准后更换更强本地模型；不进入阶段二/三，不自动点击/出牌/UNO/挂机，不降门槛、不伪造数据/标注 |
