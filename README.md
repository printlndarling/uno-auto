# UNO Auto — 阶段一：本地视觉与速度纯离线验证

严格遵循 `PROJECT_SPEC.md` v1.50（架构冻结基线）。本目录**只实现阶段一**：
截图读取 → 等比例缩放 → llama-server 多模态 HTTP 推理 → 复合动作协议解析 →
坐标映射/回绘 → 人工标注数据管理 → 分层统计与延迟报告。

**明确不包含**：自动点击、自动出牌、自动喊 UNO、自动挂机、桌面输入控制、
6 态 UI 状态机、OpenCV 触发循环（均属阶段二/三）。`phase1/` 内没有任何输入注入代码。

> **真实游戏来源（2026-12-17 用户更正）**：目标不是微信小程序，而是已安装在本机
> **Waydroid** 安卓容器里的 App `com.netease.yqyn`（网易《一起优诺》）。本 README 中
> “真实游戏截图”均指该 App 的画面；v1.50 的动作协议、正则、坐标换算、围栏与 System Prompt
> 基础段/格式段保持冻结不变（`mode="duo"` 对应实测的「经典 双人」2v2 模式）。
> 早期为验证部署而截取的 Linux 桌面素材仍保存在 `data/screenshots/raw/`，**不属于**游戏数据集。

