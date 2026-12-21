# uno-auto

面向本机 **Waydroid** 安卓容器内《一起优诺》（`com.netease.yqyn`，1706×960 分辨率，「经典 双人」2v2 模式）的轻量化视觉感知、确定性出牌引擎与受保护执行框架。

> **大文件资产与模型权重**：GGUF 大模型权重与原始/训练数据集随 [Release v1.0-assets](https://github.com/printlndarling/uno-auto/releases/tag/v1.0-assets) 发布，校验与恢复步骤见 [`docs/RELEASE_ASSETS.md`](docs/RELEASE_ASSETS.md)。  
> 历史阶段 1（Qwen3-VL-4B-Instruct 离线视觉与协议验证）冻结规范与基线保留在 `PROJECT_SPEC.md` 与 `phase1/` 中。

## 现役生产链路

```text
Waydroid 截帧 (runtime/waydroid_capture.py)
  → 场景门控 (vision_gate/)
  → 轻量化视觉感知与桌台上下文 (track_a_v3/ + table_context/)
  → 确定性规则与出牌决策引擎 (uno_engine/)
  → 受保护执行器与对局生命周期 (runtime/)
```

主入口：`tools/run_uno_agent_waydroid.py`（`dry-run` 默认零点击 / `supervised` / `auto`）。

## 目录结构

| 目录 / 文件 | 职责分层 | 说明 |
| :--- | :--- | :--- |
| `uno_engine/`、`runtime/`、`vision_gate/`、`table_context/`、`track_a_v3/` | 现役生产核心 | 规则引擎、受保护执行器、场景门控、桌台上下文与 v3.1 感知管线 |
| `config/`、`data/annotations/`、`data/templates/` | 冻结基线 | 按钮坐标、43 张人工真值与 1706×960 PNG 模板（勿修改） |
| `phase1/`、`track_a/`、`track_a_v2/` | 历史/训练底座 | 仍被现役模块或测试直接 `import`，迁移路线见 [`legacy/README.md`](legacy/README.md) |
| `tools/`、`scripts/` | 工具与脚本 | 采集、标注、融合、评估、环境检查与 Agent 主入口 |
| `tests/` | 测试套件 | 32 个 pytest 模块 |
| `docs/` | 核心文档 | 架构、环境、Schema、Release 恢复与后续计划 |
| `archive/` | 归档区 | 已迁入原 `reports/` 快照，含本地无损 `git mv` 归档脚本（见 [`archive/README.md`](archive/README.md)） |
| `legacy/` | 迁移规划 | 旧包分步迁移与解耦清单（见 [`legacy/README.md`](legacy/README.md)） |
| `pyproject.toml` | 工程配置 | 依赖分层（`inference` / `train` / `dev`）与 pytest/ruff 配置 |
| `runs/` | 运行产物与权重 | 保留 6 个现役权重、6 个历史复现权重与待本地归档的报告目录 |

## 常用命令

```bash
# 安装核心/推理/开发依赖
pip install -e ".[inference,dev]"

# 只读环境检查
./scripts/check_env.sh

# 运行全仓单元测试（依赖本地数据的用例会自动 skip）
pytest tests -q

# 阶段 1 本地服务与冒烟测试
./scripts/start_server.sh start
./scripts/run_smoke.sh

# 启动 Waydroid Agent（默认 dry-run，零点击）
python3 tools/run_uno_agent_waydroid.py
```

## 冻结资产声明

- `PROJECT_SPEC.md`
- `data/annotations/annotations.jsonl`
- `data/templates/*.png`
- `config/waydroid_buttons_1706x960.json`

## 待用户确认 / 本地补做项

- **选择开源许可证 (`LICENSE`)**：涉及法律授权条款（MIT / Apache-2.0 / GPL 等），且仓库含 YOLO11n（AGPL-3.0）衍生权重，需确认后添加。
- **添加 CI 工作流**：因当前 GitHub 授权不包含 `workflows` 权限，未直接推送 `.github/workflows/ci.yml`，请在本地按需添加。
- **本地无损 `git mv` 归档**：大二进制权重、60 份历史 `runs/**/*.md` 报告及超大 `docs/MODEL_ERROR_ANALYSIS_AFTER_RERUN_20261218.md` 的一键命令见 [`archive/README.md`](archive/README.md)。
- **历史瘦身**：如需缩小 `.git` 体积，请在本地镜像中评估 `git filter-repo`（会重写 SHA）。
