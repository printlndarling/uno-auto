# Legacy Migration Plan

以下顶层包属于早期阶段或训练版本，但因仍被现役模块或测试直接 `import`，本次重构**暂时保留在根目录以确保零断链**：

| 包名 | 当前被谁依赖 | 迁移建议 |
| :--- | :--- | :--- |
| `phase1/` | `uno_engine`、`track_a`、`track_a_v2`、`track_a_v3`、`tools`、`scripts`、`tests` | 作为协议/配置底座保留，或后续在本地跑通 `pytest` 后整体迁移并统一改写导入 |
| `track_a/` | `track_a_v2`、`track_a_v3`、`tools`、`tests` | 与 `track_a_v2` 合并评估，抽取共用 schema 到现役模块后再迁入 `legacy/` |
| `track_a_v2/` | `track_a_v3`、`tools`、`tests` | 将被 `track_a_v3` 复用的推理基类下沉后迁入 `legacy/` |

同时，`data/annotations_track_a_v1.jsonl`（0 B 空占位）仍被 `tests/test_track_a_v2.py:44` 与 `tools/check_track_a_split.py` 等 8 个文件作为默认路径引用，待解耦后再删除。

## 后续推荐步骤
1. 在本地具备 Python/GPU 环境的机器上，解除 `runtime` 与 `track_a_v3` 的双向循环依赖。
2. 将 `docs/` 下仍被 `phase1/`、`tools/` 引用的旧报告路径解耦后再归档至 `docs/archive/`。
3. 使用 `git mv` 迁移并在每次迁移后执行 `pytest tests -q` 验证零回归。
