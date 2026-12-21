# 环境与部署记录（2026-12-17）

## 1. 硬件与系统（只读检查，`scripts/check_env.sh`）

| 项 | 值 |
| :--- | :--- |
| OS | Ubuntu 26.04.1 LTS (resolute) |
| 内核 | 7.0.0-48-generic #48-Ubuntu SMP PREEMPT_DYNAMIC x86_64 |
| CPU | 13th Gen Intel Core i7-13650HX，20 逻辑核 |
| GPU | NVIDIA GeForce RTX 5060 Laptop GPU |
| 显存 | 8151 MiB 总（`nvidia-smi`）；CUDA runtime 可见 7767 MiB；compute capability 12.0 |
| 驱动 | 620.70.06，CUDA UMD 13.5 |
| 桌面 | GNOME Shell 50.1，Wayland（`XDG_SESSION_TYPE=wayland`），XWayland `DISPLAY=:0`，物理分辨率 3840×2400 |
| 内存 | 15183 MiB 总量（≈14.8 GiB）；swap 19 GiB；部署前 `free` 可用约 4.0 GiB，压测后可用约 5.6 GiB |
| 磁盘 | `/dev/nvme0n1p2` 294G，部署前可用 147G，完成后可用约 138G |
| 系统 Python | `/usr/bin/python3` 3.14.4（无 pip） |
| 构建工具 | cmake 4.2.3、g++ 15.2.0、make、git、curl、ffmpeg |
| 系统 CUDA | **不存在**：无 nvcc、无 `/usr/local/cuda*`；未运行任何 `sudo`、apt 安装或驱动/桌面修改 |

## 2. 独立项目环境

- 项目目录：`/home/darling/projects/uno-auto`（独立于系统 Python；未使用 `--system-site-packages`）。
- 虚拟环境：`venv/`（`python3 -m venv venv`），pip 26.3.1。
- 依赖：`pillow==13.0.0`、`numpy==2.5.5`、`requests==2.34.2`（及其传递依赖）。
- 未删除、未修改用户已有文件；仅在项目目录内新建文件。

## 3. 本地 CUDA 13.5 工具链（无 sudo）

系统无 nvcc，因此从 NVIDIA 官方 redistributable（`https://developer.download.nvidia.com/compute/cuda/redist/`，清单 `redistrib_13.5.0.json`）下载组件归档，解包并拼装成 CUDA toolkit 目录结构 `tools/cuda-13.5.0/`（2.1 GB）。所有归档 SHA256 与官方清单逐一匹配：

| 组件 | 版本 | 归档 SHA256（与官方清单一致） |
| :--- | :--- | :--- |
| cuda_nvcc | 13.5.37 | `ac41262734f3c62cd75a502081cfae093b03b846d7f9274d8b1eb41f83209b96` |
| cuda_cudart | 13.5.37 | `26ca1b8963ce1b73e0e77113c711730545cacaaee7233c0526477d96d4c621fe` |
| cuda_crt | 13.5.37 | `0df5c0ca27392152f370751c82b27ff1ab67661e4810cfc7248e2e03479c9ae0` |
| cccl | 13.3.5.0.6 | `5139f641e72df6b0c64ee9e68cabaeafa9a5e36a4b1f7d370a1dc0dac62dd72f` |
| libcublas | 13.10.0.20 | `6da2dd456733bc45235e344a6e6aab3e8f43fb775a835c5dc432f4a1fc9f93d2` |
| libnvjitlink | 13.5.37 | `0b864b178368f295f01d80a4744013833fe0a6beeb67e5390dcda1070dd91cdf` |
| libnvvm | 13.5.37 | `8dd4866e387f0ce2259e8dcc91bebdbb59f84c6d4505b3bba46ae91b9a11dd16` |
| cuda_nvml_dev | 13.5.37 | `ee538298c74e566b5bdcc1f5960adb1ef4735d7619f14b365740866543a62260` |

