# M1 多源草稿融合 / 顶牌 ROI 补标 / 优先级核对队列（2026-12-18）

- 工具：`tools/fuse_track_a_drafts.py`（SHA256 `8ca79d1d67ddd3653cd0a20c7e3d3e83734f3f56510acfc478e18abf8ed9fae7`）
- 输出目录：`runs/m1_fused_draft_20261218/`
- 冻结红线：`data/annotations/annotations.jsonl` 前后一致 = `true`，SHA256 `90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3`
- `data/annotations_track_a_v1.jsonl` 未被写入：True （运行前 {'exists': True, 'size': 0, 'sha256': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'}；运行后 {'exists': True, 'size': 0, 'sha256': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'}）
- 所有草稿记录：`annotated_by="draft_model"`、`human_confirmed=false`、`annotated_at=null`、`draft_source="other"`（融合源写入 `draft_meta.fusion`）。

## 1. 多源草稿融合

- 输入：M1 `per_frame.jsonl`（SHA `e9e574affdf3f316…`）、`signatures.npy`、DeepSeek 全量 `draft_deepseek_full_v1.jsonl`（SHA `b6d9a17f85161f0a…`）。
- 融合记录：518/518，schema 有效 518/518。
- 融合场景分布：`{"animation": 119, "challenge_prompt": 7, "color_select": 2, "draw_result": 9, "normal": 351, "other": 1, "plus2_stack": 1, "round_end": 25, "uno_two_cards": 3}`
- 融合有效色分布：`{"B": 70, "G": 135, "R": 147, "UNKNOWN": 25, "Y": 141}`
- 规则：非桌面 suspect/lobby 25 帧→`round_end`；vision_gate popup 场景保留（draw_result 9、challenge_prompt 7、color_select 2）；DeepSeek `uno_two_cards`=3、`plus2_stack`=1 保留。
- 有效色：vision_gate 为主（`round_end` 强制 `UNKNOWN`）；与 DeepSeek 原始有效色不同 132 帧，notes 标注 `color_conflict(gate=X, ds=Y)`。
- 手牌槽：对齐 396 帧 / 1638 槽位保留 DeepSeek 标签+CV 几何；数量不一致 122 帧保留 CV 几何框、标签留 UNKNOWN，notes 写入 `hand_count_conflict(cv=M, ds=N); ds_hand_cards=[...]`；schema-invalid CV 槽过滤 3 个。
- 6/9 旋转提醒：最终顶牌数字为 6 或 9 的 44 帧 notes 含 `[CHECK_6_9]`。

## 2. 顶牌 ROI 放大补标（本机 Magpie 网关）

- 模型：`commandcode/deepseek/deepseek-v4.1-flash-fast`，endpoint `/v1/responses`，Thinking 关闭（`reasoning.effort=none`），`max_retries=0`；ROI `[600, 280, 620, 400]`（x,y,w,h），放大 2× 至 [1240, 800]。
- 触发条件：融合场景非 `round_end`/非大厅，且顶牌 UNKNOWN 或顶牌颜色与 vision_gate 有效色冲突（非万能）。
- 目标 190 帧：{"top_color_conflict": 28, "top_unknown": 162}；场景分布 `{"animation": 112, "normal": 63, "draw_result": 5, "challenge_prompt": 7, "color_select": 2, "other": 1}`。
- 请求记录 190 条（completed 190，errors 0）；原始 SSE 文件 190，裁剪 PNG 190。
- 新补标/改写为确定顶牌 76 帧；与原确定顶牌一致 19 帧；UNKNOWN 目标补标后仍 UNKNOWN 89 帧；冲突目标 ROI 返回 UNKNOWN、保留原顶牌 6 帧；全量最终顶牌 UNKNOWN 114 帧。
- 耗时 P50 4264.6 ms / P95 7303.8 ms；tokens prompt=186580 completion=2707 total=189287，reasoning_tokens=0；网关成本 $0.027847 / 官方峰值 $0.051922。
- 全量融合后顶牌确定率：331 → 404 / 518。

## 3. 优先级人工核对草稿

- `draft_fused_priority_v1.jsonl`：240 帧（目标 240，范围 220–260），全局签名字典去重 MAE ≥ 2.5。
- 优先级分组：`{"1_scarce_state": 39, "2_operable_zero_conflict": 45, "3_operable_wide_or_mismatch": 64, "3b_operable_other": 20, "4_clear_normal_negative": 72}`
- 覆盖 5 局：`{"r20261218_01": 27, "r20261218_02": 60, "r20261218_03": 47, "r20261218_04": 66, "r20261218_05": 40}`；split：`{"test": 60, "train": 133, "val": 47}`（r01/r04/r05=train, r03=val, r02=test）。
- 场景分布：`{"challenge_prompt": 7, "color_select": 2, "draw_result": 9, "normal": 201, "other": 1, "plus2_stack": 1, "round_end": 16, "uno_two_cards": 3}`；非关键 animation 过渡帧未进入优先队列（完整 518 融合稿中保留）。
- 可行动帧 132 / 全量 170；手牌对齐 176、张数冲突 64；带 color_conflict 的 43；顶牌确定 210。
- 明细审计：`priority_manifest.jsonl`（rank/group/reasons/min_mae）；全量融合：`draft_fused_all_518_v1.jsonl`。

## 4. 校验与加载冒烟

- `draft_fused_all_518_v1.jsonl`：518 条，schema_ok=True（record_errors=0，split_leakage=0，round_split_mismatch=0）。
- `draft_fused_priority_v1.jsonl`：240 条，schema_ok=True（record_errors=0，split_leakage=0，round_split_mismatch=0）。
- `tools/annotate_track_a.py --draft` 加载 `draft_fused_priority_v1.jsonl` 与 `draft_fused_all_518_v1.jsonl` 冒烟通过；不会写入 GT。

## 5. 一键启动浏览器核对

```bash
cd /home/darling/projects/uno-auto
python3 tools/annotate_track_a.py --draft runs/m1_fused_draft_20261218/draft_fused_priority_v1.jsonl --no-auto-draft --port 8765
# 浏览器打开 http://127.0.0.1:8765 （优先队列按 rank 排序；核对确认时写入 data/annotations_track_a_v1.jsonl，草稿本身不会自动写入）
```

## 6. SHA256 核对

```bash
sha256sum data/annotations/annotations.jsonl   # 期望 90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3
sha256sum data/annotations_track_a_v1.jsonl   # 本轮不得被草稿写入（当前：0 bytes）
sha256sum runs/m1_fused_draft_20261218/draft_fused_all_518_v1.jsonl   # 29dbb091a1ee329ee7ea983cf69e812cadbd1750a1b1f9674001ab5128fd4b9e
sha256sum runs/m1_fused_draft_20261218/draft_fused_priority_v1.jsonl  # 2763cbc154c6139a8965bf97b4f739720188e2cd0f44a6eae71e9a6d2390f719
```
