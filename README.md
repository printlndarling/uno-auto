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
├── docs/                   # 核心设计、Schema、评审与实验记录（已清理 8 份过时草稿）
├── archive/                # 历史归档报告说明（含原 reports/ 迁入内容）
├── legacy/                 # 历史兼容说明与后续迁移计划
├── uno_engine/             # 现役核心：规则与出牌决策引擎
├── runtime/                # 现役核心：Waydroid 采集、控制与运行时循环
├── vision_gate/            # 现役核心：OpenCV 视觉门控
├── table_context/          # 现役核心：牌桌上下文状态跟踪
├── track_a_v3/             # 现役核心：v3 视觉管线（YOLO + 颜色/符号分类）
├── phase1/                 # 共享旧包（仍被 20 个文件导入，详见 legacy/README.md）
├── track_a/                # 共享旧包（仍被 22 个文件导入，详见 legacy/README.md）
├── track_a_v2/             # 共享旧包（仍被 7 个文件导入，详见 legacy/README.md）
├── runs/                   # 仅保留 6 个现役推理权重及剩余阶段历史记录
├── tools/                  # 采集、标注、评测与阴影模式脚本（已清理 7 个一次性 phase 脚本）
├── scripts/                # 环境检查、模型下载、服务启动与评测脚本
├── tests/                  # pytest 单元与回归测试
├── PROJECT_SPEC.md         # 历史阶段规范基线（当前仍保留在根目录）
└── pyproject.toml          # 工程元信息、依赖分组及 pytest/ruff 配置
```

## 现役推理权重（保留在 `runs/`）

仓库内仅保留以下 **6 个现役 v3/v2 推理权重**（此前 9 个纯重复/中间/底模权重及 6 个历史 v1/`top_v2` 权重已全部清理）：

- `runs/track_a_v3_train_20261218/yolo/card_top_yolo.onnx`
- `runs/track_a_v2_train_20261218/yolo/hand_strip_yolo.onnx`
- `runs/track_a_v2_train_20261218/hand_v2/checkpoints/hand_color_best.pt`
- `runs/track_a_v2_train_20261218/hand_v2/checkpoints/hand_symbol_best.pt`
- `runs/track_a_v3_train_20261218/top_v3/checkpoints/top_color_best.pt`
- `runs/track_a_v3_train_20261218/top_v3/checkpoints/top_symbol_best.pt`

大型 VLM 资产与历史数据集压缩包存放在 Release [`v1.0-assets`](https://github.com/printlndarling/uno-auto/releases/tag/v1.0-assets)。

## 工程配置与后续待办

- 依赖安装与配置参见 `pyproject.toml`（可选分组：`inference`、`train`、`dev`）。
- 建议在本地配置 GitHub Actions CI（`.github/workflows/ci.yml` 因 Token 权限限制未由自动化写入）。
- 请在本地补充 `LICENSE` 文件（注意 YOLO11n 为 AGPL-3.0）。
- `phase1/`、`track_a/`、`track_a_v2/` 仍被现役代码与测试跨包引用，建议在具备本地 Python/`pytest` 环境的 IDE 中统一迁入 `legacy/` 并批量更新 `import`。