`nvcc --version` → `Cuda compilation tools, release 13.5, V13.5.37`。
最小 CUDA 测试程序（`-arch=sm_120`，链接本地 `libcudart`）实际运行输出：
`devices=1 name=NVIDIA GeForce RTX 5060 Laptop GPU cc=12.0 smem/block=49152 vram=7768MB`。

## 4. llama.cpp 固定版本与构建

- 选择依据：`ggml-org/llama.cpp` 当日 nightly release **b13409**（发布 2026-12-17T05:23:33Z），其 `target_commitish` 为 **`e2dd959dea2a65f86019e6e99ad0c593d58eded1`**；源码含 `src/models/qwen3vl.cpp`、`tools/mtmd/models/qwen3vl.cpp`、`conversion/qwen3vl.py`。同 tag 官方还提供 `llama-b13409-bin-ubuntu-cuda-13.5-x64.tar.gz`（说明该 commit 的 CUDA 13.5 构建路径已被上游使用），但本项目按要求从源码自行编译。
- 源码归档：`tools/downloads/llama.cpp-e2dd959.tar.gz`，SHA256 `d054023680e69954b39a2a1967a8a5c5211a46587f62c22952a61be48c2bc0d3`。
- `llama-server --version`：`version: 1.2.0-dev (build 0, commit unknown)`，`built with GNU 15.2.0 for Linux x86_64`（源码 tarball 无 `.git`，故 build commit 显示 unknown；commit 由归档 SHA256 与固定 tarball URL 保证）。
- 编译配置：`GGML_CUDA=ON`、`CMAKE_CUDA_ARCHITECTURES=120`（CMake 自动改为 `120a`）、`GGML_NATIVE=ON`、`LLAMA_CURL=OFF`、`LLAMA_BUILD_TESTS=OFF`、`LLAMA_BUILD_EXAMPLES=OFF`、`LLAMA_BUILD_SERVER=ON`，可执行文件链接参数补充 `-L…/lib -Wl,-rpath,… -Wl,--no-as-needed -lcudart -lcublas -lcublasLt -Wl,--as-needed`（解决共享 `libggml-cuda.so` 传递依赖未解析）。
- 构建过程中两次失败与修复：① 缺 `nvml.h` → 补官方 `cuda_nvml_dev` 组件；② 最终链接未带 cudart/cublas → 上述 linker flags。最终 `BUILD_EXIT=0`。
- 产物：`build/bin/llama-server`、`build/bin/llama-mtmd-cli`。
- 一键复现：`scripts/build_llama_cuda.sh`。

## 5. 模型来源与完整性

- HF 仓库：`Qwen/Qwen3-VL-4B-Instruct-GGUF`，repo commit `1cd86afb9a95c410a6038ab3b40d8b578c892266`。
- 下载途径：Hugging Face 经本机代理仅约 90 KB/s；ModelScope 同名仓库 `Qwen/Qwen3-VL-4B-Instruct-GGUF`（master）实测约 12 MB/s，且其 API 返回的 `Sha256` 与 HF LFS `x-linked-etag` 完全一致，故实际由 ModelScope 下载。未运行任何模型仓库内的代码。

| 文件 | 字节数 | HF LFS SHA256 | ModelScope Sha256 | 本地 sha256sum |
| :--- | --: | :--- | :--- | :--- |
| `Qwen3VL-4B-Instruct-Q4_K_M.gguf` | 2,497,281,664 | `66358cb18bb6b3b1b6675aa412c7a88ef01d228f481184d13668e5201c730a0a` | 同左（前 16 位 `66358cb18bb6b3b1`） | 一致 |
| `mmproj-Qwen3VL-4B-Instruct-F16.gguf` | 836,180,256 | `256f3a43bd4205ffef48d6b92715e1e70b5b0e9aef06522584967513a9985331` | 同左（前 16 位 `256f3a43bd4205ff`） | 一致 |

其他可用文件（未下载）：`Qwen3VL-4B-Instruct-F16.gguf`（8,051,286,144 B）、`Qwen3VL-4B-Instruct-Q8_0.gguf`（4,280,406,144 B）、`mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf`（453,974,304 B，显存吃紧时的降级备份，见 spec §6.1）。

