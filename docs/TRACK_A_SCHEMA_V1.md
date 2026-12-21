# Track A Schema v1（冻结版，M0）

- 状态：**FROZEN (v1)**，日期 2026-12-18
- 数据集文件：`data/annotations_track_a_v1.jsonl`（独立于旧 `data/annotations/annotations.jsonl`，不迁移、不修改旧 GT）
- 校验实现：`track_a/schema_v1.py`（stdlib-only）；分片防泄漏 CLI：`tools/check_track_a_split.py`
- 标注/复核工具：`tools/annotate_track_a.py`（stdlib `http.server` + 单文件原生 HTML5 Canvas）
- 采集清单：`data/captures_track_a_v1/manifest.jsonl`（由 `tools/capture_track_a.py` 生成）
- 关联方案：`docs/TRACK_A_MVP_PLAN_V2.md`

本 schema 冻结三项 Track A 修正：
1. **双头解耦分类**：卡牌身份拆成 `color` + `symbol` 两个字段，不再使用 54 类平铺标签；
2. **顶部牌只用轴对齐水平框** `top_card_box`，不要求人工 OBB；旋转由合成数据/辅助朝向头解决；
3. **手牌槽显式记录** `visible_box` / `clickable_box` / `visible_width_px`，`clickable_box` 中心必须满足 phase1 底部围栏 `y_norm >= 550`。

---

## 1. 记录（JSONL 一行一条）

`data/annotations_track_a_v1.jsonl` 中只允许存入人工确认的记录：`annotated_by == "human"`。
`draft_model` 预标注（`vision_gate` 或 DeepSeek 草稿文件）只用于 UI 预填，**绝不自动合并写入 GT**。

### 1.1 顶层字段

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `schema_version` | str | 是 | 固定 `"track_a_v1"` |
| `image_id` | str | 是 | 唯一帧标识，等于 capture manifest 的 `capture_id` |
| `image_path` | str | 是 | 相对 captures 根目录的截图路径（来自 manifest `path`） |
| `capture_id` | str | 是 | 同 `image_id`（可追溯 manifest） |
| `round_id` | str | 是 | 牌局/回合 ID；**split 的最小单位** |
| `burst_id` | str | 是 | 连拍 burst ID（如 `b0001`），必须归属唯一 `round_id` |
| `frame_idx` | int ≥ 0 | 是 | burst 内帧序号 |
| `game_mode` | `"solo"` / `"duo"` | 是 | 模式 |
| `event_tag` | enum | 是 | 采集标签，见 §2.5 |
| `sha256` | str | 否 | 截图 SHA256（来自 manifest） |
| `split` | `"train"`/`"val"`/`"test"` | human 必填 | **按 round 分配**；同一 round/burst 不可跨 split |
| `annotated_by` | `"human"` / `"draft_model"` | 是 | 严格区分；写入 GT 文件的必须是 `human` |
| `human_confirmed` | bool | 是 | 人工点击“确认保存”后服务端强制置 `true` |
| `annotated_at` | ISO8601 str | human 必填 | 服务端写入时间（UTC，`Z`） |
| `effective_color` | `R/Y/G/B/UNKNOWN` | 是 | 当前生效色（UI 计时圈/选色指示），未知填 `UNKNOWN` |
| `top_card` | object | 是 | 见 §1.2 |
| `hand_count` | int 0..30 | human 必填 | 手牌总数（GT 槽数目标） |
| `hand_cards_complete` | bool | human 必填 | 是否已把所有手牌槽都标全（含可见框/可点框/身份） |
| `hand_slots` | list[object] | 是 | 见 §1.3；`complete=true` 时 `len == hand_count`，否则 `len <= hand_count` |
| `ui_state` | object | 是 | 见 §1.4 |
| `gt_action_kind` | `P/UP/PC/UPC/C/D/N/UNKNOWN` | 否 | 协议 v1.50 动作类型（可选标注） |
| `gt_color` | `R/Y/G/B`/null | 否 | 动作选色（若有） |
| `need_uno` | bool/null | 否 | 是否需喊 UNO |
| `countdown_s` | number/null | 否 | 倒计时（秒，可选） |
| `notes` | str | 否 | 标注备注（默认为空串） |
| `special_rules` | list[str] / str | 否 | 特殊规则标记，如 `["6/9旋转"]` |
| `reviewed_from_draft` | str | 否 | 若从草稿开始人工确认，记录草稿来源（provenance，不影响 `human` 身份） |