> **大文件资产**：GGUF 模型权重与原始/训练数据集随 [Release v1.0-assets](https://github.com/printlndarling/uno-auto/releases/tag/v1.0-assets) 发布，恢复步骤与 SHA256 见 `docs/RELEASE_ASSETS.md`；训练产出的 `.pt` / `.onnx` 权重已在仓库 `runs/` 下。

---

## 1. 已部署组件（2026-12-17 实测）

| 项目 | 实际值 |
| :--- | :--- |
| 系统 | Ubuntu 26.04.1 LTS (resolute)，内核 7.0.0-48-generic x86_64 |
| 桌面 | GNOME Shell 50.1，Wayland 会话（`DISPLAY=:0` XWayland 可用），3840×2400 |
| GPU | NVIDIA GeForce RTX 5060 Laptop GPU，8151 MiB 总显存（CUDA 可见 7767 MiB），compute capability 12.0 |
| 驱动 | 620.70.06（CUDA UMD 13.5）；系统**没有** nvcc / `/usr/local/cuda*`，未做任何 sudo 或驱动/CUDA 安装 |
| CPU / 内存 | i7-13650HX（20 线程）；RAM 15183 MiB（≈14.8 GiB）+ 19 GiB swap |
| 系统 Python | 3.14.4（系统未安装 pip；项目使用独立 `venv/`） |
| 项目 venv | Python 3.14.4；Pillow 13.0.0、numpy 2.5.5、requests 2.34.2 |
| CUDA 工具链 | 本地解包的 NVIDIA CUDA 13.5.0 redistributable（`tools/cuda-13.5.0/`，仅项目目录内，无系统改动） |
| llama.cpp | release nightly tag **b13409**，commit **e2dd959dea2a65f86019e6e99ad0c593d58eded1**；由源码编译，CUDA 13.5.37 + GNU 15.2.0，`sm_120a`，Flash Attention 开启 |
| llama-server | `build/bin/llama-server`（`version: 1.2.0-dev (build 0, commit unknown)`，`/v1/models` 报告 n_params=4,022,468,096，Q4_K - Medium，input modalities text/image/video） |
| 主模型 | `models/Qwen3VL-4B-Instruct-Q4_K_M.gguf`（2,497,281,664 B）<br>SHA256 `66358cb18bb6b3b1b6675aa412c7a88ef01d228f481184d13668e5201c730a0a` |
| 视觉投影 | `models/mmproj-Qwen3VL-4B-Instruct-F16.gguf`（836,180,256 B，FP16）<br>SHA256 `256f3a43bd4205ffef48d6b92715e1e70b5b0e9aef06522584967513a9985331` |
| 模型来源 | `Qwen/Qwen3-VL-4B-Instruct-GGUF`（HF repo commit `1cd86afb9a95c410a6038ab3b40d8b578c892266`）；实际经 ModelScope 同名镜像下载，本地 SHA256 与 HF LFS 官方 sha256 完全一致 |
| 游戏容器 | Waydroid（Android 容器，`sudo -n waydroid shell` 免密可用）；包名 `com.netease.yqyn`；屏幕 1706×960，density 213；实测对局为「经典 双人」（2v2，顶部为队友明牌区） |

模型文件名/兼容性不是凭名字判断：两个文件均核对了 HF LFS `x-linked-etag`/ModelScope `Sha256`/本地 `sha256sum` 三方一致，并由 llama-server 实际加载、日志确认 `has vision encoder`、`mtmd_backends: using CUDA0 backend` 且真实图片请求经 `encode_mtmd_` → `decoding image batch 1/1, n_tokens_batch = …` → `image decoded (batch 1/1) in … ms`。详见 `docs/ENVIRONMENT.md`。

### GPU offload 与内存实测

| 指标 | 实测 |
| :--- | :--- |
| 语言模型 offload | **37/37 层到 GPU**（`offloading output layer to GPU` + `offloading 35 repeating layers to GPU`） |
| 静态显存（启动日志预算） | model buffer 2375.91 MiB + KV 576.00 MiB（4096 ctx, 36 层, f16）+ compute 145.90 MiB；mmproj 最坏估算 1144.84 MiB、mtmd CUDA0 compute buffer 322.49 MiB |
| 空闲显存 | llama-server 启动后 nvidia-smi 总计 4357 MiB（进程预算 4336 MiB） |
| 真实游戏压测期间显存峰值 | **4549 MiB**（`logs/mem_game_bench.log` 3474 点，982 s 全程 min=max=4549，无波动） |
| llama-server RSS | 真实游戏压测：**峰值 8777 MiB（8,987,852 kB）**，最低 1394 MiB。原因：llama-server 上游默认把宿主 **prompt cache** 上限设为 8192 MiB（`--cache-ram` 默认 8192；日志有 `making room for prompt cache entry … size = 301.972 MiB` 等），请求后匿名 RSS 涨到 ~8.5 GiB 并维持。重启 `start_server.sh` 后空闲 RSS 回落到 **1023 MiB**（1,048,016 kB）。可用 `CACHE_RAM=0 start_server.sh start` 覆盖（本次压测用的是默认值） |
| 系统内存 | 压测结束时 `free -m`：total 15183、used 13488、buff/cache 2535、**available 1694–1773 MiB**；swap 总 ~20 GiB、已用 ~9.07 GiB（编译期起累积），未 OOM、服务未报错。压测后重启 llama-server，available 回到 9890 MiB。全系统 MemAvailable 未做逐点采样，仅采样了 llama-server RSS |
| 早期桌面冒烟（对照） | 2 张桌面图：VRAM 峰值 4549 MiB，RSS 峰值 3148 MiB（519 点） |

> 启动日志提示：`Qwen-VL models require at minimum 1024 image tokens ... --image-min-tokens 1024`；默认 `image max tokens` 上限 2116。当前按规范默认参数部署；若阶段一真实牌局准确率不足，属于 §6.1 单变量调优范围（先降分辨率，再考虑该参数 / mmproj Q8_0）。

---

## 2. 目录结构

```
PROJECT_SPEC.md          冻结规范 v1.50
config/phase1.toml       阶段一全部配置（输入尺寸、max_tokens、围栏、路径、阈值、mode=duo）
phase1/                  Python 包（仅离线推理与统计）
  protocol.py            严格协议正则 + 围栏校验 + 坐标映射 (§5.2/§5.3)
  imageops.py            等比例缩放 / 可选右下 padding / 回绘叠加
  prompt.py              §6.2 模块化 System Prompt（solo/duo）+ 仅阶段一用状态探针提示（v1.50 原版未改）
  tuned_prompts.py       单变量 Prompt 调优实验版（tuned system/probe，仅通过 --prompt-version tuned 显式启用）
  client.py              llama-server /v1/chat/completions 客户端
  annotations.py         人工标注 JSONL 管理：扩展字段、unknown 哨兵、三态校验、进度报告（只有 annotated_by=human 才算真值）
  benchmark.py           批量压测：推理→解析→映射→回绘→落盘
  report.py              分层统计、P50/P95/P99/Max、按确定真值计分 (n)、探针扩展指标、Markdown 报告
  analysis.py            已有 run 的只读客观错误分析（不写 run、不写真值）
  cli.py / __main__.py   统一命令行入口
tests/                   离线单元测试（临时目录合成数据，不碰真实标注/run）
scripts/
  check_env.sh           只读环境检查
  download_models.sh     固定 URL/SHA256 下载模型
  build_llama_cuda.sh    从 NVIDIA 官方组件 + 固定 commit 复现编译（无需 sudo）
  start_server.sh        start/stop/status/fg 启动 llama-server（可选 CACHE_RAM 环境变量）
  sample_resources.sh    压测期间每 0.25 s 采样 GPU 显存 + llama-server RSS
  run_smoke.sh           自检 + 真实游戏截图多模态冒烟（默认 data/screenshots/game/uno_duo_g01.png）
phase1/ 之外的目录：
  llama.cpp/ build/      固定 commit 源码与构建目录
  models/                两个 GGUF 模型文件
  tools/cuda-13.5.0/     本地 CUDA 13.5 工具链（仅项目内）
  venv/                  独立 Python 虚拟环境
  data/screenshots/raw/  早期桌面验证截图（非游戏画面，不属于数据集）
  data/screenshots/game/ 真实游戏对局画面 43 张（uno_duo_g01..g43.png，1706×960，Waydroid App；g28–g43 为 2026-12-18 补采）
  data/screenshots/ui/   同一 App 的非对局 UI 画面 9 张（大厅/开局/结算，暂不计入动作数据集）
  data/annotations/annotations.jsonl   官方标注（43 条：36 complete / 7 partial；annotated_by=human，2026-12-18 按用户确认写入）
  data/overlays/<run_id>/              预测点 + 人工框 + 硬围栏回绘图
  runs/<run_id>/         predictions.jsonl / latency_only.jsonl / probe.jsonl / summary.json / report.md / config_snapshot.json
  reports/ docs/ logs/
  docs/annotation_review_sheet.md  助手目视预读 + 模型预测对照表（仅供标注人复核，不是真值）
  docs/annotation_progress.md      人工标注进度报告（由 `annotate progress` 生成）
  docs/MODEL_ERROR_ANALYSIS.md     三档分辨率逐图错误分析（官方标注对照版：准确率 + 逐图 ✓/✗）
  runs/model_error_analysis_20261217/  错误分析机器可读产物（不覆盖原 run）
  reports/PHASE1_METRICS_SNAPSHOT_20261217.md  标注写入前的快照（当时全部 n/a）
  reports/PHASE1_METRICS_SNAPSHOT_AFTER_ANNOTATION_20261218.md  官方标注重算后的指标快照
  docs/RESOLUTION_PERFORMANCE_REVIEW_20261217.md  三档性能/协议/官方标注重算准确率复核（2026-12-18 更新）
  docs/PROTOCOL_DESIGN_DRAW_RESULT.md  抽牌后「保留/打出」弹窗协议设计建议（仅设计，v1.50 未改）
  docs/DATA_COLLECTION_CHECKLIST.md    下一批真实截图采集清单（规划；未启动游戏/未操作）
  docs/EVAL_RELIABILITY_AUDIT_20261218.md  评估可靠性审计（GT 语义/分母/全部错误样本）
  docs/PROMPT_DIFF_20261218.md  v1.50 vs tuned Prompt 差异全文
  docs/PROMPT_TUNING_AB_20261218.md  配对 A/B 结果与本地 4B 结论
  runs/game_duo_prompt_ab_20261218_v3/  配对汇总机器可读产物
```

---

## 3. 可重复部署步骤

```bash
cd /home/darling/projects/uno-auto
./scripts/check_env.sh                      # 1. 只读检查硬件/驱动/Python/磁盘
./scripts/download_models.sh                # 2. 下载并校验两个 GGUF（SHA256 不符即失败）
./scripts/build_llama_cuda.sh               # 3. 复现本地 CUDA 13.5 + llama.cpp b13409 编译（无需 sudo）
./scripts/start_server.sh start             # 4. 启动 llama-server（127.0.0.1:8080，-ngl 99 -c 4096）
./scripts/run_smoke.sh                      # 5. 协议自检 + 真实游戏截图多模态冒烟
./scripts/start_server.sh stop              # 停止
```

- `start_server.sh` 仅从 `tools/cuda-13.5.0/targets/x86_64-linux/lib` 注入 `LD_LIBRARY_PATH`，不改系统任何文件。
- 服务参数：`-m models/Qwen3VL-4B-Instruct-Q4_K_M.gguf --mmproj models/mmproj-Qwen3VL-4B-Instruct-F16.gguf --host 127.0.0.1 --port 8080 -ngl 99 -c 4096 -t 8 -np 1 -lv 4`。
- 日志：`logs/server.log`；PID：`logs/server.pid`。模型/端口等可覆盖：`MODEL=... MMPROJ=... PORT=... NGL=... CTX=... CACHE_RAM=0`。
- 若内存紧张（如 16GB 机器同时跑桌面/容器），可 `CACHE_RAM=0 ./scripts/start_server.sh start` 关闭宿主 prompt cache（会限制长时间压测的 RAM 峰值，但本次报告数据是在默认 8192 MiB 下测得）。

### 真实游戏截图如何采集（Waydroid 容器，只读截屏）

```bash
# 仅用于离线数据集采集的人工操作；phase1/ 内没有任何输入注入/自动化代码
echo 'screencap -p /data/local/tmp/uno_shot.png' | sudo -n waydroid shell sh
sudo -n waydroid shell cat /data/local/tmp/uno_shot.png > data/screenshots/game/<名字>.png
sudo -n chown darling:darling data/screenshots/game/<名字>.png
```
- 助手为进入对局/开局做过少量人工点按导航（`input tap` 经 `sudo -n waydroid shell sh`），**未编写任何自动点击、自动出牌或托管脚本**；对局中的状态变化来自真人/其他玩家与游戏自身超时托管机制，助手只被动截屏。
- 截图是 1706×960 RGBA PNG，整图即“纯游戏画布”（crop 留空），无窗口标题栏。

---

## 4. 阶段一脚本使用方法

统一入口：`venv/bin/python -m phase1 <子命令>`（均可在子命令前加 `--config 路径`）。

### 4.1 协议自检（P / UP / PC / UPC / C / D / N）

```bash
venv/bin/python -m phase1 selftest
```
按 §5.2 参考正则严格匹配：`^...$`、仅首行去空白/反引号、坐标 0..1000、落于底部手牌硬围栏（默认归一化 `y≥0.55`）否则降级 `N`；解析失败永不转 `D`。当前 26/26 通过（`logs/protocol_selftest.txt`）。

### 4.2 冒烟（健康检查 + 真实游戏截图视觉编码器验证 + 各尺寸/各 max_tokens 请求）

```bash
venv/bin/python -m phase1 smoke --image data/screenshots/game/uno_duo_g01.png --out logs/smoke_result.json
```
输出含 `prompt_tokens`（含图像 token）、`server_prompt_ms`、`predicted_ms`、解析动作与映射后的裁剪像素坐标。

### 4.3 人工标注管理（真值只由人手写入）

```bash
# 备份当前标注（建议每次批量修改前执行）
cp data/annotations/annotations.jsonl logs/annotations_backup_$(date +%Y%m%d).jsonl

venv/bin/python -m phase1 annotate init        # 迁移旧记录 + 为 data/screenshots/game/ 每张图补 scaffold（已执行，27 条，annotated_by=null）
venv/bin/python -m phase1 annotate list        # 查看每张图的当前标注与状态
venv/bin/python -m phase1 annotate set <image_id> \
    split=screening scene=normal hand_count=4 \
    'hand_cards=["黄9","绿1","绿禁止","绿Reverse"]' hand_cards_complete=true \
    top_card=绿2 effective_color=绿 countdown_s=02:02 \
    gt_action_kind=P gt_color=null need_uno=false \
    'clickable_boxes=[{"label":"绿1","x":180,"y":720,"w":46,"h":160}]' \
    turn_owner=self teammate_cards=红5,黄9 opponents_info="对家(左)2张" \
    special_rules=+2叠加 notes="轮到我方，可出绿1"
venv/bin/python -m phase1 annotate validate [--strict]   # 校验枚举/手牌一致性/框是否在裁剪画布内；--strict 仅全部 complete 返回 0
venv/bin/python -m phase1 annotate progress --out docs/annotation_progress.md   # 生成人工标注进度报告
```

- 可写字段：`split`、`scene`、`hand_count`、`hand_cards`、`hand_cards_complete`、`top_card`、`effective_color`、`countdown_s`、`gt_action_kind`、`gt_color`、`need_uno`、`clickable_boxes`、`turn_owner`、`teammate_cards`、`opponents_info`、`special_rules`、`notes`；工具自动管理 `annotated_by` / `annotated_at` / `hand_count_bucket` / `human_touched`（拒绝手动写入）。
- 三种状态：**unannotated**（`annotated_by != "human"`，尚未开始）/ **partial**（人已填写部分字段，但缺 core 字段或存在校验错误）/ **complete**（`annotated_by == "human"`，10 个 core 字段均已显式填写、无校验错误）。core 字段：`split`、`scene`、`hand_count`、`hand_cards_complete`、`hand_cards`、`top_card`、`effective_color`、`countdown_s`、`gt_action_kind`、`need_uno`；当 `gt_action_kind∈{PC,UPC,C}` 时 `gt_color` 条件必填，当 `gt_action_kind∈{P,UP,PC,UPC}` 时 `clickable_boxes` 条件必填。
- **不强迫猜测**：不确定/被遮挡/看不清的文本字段可留空或写 `unknown`（`unclear`/`occluded`/`看不清` 等会归一化为 `unknown`）；`countdown_s` 支持 `mm:ss`、秒数、`unknown` 或 `null`；`hand_cards` 可写 JSON 列表 / `@文件` / 逗号分隔 / `unknown`；若牌面不完整必须 `hand_cards_complete=false`，`complete=true` 时工具会校验列表长度与 `hand_count` 一致。留空字段的记录保持 `partial`，不会自动填入模型输出。
- `clickable_boxes` 使用**裁剪画布像素坐标**（当前截图即 1706×960 整图坐标），每个 box 含 `x,y,w,h` 及可选 `label`；工具自动派生 `x_norm/y_norm/x2_norm/y2_norm/center_norm`（§5.3 逆公式，仅展示/辅助，不写回人工字段）。`scene` 枚举在 v1.50 四种之外扩展了真实 App 场景：`plus2_stack`、`other`、`draw_result`、`challenge_prompt`、`animation`、`round_end`。
- `gt_action_kind` 仅接受冻结协议动作 `{P,UP,PC,UPC,C,D,N}`；尚未确认的协议外期望动作（如抽牌后弹窗的保留/打出）请写在 `notes`、`gt_action_kind` 留空（保持 partial），不要用旧动作硬套。
- 模型预测只写入 `runs/<run_id>/`，代码路径上不可能回写 `annotations.jsonl`；`annotated_by` 永远由 `annotate set` 写为 `"human"`。手牌分层桶 `≤6`、`7-9`、`10-14`、`>14` 由 `hand_count` 自动计算。
- 复核辅助：`docs/annotation_review_sheet.md` 列出每张图的助手目视预读与模型/探针输出对照——**旧预读表曾有错误，且从来不是真值**；正式标注只以 `data/annotations/annotations.jsonl` 为真值，工具不会读取 review sheet 自动填值。
- **当前进度（2026-12-18 官方标注确认）**：43 条全部 `annotated_by="human"`，其中 **36 complete / 7 partial / 0 unannotated / 0 校验错误**。partial：g10、g29、g35（`draw_result`「保留/打出」弹窗，v1.50 无对应动作，`gt_action_kind` 留空）、g30、g42（`challenge_prompt` +4质疑弹窗，无对应动作）、g33、g34（`round_end` 结算页，`hand_count` 与 `gt_action_kind` 留空）。见 `docs/annotation_progress.md`；写入前备份 `logs/annotations_backup_before_g28_confirmation_20261218_154017.jsonl`、`logs/annotations_backup_before_confirmation_20261218_113332.jsonl`（更早备份 `logs/annotations_backup_before_workflow_20261217.jsonl` 仍在）。
- **标注来源与复核记录**：用户先要求助手逐图目视标注并在草稿阶段确认；用户纠正了回合计时圈机制（头像彩色圈才是当前行动方，g07 是队友、g09 是己方、g18 是过渡、g22 是己方且绿Reverse/万能可出）。2026-12-18 对 g01–g27 复核中发现 g09 规则误判（P→D）后按用户授权写入。新批次 g28–g43 经用户逐项确认/修正（同色全出牌名称、自定义2v2房规则、g30 九张手牌、g32 过渡瞬间、g35 UNO 自动喊、2v2 顶部明牌判断）后，于 15:40 按授权写入官方 43 条（36 complete / 7 partial）。该过程是“助手目视 + 用户确认/授权”，不是标注人逐条手敲 `annotate set`；`annotated_by=="human"` 沿用既有评分门槛表示经用户确认的官方真值。草稿留档 `data/annotations/annotations_assistant_draft_pending_confirmation.jsonl`、`data/annotations/annotations_assistant_draft_g28_g43_pending_confirmation.jsonl` 与对应复核文档。

### 4.4 离线压测

```bash
# 真实游戏截图初筛（本次实际运行命令；跑该 bench 时尚未标注，当时只出延迟/协议/探针；
# 之后已用下方 report --no-write 重算准确率，未覆盖原 run 文件）
bash scripts/sample_resources.sh logs/mem_game_bench.log 0.25 0 &
venv/bin/python -m phase1 bench --run-id game_duo_screening_20261217_v1 --extra-latency 3 --probe
kill $(cat logs/mem_sampler.pid)

# 人工标注完成后的正式验收（3 档尺寸 × 32/48 token 全矩阵）
venv/bin/python -m phase1 bench --run-id game_acceptance_01 --extra-latency 3 --probe

# 指定图片 / 指定变体
venv/bin/python -m phase1 bench --run-id smoke_01 --images data/screenshots/game/uno_duo_g01.png \
    --targets original,1024,960 --max-tokens 32,48 --extra-latency 0

# 标注更新后重算报告（不重新请求、不覆盖原 run 文件的安全方式）
venv/bin/python -m phase1 report --run-id game_duo_screening_20261217_v1 --no-write \
    --out reports/PHASE1_METRICS_AFTER_ANNOTATION_<date>.md
# 默认（去掉 --no-write）会更新 runs/<run_id>/{report.md,summary.json}；本次刻意保留原 run 报告未覆盖

# 只读客观错误分析（不修改 run、不写标注；可重复运行）
venv/bin/python -m phase1 analyze-errors --run-id game_duo_screening_20261217_v1
# 输出 docs/MODEL_ERROR_ANALYSIS.md + runs/model_error_analysis_20261217/{per_image.jsonl,probe_failures.jsonl,summary.json}

# 单元测试（临时目录合成数据）
venv/bin/python -m unittest tests.test_annotation_workflow -v
```
每次运行自动：健康检查 → 每个变体用一张真实截图预热（不计时、不入样本）→ 逐图请求 →
解析 → 坐标映射 `x_c = round((x_m/1000)*(W_c-1))`（**不做 32 倍数取整**）→ 回绘
`data/overlays/<run_id>/`（绿框=人工可点击区域，红叉=预测点，黄线=硬围栏）→
`runs/<run_id>/{predictions.jsonl, latency_only.jsonl, probe.jsonl, summary.json, report.md, config_snapshot.json}`。

统计口径：
- **识别样本**：每张图每变体仅一次请求；`--extra-latency N` 的额外重复只进延迟统计，不进识别样本（防止单图复用冒充多样本）。
- **延迟**：客户端 HTTP wall time，P50/P95/P99/Max 与均值；同时记录服务端 `prompt_ms`（含视觉编码）与 `predicted_ms`；P95 对比 2500 ms 门槛（§7.4）。
- **准确率**（仅 `annotated_by=="human"` 且对应真值字段被官方记录明确填写为确定值的记录（常规经 `annotate set`，或经用户明确授权后按同一 schema 批量写入）；`unknown` 不计分不判错；指标显示 `(n)` 为计分样本数，n=0 时 `n/a`）：动作类型匹配率、选色正确率（仅 `gt_action_kind∈{PC,UPC,C}` 且有确定 `gt_color`）、坐标命中率（仅 `gt_action_kind∈{P,UP,PC,UPC}` 且有 `clickable_boxes`；映射后裁剪像素落入任一人工框）、协议合规率；按手牌数分桶 `≤6`/`7-9`/`10-14`/`>14` 分层。
- **`--probe`**：仅阶段一诊断用的信息抽取提示（顶牌/有效颜色/倒计时/场景/手牌列表），不参与动作决策，也不写入标注。重算报告的探针表新增（同样仅对人工真值计分）：Top card、Effective color、Countdown（数值/`mm:ss` 归一为秒）、UI state（探针 `scene` vs 人工 `scene`）、Hand count（`len(probe.hand_cards)` vs 人工 `hand_count`）、Key cards exact（顺序无关 multiset 比对）及逐图平均 recall / precision（仅 `hand_cards_complete=true` 的样本）。
- 请求默认 `temperature=0`、`cache_prompt=false`（`cached_tokens` 全部为 0；真实新截图不复用图像 KV）。max_tokens 32 与 48 在本次实测中输出与延迟完全一致（输出均 ~10 tokens，`finish_reason=stop`，无截断）。

### 4.5 配置项（`config/phase1.toml`）

| 配置 | 取值 | 说明 |
| :--- | :--- | :--- |
| `image.variants` | `["original","1024","960"]` | 三档输入长边；`original` 不缩放；仅等比缩放，`allow_upscale=false`，`pad_to_multiple=0`（不拉伸） |
| `protocol.max_tokens_variants` | `[32, 48]` | 单次输出 token 上限对比 |
| `inference.max_tokens` | `32` | 冒烟默认值（spec §6.2 起步值） |
| `inference.temperature` | `0.0` | 强制贪心 |
| `inference.cache_prompt` | `false` | 压测时关闭跨请求前缀缓存（服务端 `cached_tokens=0`） |
| `inference.user_instruction` | `请分析这张安卓 UNO 游戏截图…` | 用户消息文本（随载体更正为安卓 App；System Prompt 基础段/格式段保持 §6.2 原文冻结） |
| `game.mode` | `"duo"`（实测对局「经典 双人」2v2） | 选择 §6.2 System Prompt 第 9/10 条；solo 可改回 `"solo"` |
| `game.fence` | `[0.0,0.55,1.0,1.0]` | 底部手牌硬围栏（归一化到裁剪画布）；阶段二用实测标定替换 |
| `benchmark.latency_p95_budget_ms` | `2500` | §7.4 阶段一 P95 门槛 |
| `probe.max_tokens` | `192` | 探针 JSON 输出上限（实测仍有个别长循环导致 JSON 未闭合，见 §5） |

---

## 5. 当前验证结论与未完成项

### 5.1 真实游戏截图多模态验证（已实测）

- 数据集：**43 张真实对局画面**（`data/screenshots/game/uno_duo_g01..g43.png`，1706×960，Waydroid App `com.netease.yqyn`）：g01–g27 为 2026-12-17 两局真实对局；g28–g43 为 2026-12-18 被动补采（含高重叠、+4质疑、保留/打出弹窗、同色全出展示、结算等）。另有 9 张非对局 UI 画面在 `data/screenshots/ui/`。**官方标注 43 条**（`annotated_by=human`：36 complete / 7 partial，0 校验错误；来源为助手逐图目视＋用户确认/修正/授权，2026-12-18 写入）。**2026-12-18 已用新 run `runs/game_duo_screening_20261218_v2/` 重跑三档全矩阵（43 张 × original/1024/960 × max_tokens 32/48），下述 §5.2 为最新结果；旧 27 张 run 保留作历史对照。**
- 视觉编码器真实进入：`smoke` 对 g01（我方回合/6 张手牌）描述性提问返回 `绿啦`（与画面大字一致），`prompt_tokens=621`（1024 档）、`wall=499 ms`；动作请求（duo 配置）返回 original `P 580 850`、1024 `P 520 840`、960 `P 500 800`（`logs/smoke_result.json`）。压测服务端日志（`logs/server_game_bench.log`）中三档尺寸分别出现 `decoding image batch 1/1, n_tokens_batch = 1590`（1706×960 原图）/`576`（1024×576）/`510`（960×540），每条请求都经过 `slot encode_mtmd_` 与 `image decoded`（~30–40 ms）。
- 协议解析：`selftest` 26/26 通过（覆盖 P/UP/PC/UPC/C/D/N、首行反引号/多行代码块、越界与围栏降级、失败不转 D）。真实模型输出经 `parse_action` 实际命中 **P** 与 **N(regex_mismatch)** 两类；**D/UP/PC/UPC/C 在真实游戏请求中一次都未由模型产出**（即使画面为抽牌后「保留/打出」弹窗、上家 +2、非己方回合、结算动画等局面）。这是模型在 v1.50 提示下的真实行为，不是解析器遗漏。

### 5.2 真实游戏压测结果（`runs/game_duo_screening_20261218_v2/`，43 张官方标注重跑）

- 样本：43 张对局图 × 3 尺寸 × 2 max_tokens = 258 条识别样本；每变体另有 129 次仅延迟重复（共 774 条）；`--probe` 诊断 258 条；每变体 1 次真实截图预热。配置与旧 run 的 `config_snapshot.json` 完全一致；仅 llama-server 使用 `CACHE_RAM=0` 避免 16GB 主机默认 8GiB prompt cache 峰值（模型/mmproj/上下文/线程/协议未改）。
- 官方真值：43 条全部 `annotated_by=human`（36 complete / 7 partial）；动作类型计分分母 36（7 条 partial 的 `gt_action_kind` 留空，不计分）。选色准确率 `n/a`（无 `gt_action_kind∈{PC,UPC,C}` 且 `gt_color` 明确样本）。

**延迟（ms；基础 N=43，仅延迟 N=129，最大 P95=1676.3 ms）**

| 变体 | 基础 P50 / P95 / P99 / Max | 仅延迟 P50 / P95 / P99 / Max | prompt_tokens 均值 | P95≤2500 |
| :--- | :--- | :--- | --: | :--- |
| original_mt32 | 1562.2 / 1586.0 / 1612.5 / 1619.8 | 1685.1 / 1764.8 / 1807.5 / 1826.9 | 2501 | PASS |
| original_mt48 | 1576.9 / 1676.3 / 1697.1 / 1709.7 | 1618.6 / 1768.2 / 1808.2 / 1815.2 | 2501 | PASS |
| 1024_mt32 | 731.5 / 737.8 / 781.0 / 811.7 | 792.9 / 800.1 / 803.6 / 812.9 | 1487 | PASS |
| 1024_mt48 | 731.9 / 739.1 / 781.9 / 811.6 | 792.4 / 799.1 / 809.0 / 821.2 | 1487 | PASS |
| 960_mt32 | 688.2 / 695.6 / 742.2 / 773.2 | 742.0 / 752.5 / 756.1 / 759.3 | 1421 | PASS |
| 960_mt48 | 686.5 / 695.8 / 736.0 / 764.9 | 741.6 / 752.1 / 759.1 / 770.3 | 1421 | PASS |

- 全部 258 条动作预测与 774 条延迟重复请求 HTTP 200、无 error；`finish_reason=stop` 258/258、`length` 截断 0；`cached_tokens=0`。max_tokens 32 与 48 在全部 129 对样本上原始输出逐字节相同。
- 资源：采样 5,413 次、跨度 1,539.8 s；GPU 4357–4726 MiB；llama-server RSS 811.1–1406.4 MiB（`CACHE_RAM=0`）；无 OOM。旧 27 张 run 使用默认宿主 prompt cache 时 RSS 峰值 8,777 MiB。

**协议 / 动作 / 坐标（官方标注为真值）**

| 变体 | 协议语法合规率 | 截断 | 动作类型准确率 (n=36) | 坐标命中率 (n=6) |
| :--- | --: | --: | --: | --: |
| original_mt32 / mt48 | 100.0% (43/43) | 0 | 16.7% (6/36) | 50.0% (3/6) |
| 1024_mt32 / mt48 | 100.0% (43/43) | 0 | 16.7% (6/36) | 50.0% (3/6) |
| 960_mt32 / mt48 | 90.7% (39/43) | 0 | 11.1% (4/36) | 33.3% (2/6) |

- 全部 258 条动作预测：P=226、D=12、N=20（其中 960 档 `P 481` regex_mismatch=8、显式 N=12）；**UP/PC/UPC/C 一次都没有输出**。
- 官方动作分布（36 确定值）：P=6（g11/g12/g17/g22/g28/g38）、D=3（g05/g09/g19）、N=27；blank=7（g10/g29/g30/g33/g34/g35/g42）。
- 动作类型正确仅来自 6 个 GT P 图（960 为 g11/g17/g28/g38，4 个）；**27 个 GT N 与 3 个 GT D 场景全部被判为 P**，得分 0。坐标命中：original g12/g22/g28、1024 g12/g17/g28、960 g11/g28。
- 960 协议退化仍是 g12/g13/g14/g22 × 2 mt = 8 条 `P 481`（`finish_reason=stop`，非截断）；960 语法合规率 90.7% 只是分母变大，动作准确率反而更低。
- 分桶：original/1024 的 ≤6 桶动作 15.2% (33)、坐标 60.0% (5)，7-9 桶动作 100% (1)、坐标 0% (1)，10-14/>14 各 1 张均 0%；960 ≤6 动作 9.1% (33)、坐标 20.0% (5)，7-9 动作/坐标 100% (1)。高张数样本仍少。

**诊断探针 / 牌面拆解（仅诊断，不进动作决策；mt32=mt48）**

| 指标（§7.4 门槛） | original | 1024 | 960 |
| :--- | --: | --: | --: |
| 探针 JSON 解析率 | 40/43 (93.0%) | 38/43 (88.4%) | 36/43 (83.7%) |
| 顶牌 Top card（≥95%） | 12.1% (33) | 9.7% (31) | 13.3% (30) |
| 有效颜色 Effective color（≥95%） | 47.4% (38) | 41.7% (36) | 45.7% (35) |
| 倒计时 Countdown（≥95%） | 34.2% (38) | 22.2% (36) | 25.7% (35) |
| UI 状态 Scene（≥98%） | 35.0% (40) | 31.6% (38) | 36.1% (36) |
| 手牌张数 len==count | 50.0% (38) | 58.3% (36) | 45.7% (35) |
| 关键手牌 exact（≥95%） | 2.6% (38) | 0.0% (36) | 0.0% (36) |
| 关键手牌 mean recall / precision | 54.4% / 61.9% | 39.7% / 44.9% | 37.7% / 42.7% |

- 30 条探针失败行（original 6、1024 10、960 14，mt32/mt48 重复）均为未闭合 JSON（`hand_cards` 内重复牌名直到 192-token 预算耗尽）。
- 探针输出 scene 仅 `normal`/少量 `draw_penalty`，从未覆盖官方 animation(16)/normal(15)/draw_result(3)/uno_two_cards(2)/challenge_prompt(2)/round_end(2)/other(2)/plus2_stack(1)，属 v1.50 探针四类枚举覆盖缺口。
- 与旧 27 张 run 对比：动作类型 15.4/15.4/7.7% → 16.7/16.7/11.1%，坐标 50/50/25% → 50/50/33.3%，顶牌 10–14.3% → 9.7–13.3%，有效颜色 52–54% → 41.7–47.4%，倒计时 28–42% → 22.2–34.2%，UI 状态 36–38.5% → 31.6–36.1%，关键手牌 exact 0% → 0–2.6%；扩样未改变远未达标结论，详情见 `docs/RESOLUTION_PERFORMANCE_REVIEW_20261218_RERUN.md`。

### 5.3 未完成 / 阻塞与下一步

- **阶段一仍 No-Go / FAIL**：43 条官方标注重跑后，仅 P95≤2.5s 通过；动作类型 16.7%/16.7%/11.1%（要求动作合法率 ≥90%，严格 kind 匹配为可复算替代）、坐标 50%/50%/33.3%（≥98%）、顶牌/有效颜色/倒计时/关键手牌 exact 均远低于 ≥95%、UI 状态 31.6–36.1%（≥98%）。按 PROJECT_SPEC §7「前一阶段未达标不进入下一阶段」，**当前不能推进阶段二/三**。
- **数据规模与覆盖未达 §7.1**：当前 43 张真实对局画面（另有 9 张 UI 画面），去重独立局面仍不足 100–200 张正式验收集。已补：10–14/>14 高重叠、+4 质疑弹窗（g30/g42）、抽牌后保留/打出弹窗（g29/g35）、自定义 2v2 同色全出展示/落堆（g36–g41）、两张/1张 UNO 边界与结算页；仍缺：顶牌 +2 的叠加正例（有/无 +2）、独立四色选色弹窗、抽到万能/+4 的保留/打出弹窗、真实高倍率房结算/胜局结算等。
- **规则边界人工核查未做**：同色全出 4 项边界、`+4` 同色质疑边界、高亮 vs 鼠标悬停语义、点 UNO 后手牌是否位移等属阶段二/前置人工核查，本阶段未验证也未写入 Prompt。
- **UI 协议外状态**：本 App 抽牌后出现「保留 / 打出」弹窗（g10/g29/g35），+4 质疑弹窗（g30/g42）与结算页（g33/g34）亦无 v1.50 对应动作；标注枚举已扩展 scene（`draw_result` / `challenge_prompt` / `round_end` 等），这些记录 `gt_action_kind` 留空为 partial。协议设计建议见 `docs/PROTOCOL_DESIGN_DRAW_RESULT.md`；**冻结协议 v1.50 未修改，待人工确认后再实现**。
- **模型行为**：4B Q4_K_M + v1.50 提示在真实对局画面上仍坍缩为 `P x y`，从未输出 UP/PC/UPC/C；960 固定 4 张图 `P 481` 退化。已按 §6.1 完成单变量 Prompt 调优配对评测（E-20261218-04）：tuned 把动作准确率从 16.7% 提到 72.2%，但仍低于全预测 N 基线 75.0%，P recall 6/6→2/6、D recall 0/3、坐标 50%→16.7%，顶牌/有效颜色/手牌张数/关键手牌/UI 仍远低于门槛；**建议停止本地 4B 路线的 Prompt 迭代，按 §1.3 评估云端非思考极速视觉 API 止损（需另行授权，未调用外部服务）**；**未降低门槛、未伪造数据**。分辨率维度已证实不是充分解法，1024 为速度/合规优先的本地试验档，960 在修复格式退化前不作默认。
- **内存**：本次使用 `CACHE_RAM=0` 将 RSS 控制在约 1.4 GiB；如恢复默认 8 GiB 宿主 prompt cache，旧 run 峰值达 8.77 GiB，16GB 机器长跑前应留意。
- **阶段二/三**（桌面/容器输入控制、6 态状态机、自动化闭环）按范围要求**未实现**。

### 5.4 离线错误分析、三档复核与官方标注结论（2026-12-18 重跑更新）

- **标注进度**：43 条：**36 complete / 7 partial / 0 unannotated / 0 校验错误**；单元测试 **11/11 通过**。
- **最新 run 产物**：`runs/game_duo_screening_20261218_v2/{predictions.jsonl,latency_only.jsonl,probe.jsonl,summary.json,report.md,config_snapshot.json}`；重算报告 `reports/PHASE1_METRICS_AFTER_RERUN_20261218.md`；三档复核 `docs/RESOLUTION_PERFORMANCE_REVIEW_20261218_RERUN.md`；逐图错误分析 `docs/MODEL_ERROR_ANALYSIS_AFTER_RERUN_20261218.md` 与 `runs/model_error_analysis_20261218_v2/`。旧 27 张 run 6 文件哈希保持不变；旧文档 `docs/MODEL_ERROR_ANALYSIS.md`、`reports/PHASE1_METRICS_SNAPSHOT_AFTER_ANNOTATION_20261218.md`、`docs/RESOLUTION_PERFORMANCE_REVIEW_20261217.md` 保留作历史记录。
- **客观要点**：258 条动作预测 P=226、D=12、N=20（regex_mismatch 8）；协议 syntactic 合规 original/1024 100%、960 90.7%（仍为 g12/g13/g14/g22 `P 481`，非截断）；mt32 与 mt48 逐条相同 129/129；探针解析 original 40/43、1024 38/43、960 36/43；30 条探针循环失败均为未闭合 JSON。
- **官方标重点**：动作分布 P=6（g11/g12/g17/g22/g28/g38）/ D=3（g05/g09/g19）/ N=27 / blank=7；27 个 N 与 3 个 D 场景全部预测为 P；6 个正确均为 GT P 图。
- **Go/No-Go**：阶段一量化验收 **No-Go / FAIL**（P95≤2.5s 唯一 PASS；动作/坐标/拆解/UI 状态全部远低于 §7.4 门槛）。按 PROJECT_SPEC §7 硬门槛，**不进入阶段二桌面/容器点击验证或阶段三闭环**。已按 §6.1 完成一次 Prompt 单变量调优（配对报告 `docs/PROMPT_TUNING_AB_20261218.md`：v1.50 16.7% → tuned 72.2%，但 < 全 N 75.0%，D 0/3、关键手牌 exact 2.5%、顶牌 19.4%、有效颜色 31.7%、UI 62.8%、坐标 16.7%）；建议**停止当前本地 4B 路线的 Prompt 迭代**，按 §1.3 评估云端非思考极速视觉 API 止损（需另行授权，未调用外部服务），并按 `docs/DATA_COLLECTION_CHECKLIST.md` 补采新对局/新场景后重新标注与验收。

详细环境、哈希、日志证据见 `docs/ENVIRONMENT.md`；实验记录见 `docs/EXPERIMENT_LOG.md`（E-20261217-01/02/03、E-20261218-01/02/03/04），模板见 `docs/EXPERIMENT_LOG_TEMPLATE.md`。评估可靠性审计见 `docs/EVAL_RELIABILITY_AUDIT_20261218.md`；Prompt 差异见 `docs/PROMPT_DIFF_20261218.md`；配对 A/B 结论见 `docs/PROMPT_TUNING_AB_20261218.md`。