## 6. 启动与加载日志证据（`logs/server.log`）

启动命令（`scripts/start_server.sh`）：
```
build/bin/llama-server -m models/Qwen3VL-4B-Instruct-Q4_K_M.gguf \
  --mmproj models/mmproj-Qwen3VL-4B-Instruct-F16.gguf --alias qwen3-vl-4b-instruct-q4_k_m \
  --host 127.0.0.1 --port 8080 -ngl 99 -c 4096 -t 8 -np 1 -lv 4
```
关键日志行：
```
common_params_print_info:   - CUDA0   : NVIDIA GeForce RTX 5060 Laptop GPU (7767 MiB, 7644 MiB free)
system_info: ... CUDA : ARCHS = 1200 | USE_GRAPHS = 1 | ... NATIVE_FP8 = 1 | BLACKWELL_NATIVE_FP4 = 1
[mtmd] estimated worst-case memory usage of mmproj is 1144.84 MiB
load_tensors: offloading output layer to GPU
load_tensors: offloading 35 repeating layers to GPU
load_tensors: offloaded 37/37 layers to GPU
load_tensors:   CPU_Mapped model buffer size =   304.28 MiB
load_tensors:        CUDA0 model buffer size =  2375.91 MiB
llama_kv_cache:      CUDA0 KV buffer size =   576.00 MiB  (4096 cells, 36 layers)
sched_reserve:      CUDA0 compute buffer size =   145.90 MiB
resolve_fused_ops: Flash Attention enabled
mtmd_model_loader: model name:   Qwen3Vl 4b Instruct
mtmd_backends: using CUDA0 backend
get_dummy_batch: warmup with image size = 1472 x 1472
mtmd_context:      CUDA0 compute buffer size =   322.49 MiB
mtmd_context:        CPU compute buffer size =    24.93 MiB
```
启动告警（未阻断）：
```
W load_hparams: Qwen-VL models require at minimum 1024 image tokens to function correctly on grounding tasks
W load_hparams: if you encounter problems with accuracy, try adding --image-min-tokens 1024
W load_hparams: image max tokens is capped to 2116 by default, the model supports up to 4096
```
服务信息：`/v1/models` → architecture input modalities `["text","image","video"]`，`n_params=4022468096`，`ftype=Q4_K - Medium`，`capabilities: completion, multimodal`；`/props` → `modalities.vision=true`。

## 7. 多模态真实请求验证（真实游戏截图 — Waydroid 安卓 App）

> 2026-12-17 用户更正：目标载体不是微信小程序，而是已安装在本机 Waydroid 里的安卓 App `com.netease.yqyn`。第 1–6 节的桌面/启动验证仍有效（部署冒烟），但第 7 节起改为真实游戏截图。早期 WeChat 桌面尝试已废弃，不再作为数据来源；`data/screenshots/raw/` 仅保留两张早期桌面验证图（非游戏画面、不计入数据集）。

### 7.1 真实游戏截图的来源与采集

- 容器：Waydroid（Android），`sudo -n waydroid shell` 免密可用（仅容器内命令，非系统级改动）。唯一第三方应用包 `com.netease.yqyn`；前台 Activity `com.netease.yqyn/com.netease.ntunisdk.unisdk4UnityPlugin.AndroidPlugin`。
- 屏幕：`wm size` 1706×960，density 213。`screencap -p` 产出 1706×960 RGBA PNG，整图即纯游戏画布（无窗口边框，crop 留空）。
- 采集命令（只读截屏；`waydroid shell` 的 argparse 不接受以 `-` 开头的选项，故用 stdin 传入命令）：
  ```bash
  echo 'screencap -p /data/local/tmp/uno_shot.png' | sudo -n waydroid shell sh
  sudo -n waydroid shell cat /data/local/tmp/uno_shot.png > data/screenshots/game/uno_duo_gXX.png
  sudo -n chown darling:darling data/screenshots/game/uno_duo_gXX.png
  ```