说明：草稿文件中的 `draft_source` 取值为 `vision_gate` / `deepseek_flash` / `qwen_roi` / `manual` / `other`；草稿允许 `split=""`、`hand_count=null`、`annotated_by="draft_model"`、缺框等不完整状态，仅作为 UI 建议。

### 1.2 `top_card`

```json
{
  "color": "R",
  "symbol": "6",
  "top_card_box": [640, 300, 240, 330],
  "rotation_deg": 105.0
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `color` | `R/Y/G/B/WILD/UNKNOWN` | 颜色头标签 |
| `symbol` | `0-9/skip/reverse/draw2/wild/wild4/UNKNOWN` | 符号头标签 |
| `top_card_box` | `[x,y,w,h]` int 或 null | **轴对齐水平框**（画布像素，1706×960 内）；需人工在 Canvas 拖拽 |
| `rotation_deg` | number `[0,360)` 或 null | 可选：记录牌面倾斜角度，供朝向/合成数据统计，不强制填 |

校验规则：
- 合法组合（54 类子空间掩码）：
  - `color ∈ {R,Y,G,B}` ⇔ `symbol ∈ {0..9, skip, reverse, draw2}`；
  - `color == "WILD"` ⇔ `symbol ∈ {wild, wild4}`；
  - `color == "UNKNOWN"` 或 `symbol == "UNKNOWN"` 允许（部分未知/完全未知）。
- 对 human 记录：若 `color` 与 `symbol` 均确定（都非 `UNKNOWN`），则 `top_card_box` 必填且必须合法位于画布内。
- `top_card_box` 为 horizontal box，**不要求 OBB**；禁止把旋转框四角坐标塞进此字段。
- 注意 6/9 陷阱：红/黄 6 旋转 180° 后在该美术风格下易误读为 9；标注时以牌面**下划线相对数字的方向**为准，不要只看中心字形。

### 1.3 `hand_slots[]`

```json
{
  "slot": 0,
  "visible_box": [466, 651, 96, 301],
  "clickable_box": [476, 681, 76, 271],
  "visible_width_px": 96,
  "color": "Y",
  "symbol": "9",
  "confidence": 0.92
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `slot` | int ≥ 0 | 槽序号，human 记录必须等于列表下标（0..n-1 连续）；`hand_cards_complete=true` 时 n == `hand_count` |
| `visible_box` | `[x,y,w,h]` int | 手牌可见条带框（左暴露角/可点击区域的外接水平框） |
| `clickable_box` | `[x,y,w,h]` int | 安全可点击框（点击中心应落在该牌上） |
| `visible_width_px` | int > 0 | 可见宽度（px）；human 记录必须等于 `visible_box[2]` |
| `color` | 同 §1.2 | 解耦颜色标签 |
| `symbol` | 同 §1.2 | 解耦符号标签 |
| `confidence` | number 0..1 | 可选，来自草稿/模型置信度 |

校验规则：
- 两个 box 必须为整数 `[x,y,w,h]`，`w,h>0`，完全位于 1706×960 画布内（`x+w<=1706`, `y+h<=960`）。
- `clickable_box` 框中心 `(x+(w-1)/2, y+(h-1)/2)` 经 `norm_from_pixel` 变换后 `y_norm >= 550`（phase1 v1.50 底部围栏）；否则拒绝保存。
- `clickable_box` 中心必须落在 `visible_box` 内。
- `color`/`symbol` 组合必须满足 54 类掩码规则（允许 `UNKNOWN`）。
- UI 拖拽约定：
  - 画 `clickable_box` 时若 `visible_box` 为空，自动复制 `visible_box=clickable_box`，`visible_width_px=clickable_box[2]`；
  - 画 `visible_box` 时同步 `visible_width_px=visible_box[2]`，若 `clickable_box` 为空则先复制为同框（人工可再画更保守的可点框）。

### 1.4 `ui_state`

```json
{
  "scene": "normal",
  "draw_result": false,
  "challenge_prompt": false,
  "multi_reveal": false,
  "round_end": false,
  "turn_owner": "self",
  "color_select_target": null
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `scene` | enum | `normal` / `color_select` / `draw_result` / `challenge_prompt` / `multi_reveal` / `animation` / `round_end` / `other` / `plus2_stack` / `uno_two_cards` |
| `draw_result` | bool | 是否摸牌结果弹层（`scene=="draw_result"`） |
| `challenge_prompt` | bool | 是否 +4 质疑弹层（`scene=="challenge_prompt"`） |
| `multi_reveal` | bool | 是否多牌同时展示（`scene=="multi_reveal"`） |
| `round_end` | bool | 是否回合/结算结束（`scene=="round_end"`） |
| `turn_owner` | enum | `self` / `teammate` / `opponent` / `unknown`（由计时圈方位判断） |
| `color_select_target` | `R/Y/G/B`/null | 选色弹窗中目标色（若有） |

校验规则：`draw_result == (scene=="draw_result")`、`challenge_prompt == (scene=="challenge_prompt")`、`multi_reveal == (scene=="multi_reveal")`、`round_end == (scene=="round_end")` 必须严格一致；UI 通过选择 `scene` 自动联动四项布尔值，避免互相矛盾。

---

## 2. 枚举与常量

### 2.1 颜色 / 符号

- `COLOR_VALUES = (R, Y, G, B, WILD, UNKNOWN)`
- `SYMBOL_VALUES = ("0".."9", skip, reverse, draw2, wild, wild4, UNKNOWN)`
- `STANDARD_COLORS = (R, Y, G, B)`；`WILD_SYMBOLS = (wild, wild4)`；`STANDARD_SYMBOLS = (0..9, skip, reverse, draw2)`
- 54 类合法组合 = `4×13 + 1×2 = 54`。`WILD` 只能配 `wild/wild4`，普通颜色只能配 0–9/skip/reverse/draw2；`UNKNOWN` 可与任意值组成部分未知。

### 2.2 UI 场景

`UI_SCENES = (normal, color_select, draw_result, challenge_prompt, multi_reveal, animation, round_end, other, plus2_stack, uno_two_cards)`

### 2.3 模式 / split / 来源

- `GAME_MODES = (solo, duo)`
- `SPLITS = (train, val, test)`
- `ANNOTATED_BY_VALUES = (human, draft_model)`
- `ACTION_KINDS = (P, UP, PC, UPC, C, D, N, UNKNOWN)`

### 2.4 几何常量

- 画布 `1706×960`；`norm_from_pixel(x,y) = round(x/(W-1)*1000), round(y/(H-1)*1000)`（与 `phase1.protocol.map_to_crop` 及 `vision_gate.rois` 完全一致）。
- `FENCE_Y_NORM = 550`；框中心规范坐标 `x_norm,y_norm ∈ [0,1000]`。
- 水平框 `[x,y,w,h]` 中心取 `(x+(w-1)/2, y+(h-1)/2)`。

### 2.5 capture `event_tag`

`EVENT_TAGS = (P, UP, UPC, PC, C, D, draw_result, challenge, multi_reveal, animation, 7plus, round_end, other, N)`

---

## 3. Round/Burst 级 split 防泄漏

冻结规则：

1. **split 分配单位是 `round_id`**：同一 `round_id` 的所有帧（包括所有 burst、所有 frame_idx）必须落在同一个 split。
2. **同一 `burst_id` 必须归属唯一 `round_id`**，且不得跨 split（由 1 推出，但校验器独立检查）。
3. **manifest 与 GT 必须一致**：manifest 中同一 `burst_id` 的 `round_id` 必须唯一；GT 中该 burst 的 `round_id` 必须出现在 manifest 对应集合中。
4. **image_id / capture_id 全局唯一**，重复即报错。
5. 确定性分配函数 `assign_round_splits(round_ids, train_frac=0.70, val_frac=0.15, seed="track_a_v1")`：按 `sha256("seed:round_id")` 排序后切分，保证可复现；round 数量足够时三个 split 均非空。
6. 校验入口 `track_a.schema_v1.validate_dataset(records, manifest=...)` 返回 `record_errors` 与 `split_leakage_errors`；任一非空即失败。

CLI：

```bash
python3 tools/check_track_a_split.py \
  --annotations data/annotations_track_a_v1.jsonl \
  --manifest data/captures_track_a_v1/manifest.jsonl

# 仅提出/写入确定性 round->split 映射（离线）
python3 tools/check_track_a_split.py --propose-splits
python3 tools/check_track_a_split.py --apply-splits
```

---

## 4. 保存与草稿隔离（工具行为）

- 页面加载时可为每帧展示 `draft_model` 草稿：
  - `--draft <file>`：读取 DeepSeek / 外部草稿 JSONL/JSON（自动归一化旧中文字符串如“红9”→`("R","9")`，`绿禁止`→`("G","skip")`，`万能+4`→`("WILD","wild4")`）；
  - 默认在线调用冻结 `vision_gate.analyze_path()` 生成 scene / effective_color / gate 指标草稿（阈值不改）；`--no-auto-draft` 可关闭。
- 草稿只进入前端可编辑态（`annotated_by` 前端字段仍为空，状态显示“草稿 / 待人工确认”），**不会自动写入 GT**。
- 只有人工点击“确认保存（annotated_by: human）”按钮，前端发送 `POST /api/save` 且 `confirm: true`；服务端：
  1. 检查 `confirm === true`，否则拒绝；
  2. 用 capture manifest 覆盖不可变身份字段（`image_id/capture_id/round_id/burst_id/frame_idx/game_mode/event_tag/image_path`），防止客户端篡改；
  3. 强制 `schema_version="track_a_v1"`, `annotated_by="human"`, `human_confirmed=true`, `annotated_at=<UTC now>`；
  4. 执行 `validate_record` 全字段校验；
  5. 与已有 GT 记录 + manifest 做 split 防泄漏检查；
  6. 原子写入（临时文件 + `replace`）。

因此 `data/annotations_track_a_v1.jsonl` 中不会出现 `draft_model` 记录；任何草稿字段都必须经过人工确认后才成为 human GT。

---

## 5. 示例记录（human 已确认）

```json
{
  "schema_version": "track_a_v1",
  "image_id": "cap_000001",
  "image_path": "frames/r20261218_01/cap_000001_f00.png",
  "capture_id": "cap_000001",
  "round_id": "r20261218_01",
  "burst_id": "b0001",
  "frame_idx": 0,
  "game_mode": "duo",
  "event_tag": "P",
  "sha256": "…",
  "split": "train",
  "annotated_by": "human",
  "human_confirmed": true,
  "annotated_at": "2026-12-18T08:30:00Z",
  "effective_color": "R",
  "top_card": {
    "color": "R",
    "symbol": "6",
    "top_card_box": [640, 300, 240, 330],
    "rotation_deg": 105.0
  },
  "hand_count": 2,
  "hand_cards_complete": true,
  "hand_slots": [
    {
      "slot": 0,
      "visible_box": [466, 651, 96, 301],
      "clickable_box": [476, 681, 76, 271],
      "visible_width_px": 96,
      "color": "Y",
      "symbol": "9"
    },
    {
      "slot": 1,
      "visible_box": [562, 651, 96, 301],
      "clickable_box": [572, 681, 76, 271],
      "visible_width_px": 96,
      "color": "B",
      "symbol": "5"
    }
  ],
  "ui_state": {
    "scene": "normal",
    "draw_result": false,
    "challenge_prompt": false,
    "multi_reveal": false,
    "round_end": false,
    "turn_owner": "self",
    "color_select_target": null
  },
  "gt_action_kind": "D",
  "gt_color": null,
  "need_uno": null,
  "countdown_s": 12.0,
  "notes": "顶部红6旋转约105°；手牌黄9/蓝5均不可出",
  "special_rules": ["6/9旋转"]
}
```

---

## 6. 本地工具与测试

启动标注/复核页面：

```bash
python3 tools/annotate_track_a.py --annotations data/annotations_track_a_v1.jsonl --captures data/captures_track_a_v1
# 浏览器打开 http://127.0.0.1:8765
```

离线分片/校验检查：

```bash
python3 tools/check_track_a_split.py
```

单元测试（临时目录内合成 PNG，不触碰真实截图/旧 GT）：

```bash
PYTHONPATH="/home/darling/.cache/uv/archive-v0/4yttghJ6o8hTwHPz:/home/darling/.cache/uv/archive-v0/MEKeLPrdsr9ggdag:/home/darling/.cache/uv/archive-v0/gYXVNcEzIL1pkxdy:/home/darling/.cache/uv/archive-v0/OXVYoK70EWav0fdV:/home/darling/projects/uno-auto" python3 -m pytest -q tests
```

测试覆盖：
- `validate_record`：合法 human 记录通过；非法 54 组合（如 `WILD+5`、`R+wild4`）、越界框、围栏下方 clickable box、宽度不一致、UI flag 不一致、`annotated_by` 非法等被拒绝；
- 防泄漏：同 round 跨 split、同 burst 跨 split/跨 round、manifest burst 跨 round、重复 image_id 均报错；`assign_round_splits` 确定性且不拆 round；
- 工具核心读写：草稿归一化、草稿不写入 GT、`confirm=false` 拒绝、服务端强制 human、保存后可读回、split 泄漏保存被拒、原子写；
- 采集工具核心：PNG 校验、manifest 追加/续号、进度统计、event tag 归一化。
