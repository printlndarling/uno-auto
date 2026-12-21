# Legacy Packages

当前根目录暂保留 `phase1/`、`track_a/` 与 `track_a_v2/`，因为静态导入检查显示它们仍被现役包与测试直接依赖：

- **`phase1`**（20 个文件导入）：含 `uno_engine/engine.py`、`track_a_v3/pipeline_v3.py` 及多组 `tools/`、`scripts/`、`tests/`。
- **`track_a`**（22 个文件导入）：含 `track_a_v3/pipeline_v3.py`、`top_data_v3.py`、`train_top_v3.py`、`yolo_data_v3.py` 及相关 `tools/`、`tests/`。
- **`track_a_v2`**（7 个文件导入）：含 `track_a_v3/*`、`tools/calibrate_phase2_waydroid.py`、`tools/eval_track_a_v2.py`、`tests/test_track_a_v2.py`。

由于缺乏本地 `pytest` 验证环境，本轮未强行移动上述 3 个包以免造成断链。后续在本地 IDE 迁移时，建议按以下顺序执行并运行 `pytest`：

1. 将被 `uno_engine` 与 `track_a_v3` 复用的最小公共协议/数据工具抽离至现役公共模块。
2. 将剩余旧代码迁入 `legacy/`，同步更新全部跨包 `import` 与 `pyproject.toml`。
3. 清理 `track_a_v3 -> runtime` 与 `runtime -> track_a_v3` 的循环依赖。