- 对局模式：两局均为「经典 双人」（2v2：上方为队友明牌区，左右为对手；结算页文字「经典 双人」），故 `config/phase1.toml` 的 `game.mode="duo"`。
- 助手仅为进入对局做过少量人工点按导航（`echo 'input tap X Y' | sudo -n waydroid shell sh`：选经典模式→开始→匹配）；**项目代码中没有任何点击/自动出牌/托管逻辑**。对局过程由真人玩家/其他玩家与游戏自身超时托管机制推进，助手只被动截屏。
- 数据集：
  - 对局画面 27 张：`data/screenshots/game/uno_duo_g01.png` … `uno_duo_g27.png`（不同手牌数 1–7 张、顶牌/有效色/回合/弹窗/动画/结算前等；具体画面描述见 `docs/annotation_review_sheet.md` 的“助手目视预读”列，非真值）。
  - 非对局 UI 画面 9 张：`data/screenshots/ui/uno_duo_u01..u09*.png`（大厅选模式、经典双人大厅、开局 VS 倒计时、手牌分结算遮罩、胜利动画、双人结算页）；**暂不计入动作数据集**，也不在 `screenshots` 配置路径下。

### 7.2 冒烟（`logs/smoke_result.json` / `logs/smoke_game_play1.json`，duo 配置，输入 g01）

| 请求 | 输出 | prompt_tokens | wall |
| :--- | :--- | --: | --: |
| 感知提问（1024 档：“描述最显眼的中文文字”） | `绿啦`（画面中央大字，正确） | 621 | 499 ms |
| original × mt32 / mt48 | `P 580 850`（crop 989,815） | 2501 | 1585 / 1586 ms |
| 1024 × mt32 / mt48 | `P 520 840`（crop 887,806） | 1487 | 817 / 784 ms |
| 960 × mt32 / mt48 | `P 500 800`（crop 852,767） | 1421 | 674 / 738 ms |

（`original` 的发送尺寸为 1706×960 原图；crop 坐标按 §5.3 公式 `round((x/1000)*(W-1))` 换算。更早的桌面冒烟结果存档在 `logs/smoke_desktop_result.json`，不属于真实游戏数据。）

### 7.3 视觉编码器进入证据（压测服务端日志 `logs/server_game_bench.log`）

- 每次请求均有 `slot encode_mtmd_: id 0 | task … | encoding mtmd batch from idx = …, n_chunks = 1` → `decoding image batch 1/1, n_tokens_batch = …` → `image decoded (batch 1/1) in ~30–40 ms`。
- 三档输入对应的图像 token 数（`n_tokens_batch` 出现次数，含预热/重复/探针与少量冒烟请求）：
  - original（1706×960）→ `1590`（274 次）
  - 1024（1024×576）→ `576`（275 次）
  - 960（960×540）→ `510`（274 次）
  - 另有 `640`（早期 1024×640 桌面图）、`2048` 等历史条目。
- 全日志无 `error` / `out of memory` / `failed to allocate`。压测结束前该日志已另存为 `logs/server_game_bench.log`（随后为释放宿主 prompt cache 重启了 llama-server，新日志为 `logs/server.log`）。

## 8. 显存 / RAM 采样

### 8.1 真实游戏压测（`logs/mem_game_bench.log`，`scripts/sample_resources.sh` 每 0.25 s 采样）

- 采样区间：3474 点 / 982.4 s（覆盖 816 次 bench 请求：6 次预热 + 162 识别 + 486 仅延迟 + 162 探针）。

