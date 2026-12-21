# M1 DeepSeek Flash 全量预标注报告（m1_deepseek_full_20261218）

- 执行时间：2026-12-18（本地离线触发、经本机 Magpie 网关调用 DeepSeek）
- 模型：`commandcode/deepseek/deepseek-v4.1-flash-fast`
- 接口：`/v1/responses`，`reasoning.effort=none`，`temperature=0.0`，`top_p=1.0`，`max_output_tokens=1024`，`store=false`
- 脚本：`tools/preannotate_track_a_deepseek.py`（副本保存在本目录 `preannotate_script.py`）
- 范围：**全部 518 帧**（非仅 200 精选帧）
- 产物：`draft_deepseek_full_v1.jsonl`（518 条草稿，`annotated_by=draft_model`、`draft_source=deepseek_flash`）
- 安全：未写入 `data/annotations_track_a_v1.jsonl`（仍为 0 字节）；冻结 `data/annotations/annotations.jsonl` SHA256 前后一致：
  `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`

## 1. 请求与费用

| 指标 | 数值 |
|:--|--:|
| 请求帧数 / 成功完成 | 518 / 518 |
| HTTP 错误 / 解析错误 / 重试 | 0 / 0 / 0 |
| `reasoning_tokens>0` 请求数 | 0 |
| Prompt tokens 合计 | 838,124 |
| Completion tokens 合计 | 42,610 |
| Total tokens 合计 | 880,734 |
| 延迟 P50 / P95 | 5,573.6 ms / 7,439.5 ms |
| 网关参考费用 | $0.120695 |
| 官方 peak 保守参考费用 | $0.224745 |
| 原始 SSE 文件 | 518 个（`raw/*.sse`） |

## 2. 草稿覆盖与字段填充

- 518/518 条通过 `track_a.schema_v1.validate_record`；`annotate_track_a.load_drafts_file` 载入 518 条；HTTP 冒烟通过。
- 全部记录 `annotated_by="draft_model"`、`draft_source="deepseek_flash"`、`human_confirmed=false`、`annotated_at=null`。
- 几何框（`visible_box`/`clickable_box`/`visible_width_px`）来自冻结 `hand_slot_cv_spike`；2 帧共过滤 3 个 schema 无效极窄槽，记录在 `notes` / `draft_meta.deepseek_flash.filtered_invalid_cv_slots`。
- 语义字段来自 DeepSeek：`ui_state.scene`、`effective_color`、`top_card.color/symbol`、`hand_slots[].color/symbol`、`countdown_s`、`turn_owner`。
- `effective_color`：DeepSeek 给出 UNKNOWN 且 scene!=round_end 时回退 vision_gate（62 帧）；32 帧 round_end 保持 UNKNOWN。
- `top_card`：331/518（63.9%）给出明确牌面；187 帧 UNKNOWN（多为动画/结算/弹窗遮挡）。明确牌面均已有 `top_card_box`（来自 vision_gate ROI 建议框，需人工校正）。
- 手牌牌面映射：396/518 帧 DeepSeek `hand_cards` 数量与 CV 槽位数一致，已逐槽填入牌面（共 1,638 个槽位）；122 帧数量不一致，槽位牌面保留 `UNKNOWN`，并在 `notes` 标出 `DeepSeek hand_cards=N vs CV slots=M`，需人工重点核对。

### scene 分布

`normal=324, animation=142, round_end=32, challenge_prompt=11, uno_two_cards=3, other=3, color_select=2, plus2_stack=1`

### effective_color 分布

`R=149, Y=137, G=124, B=76, UNKNOWN=32`

### split 分布（round 级防泄漏，同一 round/burst 不跨 split）

- train：315 帧（r20261218_01/04/05）
- val：96 帧（r20261218_03）
- test：107 帧（r20261218_02）

## 3. 一键浏览器复核

```bash
python3 tools/annotate_track_a.py \
  --annotations data/annotations_track_a_v1.jsonl \
  --captures data/captures_track_a_v1 \
  --draft runs/m1_deepseek_full_20261218/draft_deepseek_full_v1.jsonl \
  --no-auto-draft
# 打开 http://127.0.0.1:8765
```

## 4. 校验

- 全仓 `pytest -q tests`：**141 passed**。
- `draft_deepseek_full_v1.jsonl` SHA256：`b6d9a17f85161f0a05a39e4a20b891e4d5602fa29a84e66ee724c61d475e7fbb`。
