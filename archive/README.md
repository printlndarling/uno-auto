# Archive

本目录用于存放历史阶段快照与归档报告，避免污染根目录。

## 已直接归档的内容
- `archive/reports/`：原根目录下 `reports/` 的 3 份阶段 1 指标快照（无代码引用，已安全迁移）。

## 历史时间线勘误
- `runs/phase16_plus2_timeout_203428`（测试基线 387 passed）**实际晚于** `runs/phase17_plus2_float_202858`（381 passed），属于阶段编号倒置；阅读或回滚 `+2` 浮牌规则时请以报告时间戳与提交历史为准。

## 建议在本地执行的大文件 / 批量归档命令（无损 `git mv`）

以下操作涉及 **12 个 `.pt`/`.onnx` 大二进制权重**、**60 份历史 `runs/**/*.md` 报告** 及 **235 KB 的 `docs/MODEL_ERROR_ANALYSIS_AFTER_RERUN_20261218.md`**。为避免经由文本 API 搬运导致二进制损坏或大文件截断，请在本地克隆中执行：

```bash
# 1) 归档历史超大分析文档（确认无代码引用）
mkdir -p docs/archive
git mv docs/MODEL_ERROR_ANALYSIS_AFTER_RERUN_20261218.md docs/archive/
git mv docs/ANNOTATION_DRAFT_G28_G43_PENDING_CONFIRMATION.md docs/archive/
git mv docs/ANNOTATION_DRAFT_PENDING_CONFIRMATION.md docs/archive/
git mv docs/CAPTURE_NOTES_20261218.md docs/archive/
git mv docs/RESOLUTION_PERFORMANCE_REVIEW_20261217.md docs/archive/
git mv docs/RESOLUTION_PERFORMANCE_REVIEW_20261218_RERUN.md docs/archive/
git mv docs/UNO_AGENT_FRAMEWORK_COMPARISON.md docs/archive/
git mv docs/UNO_AGENT_LATENCY_BENCHMARK_PLAN.md docs/archive/

# 2) 归档 60 份历史 runs/ Markdown 报告（跳过 3 个含权重训练目录）
mkdir -p archive/runs
for d in runs/*/; do
  name="$(basename "$d")"
  case "$name" in
    track_a_v1_train_20261218|track_a_v2_train_20261218|track_a_v3_train_20261218) continue ;;
  esac
  git mv "$d" "archive/runs/$name"
done

# 3) 可选：将 6 个历史 v1 / top_v2 权重归档到 archive/weights/（或直接上传至 GitHub Release）
mkdir -p archive/weights
git mv runs/track_a_v1_train_20261218/checkpoints/*.pt archive/weights/
git mv runs/track_a_v1_train_20261218/export/*.onnx archive/weights/
git mv runs/track_a_v2_train_20261218/top_v2/checkpoints/*.pt archive/weights/
```

> **提示**：如决定将 6 个现役推理权重也从 `runs/` 移到 `models/active/`，请同步更新 `runtime/waydroid_capture.py` 与 `tools/shadow_mode_waydroid.py` 中的默认路径。不要修改冻结配置文件 `config/waydroid_buttons_1706x960.json`。