| 指标 | 值 |
| :--- | :--- |
| GPU 显存（nvidia-smi memory.used） | min 4549 / max 4549 MiB（全程恒定；总显存 8151 MiB，空闲 4357 MiB） |
| llama-server VmRSS | min 1394.0 MiB / **max 8777.2 MiB**（8,987,852 kB；RssAnon ≈ 8.2 GiB） |
| RSS 趋势 | 启动采样时 1394 MiB → 约 68 s 内升至 ~8.3 GiB，之后在 7.5–8.5 GiB 波动至结束 |
| 原因 | llama-server 上游宿主 prompt cache 默认上限 8192 MiB（`--cache-ram` 默认 8192）；服务端日志反复出现 `W srv alloc: - making room for prompt cache entry, removing oldest entry (size = 301.972 MiB / 97.470 MiB / 88.187 MiB)`。属缓存占用而非无界泄漏 |
| 压测结束时系统内存 | `free -m`: total 15183, used 13488, free 356, buff/cache 2535, available 1694 MiB；`/proc/meminfo` MemAvailable ≈ 1773 MiB |
| swap | total ~20 GiB，used ~9.07 GiB（编译期已累积；未测压测期间 swap 增量） |
| 重启 llama-server 后空闲 | RSS 1,048,016 kB = **1023.4 MiB**；nvidia-smi 4357 MiB；MemAvailable 9890 MiB |
| 无 OOM | 压测进程退出码 0，服务端无错误；系统未出现 OOM kill |

- 说明：全系统 MemAvailable 未逐点采样（只采样了 llama-server RSS）；压测后一次 `free -m` 显示 available 1694 MiB，属于 16GB 机器上运行约 8.5 GiB 宿主缓存时的实际内存压力。
- 可选缓解：`scripts/start_server.sh` 新增 `CACHE_RAM` 环境变量（如 `CACHE_RAM=0` 传 `--cache-ram 0`，或给较小 MiB 上限）。默认不设置，保持上游 8192；本次数据均为默认条件下的结果。

### 8.2 早期桌面冒烟（对照）

`logs/mem_bench.log`：519 点，VRAM min=max=4549 MiB，RSS 2522–3148 MiB；压测后 `free -m` available 5653 MiB。早期 `docs/ENVIRONMENT.md` 记录的空闲 RSS 0.73–1.03 GiB 与重启后实测 1023 MiB 一致。

### 8.3 43 张全矩阵重跑资源采样（`logs/mem_game_duo_20261218_v2.log`，2026-12-18）

- 服务：重启 llama-server，仅增设 `CACHE_RAM=0`（`--cache-ram 0`），模型/mmproj/上下文/线程/GPU 层数/协议均未改；`config/phase1.toml` 与旧 run 的 `config_snapshot.json` 完全一致（SHA256 `0f13c88af4cbe5618caed842bdcd6093c1e1fc3a0c5f3d925940260e5e8c57dd`）。
- 采样区间：5,413 点 / 1,539.8 s（约 25.7 min），覆盖 43 张 × 6 变体动作预测 258 条、仅延迟 774 条、探针 258 条及预热。
- GPU 显存：4357–4726 MiB；llama-server VmRSS：811.1–1406.4 MiB（`--cache-ram 0` 不再出现 ~8.8 GiB 宿主缓存峰值）；无 OOM；服务健康检查 `{"status":"ok"}`；结束后 MemAvailable ≈ 8,395,296 kB。
- 服务端日志：`logs/server_game_duo_20261218_v2.log`（GPU RTX 5060、37/37 层 offload、CUDA0 视觉编码器）；采样日志 `logs/mem_game_duo_20261218_v2.log`。

## 9. 延迟数据（真实游戏截图，初筛规模，非验收）

`runs/game_duo_screening_20261217_v1/`：27 张图，6 变体，每变体 27 条基础识别样本 + 81 条仅延迟重复（合计 N=108/变体 ≥100 采样），每变体 1 次预热（不计时），`cache_prompt=false`（`cached_tokens` 全为 0）。

