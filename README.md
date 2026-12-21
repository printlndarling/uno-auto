# uno-auto

面向 Waydroid 桌面环境的 UNO 自动视觉识别与决策代理项目。

## 现役生产链路

`runtime/` → `vision_gate/` → `table_context/` → `track_a_v3/` → `uno_engine/`

现役推理所需的 6 个模型权重保留在 `runs/` 下（详见下方说明），运行依赖的按钮坐标与模板保留在 `config/waydroid_buttons_1706x960.json` 和 `data/templates/`。

## 目录结构

```text
uno-auto/
├── config/                 # 运行配置（含 waydroid_buttons_1706x960.json）
├── data/                   # 标注数据与模板（含 data/templates/ 与 annotations.jsonl）
├── docs/                   # 核心设计、Schema、评审与实验记录
├── archive/                # 历史归档报告说明
├── legacy/                 # 已迁移旧包：phase1/、track_a/、track_a_v2/（兼容转发见 legacy/README.md）
├── uno_engine/             # 现役核心：规则与出牌决策引擎（protocol.py 为共享动作协议）
├── runtime/                # 现役核心：Waydroid 采集、控制与运行时循环
├── vision_gate/            # 现役核心：OpenCV 视觉门控
├── table_context/          # 现役核心：牌桌上下文状态跟踪
├── track_a_v3/             # 现役核心：v3 视觉管线（YOLO + 颜色/符号分类）
├── runs/                   # 仅保留 6 个现役推理权重及历史阶段报告/摘要
├── tools/                  # 采集、标注、评测与阴影模式脚本
├── scripts/                # 环境检查、模型下载、服务启动与评测脚本
├── tests/                  # pytest 单元与回归测试
└── pyproject.toml          # 工程元信息、依赖分组及 pytest/ruff 配置
```

`legacy/phase1/`、`legacy/track_a/`、`legacy/track_a_v2/` 仅用于历史工具、数据构建和回归测试；现役推理链路依赖的通用协议/预处理/模型工具已抽离到 `uno_engine/protocol.py` 和 `track_a_v3/`。`runtime/` 不再导入 `track_a_v3/`（采集 + v3 benchmark 位于 `track_a_v3/capture_benchmark.py`），两者保持单向依赖。

## 现役推理权重（保留在 `runs/`）

仓库内仅保留以下 **6 个现役 v3/v2 推理权重**：

- `runs/track_a_v3_train_20261218/yolo/card_top_yolo.onnx`
- `runs/track_a_v2_train_20261218/yolo/hand_strip_yolo.onnx`
- `runs/track_a_v2_train_20261218/hand_v2/checkpoints/hand_color_best.pt`
- `runs/track_a_v2_train_20261218/hand_v2/checkpoints/hand_symbol_best.pt`
- `runs/track_a_v3_train_20261218/top_v3/checkpoints/top_color_best.pt`
- `runs/track_a_v3_train_20261218/top_v3/checkpoints/top_symbol_best.pt`

大型 VLM 资产与历史数据集压缩包存放在 Release [`v1.0-assets`](https://github.com/printlndarling/uno-auto/releases/tag/v1.0-assets)。

## 工程配置

- 依赖安装与配置参见 `pyproject.toml`（可选分组：`inference`、`train`、`dev`）。
- CI 配置见 `.github/workflows/ci.yml`（Python 3.12，`compileall` + `ruff` + `pytest --collect-only`）。
- 请在本地补充 `LICENSE` 文件（注意 YOLO11n 为 AGPL-3.0）。
