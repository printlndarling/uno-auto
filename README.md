# uno-auto

面向本机 **Waydroid** 安卓容器内《一起优诺》（`com.netease.yqyn`，1706×960 分辨率，「经典 双人」2v2 模式）的轻量化视觉感知、确定性出牌引擎与受保护执行框架。

> **大文件资产与模型权重**：GGUF 大模型权重与原始/训练数据集随 [Release v1.0-assets](https://github.com/printlndarling/uno-auto/releases/tag/v1.0-assets) 发布，校验与恢复步骤见 [`docs/RELEASE_ASSETS.md`](docs/RELEASE_ASSETS.md)。  
> 历史阶段 1（Qwen3-VL-4B-Instruct 离线视觉与协议验证）冻结规范与基线仍保留在 `PROJECT_SPEC.md` 与 `phase1/` 中。

## 现役生产链路

```text
Waydroid 截帧 (runtime/waydroid_capture.py)
  → 场景门控 (vision_gate/)
  → 轻量化视觉感知与桌台上下文 (track_a_v3/ + table_context/)
  → 确定性规则与出牌决策引擎 (uno_engine/)
  → 受保护执行器与对局生命周期 (runtime/)
```

主入口：`tools/run_uno_agent_waydroid.py`，支持三种模式：
- `dry-run`（默认）：只读观察与规划，绝不发送任何 ADB 点击命令。
- `supervised`：逐回合人工确认（Enter/y 执行、n 跳过、q 退出）。
- `auto`：受防抖、弹窗校验与停机标志保护的自动执行。

## 目录结构

| 目录 / 文件 | 职责分层 | 说明 |
| :--- | :--- | :--- |
| `uno_engine/` | 现役生产核心 | 确定性 UNO 规则引擎、合法候选计算与战术评分 |
| `vision_gate/` | 现役生产核心 | 帧级场景门控（无内部包依赖） |
| `table_context/` | 现役生产核心 | 队友明牌、对手牌数、当前行动位与倒计时 OCR |
| `track_a_v3/` | 现役生产核心 | Track A v3 / v3.1 感知管线与 `+2`/`+4` 状态窗口解析 |
| `runtime/` | 现役生产核心 | Waydroid 抓图、受保护执行器、UI 模板检测、对局追踪与生命周期管理 |
| `config/` | 冻结核心配置 | `waydroid_buttons_1706x960.json`（按钮坐标）、`phase1.toml` |
| `data/annotations/` | 冻结真值 | `annotations.jsonl`（43 张人工标注真值，勿修改） |
| `data/templates/` | 冻结模板 | 结算/准备按钮等 1706×960 PNG 模板（勿修改） |
| `track_a/`、`track_a_v2/` | 训练与标注 | Schema 定义、数据集构建与 YOLO11n / 分类头训练脚本 |
| `tools/` | 工具与入口 | 采集、标注、融合、DeepSeek 预标注、评估与 Agent 主入口 |
| `scripts/` | 环境与实验脚本 | 本地环境检查、模型下载、llama-server 启停与 2026-12-18 评估脚本 |
| `phase1/` | 历史研究底座 | 冻结动作协议解析、坐标映射与评估统计（仍被上层复用） |
| `tests/` | 测试套件 | 32 个 pytest 测试模块（含引擎、视觉、运行时与各阶段回归测试） |
| `docs/`、`reports/` | 文档与报告 | 架构设计、环境记录、评估与错误分析文档 |
| `runs/` | 运行产物 | 仅追踪 Markdown 报告及现役权重（见下方说明） |

## 模型权重说明

### 现役推理必需权重（6 个，保留在仓库 `runs/` 下）
- `runs/track_a_v3_train_20261218/yolo/card_top_yolo.onnx`
- `runs/track_a_v2_train_20261218/yolo/hand_strip_yolo.onnx`
- `runs/track_a_v2_train_20261218/hand_v2/checkpoints/hand_color_best.pt`
- `runs/track_a_v2_train_20261218/hand_v2/checkpoints/hand_symbol_best.pt`
- `runs/track_a_v3_train_20261218/top_v3/checkpoints/top_color_best.pt`
- `runs/track_a_v3_train_20261218/top_v3/checkpoints/top_symbol_best.pt`

### 历史复现权重（建议后续迁往 Release）
- `runs/track_a_v1_train_20261218/{checkpoints,export}/*`
- `runs/track_a_v2_train_20261218/top_v2/checkpoints/*`

### 大模型资产（Release v1.0-assets）
- `Qwen3VL-4B-Instruct-Q4_K_M.gguf`（分片 `part-00` / `part-01`）与 `mmproj-Qwen3VL-4B-Instruct-F16.gguf`
- `data_datasets.tar.gz`、`runs_train_datasets.tar.gz`、`SHA256SUMS`

## 常用命令

```bash
# 只读环境检查
./scripts/check_env.sh

# 运行全仓单元测试（依赖本地数据的用例会自动 skip）
pytest tests -q

# 启动/停止本地 llama-server（阶段 1 离线视觉验证）
./scripts/start_server.sh start
./scripts/start_server.sh stop

# 阶段 1 冒烟测试
./scripts/run_smoke.sh

# 下载 Qwen3-VL-4B-Instruct GGUF 权重并校验 SHA256
./scripts/download_models.sh

# 启动 Waydroid Agent（默认 dry-run，零点击）
python3 tools/run_uno_agent_waydroid.py
```

## 冻结资产声明

以下文件为项目冻结基线，日常清理与重构不得修改或删除：
- `PROJECT_SPEC.md`
- `data/annotations/annotations.jsonl`
- `data/templates/*.png`
- `config/waydroid_buttons_1706x960.json`

## 已知待办与后续规划

- 补充根目录 `LICENSE` 及第三方权重（如 Ultralytics YOLO11n、Qwen3-VL）再分发与合规说明。
- 将 `runtime/waydroid_capture.py` 与 `tools/capture_track_a.py` 中的默认 ADB 地址及 `table_context/extractor.py` 等处的本机路径改为环境变量/相对路径配置。
- 将 `runs/` 中 6 个历史 v1/`top_v2` 权重迁往 GitHub Release，并在本地按需评估 `git filter-repo` 历史瘦身。
- 解除 `runtime` 与 `track_a_v3` 的双向循环依赖，补齐 `pyproject.toml` 与 CI 工作流。