| 变体 | 基础 N=27 P50 / P95 / P99 / Max (ms) | 仅延迟 N=81 P50 / P95 / P99 / Max (ms) | sent 尺寸 | prompt_tokens 均值 | P95≤2500 |
| :--- | :--- | :--- | :--- | --: | :--- |
| original_mt32 | 1708.9 / 1785.4 / 1804.6 / 1806.2 | 1726.9 / 1744.2 / 1756.5 / 1758.0 | 1706×960 | 2501 | PASS |
| original_mt48 | 1726.7 / 1771.1 / 1828.1 / 1846.8 | 1748.5 / 1773.5 / 1774.8 / 1776.0 | 1706×960 | 2501 | PASS |
| 1024_mt32 | 716.1 / 735.7 / 794.9 / 814.7 | 778.3 / 783.0 / 794.2 / 804.1 | 1024×576 | 1487 | PASS |
| 1024_mt48 | 715.6 / 722.9 / 783.8 / 805.0 | 778.9 / 784.3 / 793.5 / 799.5 | 1024×576 | 1487 | PASS |
| 960_mt32 | 683.1 / 690.6 / 751.6 / 772.8 | 739.0 / 748.7 / 756.5 / 758.3 | 960×540 | 1421 | PASS |
| 960_mt48 | 682.8 / 696.1 / 753.9 / 773.0 | 738.0 / 746.9 / 753.5 / 759.3 | 960×540 | 1421 | PASS |

服务端拆分（基础请求）：prompt_ms P50/P95 = original_mt32 1374.9/1384.7、original_mt48 1389.4/1402.5、1024_mt32 573.8/577.5、1024_mt48 573.9/578.8、960_mt32 543.6/548.8、960_mt48 544.1/547.9；predicted_ms P50/P95 ≈ 115–124 ms。所有 648 条延迟记录 HTTP 200、无 error；最慢单次 1846.8 ms（original_mt48 基础样本）；P95 全部 ≤ 2500 ms。

协议层（非准确率）：162 条识别样本中 P 154、N(regex_mismatch) 8（960 档 4 张图 × 2 个 mt 输出 `P 481`，finish_reason=stop、6 tokens）；`finish_reason=length` 0 条；max_tokens 32 与 48 输出完全一致。`--probe` 162 条中 150 条可解析 JSON（original 26/27、1024 25/27、960 24/27 × 2 个 mt），失败均为重复循环输出导致 192-token 截断、JSON 未闭合（g21 各变体；g20 在 ≤1024；g03 在 960）。

### 9.1 43 张全矩阵重跑（正式验收口径，`game_duo_screening_20261218_v2`）

`runs/game_duo_screening_20261218_v2/`：43 张 × 3 分辨率 × 2 max_tokens = 258 条动作预测；每变体 129 条仅延迟重复（共 774 条）；258 条探针；每变体 1 次预热；`--extra-latency 3`、`--probe`、`temperature=0`、`cache_prompt=false`（`cached_tokens` 全 0）。完整表见 `docs/RESOLUTION_PERFORMANCE_REVIEW_20261218_RERUN.md` 与 `reports/PHASE1_METRICS_AFTER_RERUN_20261218.md`。

| 变体 | 基础 N=43 P50 / P95 / P99 / Max (ms) | 仅延迟 N=129 P50 / P95 / P99 / Max (ms) | prompt_tokens 均值 | P95≤2500 |
| :--- | :--- | :--- | --: | :--- |
| original_mt32 | 1562.2 / 1586.0 / 1612.5 / 1619.8 | 1685.1 / 1764.8 / 1807.5 / 1826.9 | 2501 | PASS |
| original_mt48 | 1576.9 / 1676.3 / 1697.1 / 1709.7 | 1618.6 / 1768.2 / 1808.2 / 1815.2 | 2501 | PASS |
| 1024_mt32 | 731.5 / 737.8 / 781.0 / 811.7 | 792.9 / 800.1 / 803.6 / 812.9 | 1487 | PASS |
| 1024_mt48 | 731.9 / 739.1 / 781.9 / 811.6 | 792.4 / 799.1 / 809.0 / 821.2 | 1487 | PASS |
| 960_mt32 | 688.2 / 695.6 / 742.2 / 773.2 | 742.0 / 752.5 / 756.1 / 759.3 | 1421 | PASS |
| 960_mt48 | 686.5 / 695.8 / 736.0 / 764.9 | 741.6 / 752.1 / 759.1 / 770.3 | 1421 | PASS |

全部 258 条动作预测与 774 条延迟重复 HTTP 200、error 0；`finish_reason=stop` 258/258、length 0；mt32/mt48 原始输出 129/129 对逐字节相同。

