# Legacy Packages

`phase1/`、`track_a/`、`track_a_v2/` 已迁移到本目录，供历史工具、训练数据构建脚本与回归测试使用；现役推理链路不再直接导入这些旧包。

## 目录

- `legacy/phase1/`：历史 Phase 1 标注/评测/提示词工具；其中冻结动作协议已抽离到 `uno_engine/protocol.py`，`legacy/phase1/protocol.py` 仅保留兼容转发。
- `legacy/track_a/`：Track A v1 数据构建/训练/旧管线；`schema_v1.py` 与 `crops.py` 的现役实现位于 `track_a_v3/`，旧路径保留兼容转发。
- `legacy/track_a_v2/`：Track A v2 数据构建/训练/诊断；`features.py`、`models_v2.py`、`pipeline_v2.py` 的现役实现已抽离到 `track_a_v3/`，旧路径保留兼容转发。

## 现役抽离模块

- `uno_engine/protocol.py`：冻结动作协议解析与坐标映射（`phase1.protocol` 的现役副本）。
- `track_a_v3/schema_v1.py`、`track_a_v3/crops.py`、`track_a_v3/features.py`、`track_a_v3/models_v2.py`、`track_a_v3/pipeline_v2.py`、`track_a_v3/preprocess.py`、`track_a_v3/geometry.py`、`track_a_v3/cv_hand_slots.py`：`track_a_v3.pipeline_v3` 推理所需的最小数据/几何/模型工具。

## 依赖方向

- 现役 `runtime/` 不导入 `track_a_v3/` 或 `legacy/`；`track_a_v3/` 可单向依赖 `runtime/`（例如 `match_tracker`、`challenge_policy`、`ui_detectors`）。
- 采集 + v3 联合 benchmark 已从 `runtime.waydroid_capture` 移到 `track_a_v3.capture_benchmark`（`python -m track_a_v3.capture_benchmark --help`），避免 `runtime` 与 `track_a_v3` 双向循环依赖。
- 旧包内 `ROOT` 路径已按 `legacy/<pkg>/` 层级修正，运行时仍指向仓库根目录。