## 10. 数据集、标注状态与已知限制

- 官方标注（2026-12-18 更新）：`data/annotations/annotations.jsonl` 43 条均为 `annotated_by=human`（**36 complete / 7 partial**：g10/g29/g35 draw_result、g30/g42 challenge_prompt、g33/g34 round_end，0 校验错误）。g01–g27 经助手目视复核＋用户确认后写入（备份 `logs/annotations_backup_before_confirmation_20261218_113332.jsonl`）；g28–g43 经用户逐项确认/修正后写入（备份 `logs/annotations_backup_before_g28_confirmation_20261218_154017.jsonl`）；详见 `docs/EXPERIMENT_LOG.md` E-20261218-01/02。
- 最新三档官方标注结果（43 张，`game_duo_screening_20261218_v2`）见 `reports/PHASE1_METRICS_AFTER_RERUN_20261218.md`、`docs/RESOLUTION_PERFORMANCE_REVIEW_20261218_RERUN.md` 与 `docs/MODEL_ERROR_ANALYSIS_AFTER_RERUN_20261218.md`：动作类型 16.7% (original/1024) / 11.1% (960)、坐标命中 50% / 33.3%、探针解析 93.0% / 88.4% / 83.7%、顶牌 9.7–13.3%、有效颜色 41.7–47.4%、倒计时 22.2–34.2%、UI 状态 31.6–36.1%、关键手牌 exact 0–2.6%，均未达 §7.4 门槛 → 阶段一 **No-Go / FAIL**，不进入阶段二/三；选色因无 PC/UPC/C 样本仍 n/a。
- 历史 27 张结果见 `reports/PHASE1_METRICS_SNAPSHOT_AFTER_ANNOTATION_20261218.md` 与 `docs/RESOLUTION_PERFORMANCE_REVIEW_20261217.md`（已保留并标注被取代）。
- `docs/annotation_review_sheet.md` 是旧复核辅助（曾含预读错误，明确不是真值）；正式结论只用官方 `annotations.jsonl`。
- 规模与覆盖不足（相对 §7.1）：43 张对局画面来自 2026-12-17/18 多局，含连续帧/动画帧（g12≈g22、g15≈g26 等）；独立局面仍远未达到 100–200 张验收集。g28–g43 已补：高重叠（9/13/15 张）、抽牌后「保留/打出」弹窗（g29/g35）、+4 质疑弹窗（g30/g42）、自定义 2v2 同色全出展示/落堆（g36–g41）、UNO 边界与结算页；仍缺：有/无 +2 的 +2 叠加正例、独立四色选色弹窗 `color_select`、抽到万能/+4 的保留/打出弹窗、真实高倍率/胜局结算、残局 ≤30 s 且轮到我方等。本 App 独有的抽牌后「保留/打出」弹窗与 +4 质疑/结算在 v1.50 协议中无对应动作，相关记录 `gt_action_kind` 留空为 partial。
- 模型行为（官方标注对照，43 张最新）：真实对局输出仍坍缩为 `P x y`（258 条中 P=226、D=12、N=20；960 另有 8 条 `P 481` 格式退化，固定 g12/g13/g14/g22 × 2 mt），从未产出 UP/PC/UPC/C；动作类型准确率 16.7%/16.7%/11.1%，27 个 GT N 与 3 个 GT D 场景全部被误判为 P（见 `docs/MODEL_ERROR_ANALYSIS_AFTER_RERUN_20261218.md`）。
- 尚未验证的 §7.1 人工前置核查：窗口/画布比例（本 App 已记录 1706×960）、高亮 vs 悬停、同色全出 4 项边界、+4 质疑边界、UNO 位移、+2 罚牌 UI 等。
- 未做任何阶段二/三内容（无自动点击、无状态机、无挂机）；未修改系统驱动/CUDA/桌面配置，未删除用户文件；`sudo` 仅用于 Waydroid 容器内命令（`waydroid shell`）与读取/转存截图权限。
