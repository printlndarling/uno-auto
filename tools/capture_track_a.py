#!/usr/bin/env python3
"""Track A M0 passive, read-only screenshot capture tool (1706x960 Waydroid frames).

Design constraints (strict):
  * ZERO desktop/game control: no input events, no app launch, no taps/swipes.
    Only grabs passive screenshots via `adb -s <waydroid-device> exec-out
    screencap -p` or the proven Waydroid-shell `screencap -p` -> `cat` path.
  * Never modifies existing screenshots or `data/annotations/*`.
  * Outputs ONLY to a new directory (default `data/captures_track_a_v1/`):
        frames/<round_id>/<capture_id>_f<frame_idx>.png
        manifest.jsonl
  * Validates every frame is a native 1706x960 PNG before writing.

Modes:
  burst        one burst of N frames spaced ~150-200 ms (hotkey / CLI / manual)
  interactive  terminal single-key helper: switch event_tag / game_mode /
               round_id and trigger bursts or single frames
  change       passive change-triggered bursts (e.g. catch C / UP / animation)
  stats        offline quota progress board + vision_gate colour/gate
               confidence distribution on captured frames (thresholds untouched)
  probe        read-only check of available capture backends (writes no frames)

All metadata goes to `manifest.jsonl` with: capture_id, timestamp, sha256,
round_id, burst_id, frame_idx, event_tag (+ game_mode, path, source, etc.).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import io
import json
import os
import re
import select
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Iterable

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_OUT_DIR = ROOT / "data" / "captures_track_a_v1"
EXPECTED_SIZE = (1706, 960)
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

EVENT_TAGS = [
    "P", "UP", "UPC", "PC", "C", "D",
    "draw_result", "challenge", "multi_reveal", "animation",
    "7plus", "round_end", "other", "N",
]
EVENT_TAG_ALIASES = {
    "challenge_prompt": "challenge",
    "multi": "multi_reveal",
    "multi/reveal": "multi_reveal",
    "multi-reveal": "multi_reveal",
    "reveal": "multi_reveal",
    "anim": "animation",
    "draw": "draw_result",
    "roundend": "round_end",
    "keep_play": "draw_result",
}
# Frame targets from docs/TRACK_A_LIGHTWEIGHT_VISION_PLAN.md §4.2 /
# docs/TRACK_A_MVP_PLAN_V2.md §5 (guidance quotas, not hard limits).
TAG_QUOTAS: dict[str, int] = {
    "P": 200,
    "UP": 30,
    "UPC": 30,
    "PC": 30,
    "C": 30,
    "D": 30,
    "draw_result": 30,
    "challenge": 30,
    "multi_reveal": 30,
    "animation": 50,
    "7plus": 20,
    "round_end": 30,
    "other": 80,
    "N": 80,
}
TOTAL_TARGET_MIN = 500
WAYDROID_ADB_SERIAL_DEFAULT = (
    os.environ.get("WAYDROID_ADB_SERIAL") or os.environ.get("ANDROID_SERIAL") or None
)
WAYDROID_REMOTE_TMP = "/data/local/tmp/track_a_capture.png"


class CaptureError(RuntimeError):
    pass


def now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="milliseconds")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalize_event_tag(tag: str) -> str:
    t = (tag or "").strip()
    if not t:
        raise ValueError("event_tag must not be empty")
    low = t.lower()
    if low in EVENT_TAG_ALIASES:
        low = EVENT_TAG_ALIASES[low]
    if t in EVENT_TAGS:
        return t
    low = low.lower()
    for cand in EVENT_TAGS:
        if cand.lower() == low:
            return cand
    raise ValueError(f"unknown event_tag {tag!r}; valid: {EVENT_TAGS}")


def normalize_game_mode(mode: str) -> str:
    m = (mode or "").strip().lower()
    if m in ("duo", "2v2", "double"):
        return "duo"
    if m in ("solo", "single", "1v1"):
        return "solo"
    raise ValueError("game_mode must be 'duo' or 'solo'")


def validate_png_bytes(data: bytes, expect_size: tuple[int, int] = EXPECTED_SIZE) -> tuple[int, int]:
    """Validate PNG magic + decodability + native size; returns (w, h)."""
    if not isinstance(data, (bytes, bytearray)) or len(data) < 32:
        raise CaptureError(f"screenshot payload too small ({len(data) if data else 0} bytes)")
    if bytes(data[:8]) != PNG_MAGIC:
        raise CaptureError(f"not a PNG payload (magic={bytes(data[:8])!r})")
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            size = im.size
            fmt = im.format
    except Exception as exc:  # pragma: no cover - defensive
        raise CaptureError(f"invalid PNG: {exc}") from exc
    if fmt != "PNG":
        raise CaptureError(f"unexpected image format {fmt}")
    if expect_size is not None and tuple(size) != tuple(expect_size):
        raise CaptureError(f"unexpected resolution {size}, expected {expect_size}")
    return size


# ---------------------------------------------------------------------------
# Capture backends (read-only screencap only)
# ---------------------------------------------------------------------------

def list_adb_devices() -> list[str]:
    exe = shutil.which("adb")
    if not exe:
        return []
    try:
        r = subprocess.run([exe, "devices"], capture_output=True, text=True, timeout=8)
    except Exception:
        return []
    serials = []
    for line in r.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            serials.append(parts[0])
    return serials


def adb_screen_size(serial: str, timeout: float = 5.0) -> str:
    exe = shutil.which("adb")
    if not exe:
        return ""
    try:
        r = subprocess.run(
            [exe, "-s", serial, "shell", "wm", "size"],
            capture_output=True, text=True, timeout=timeout,
        )
        return (r.stdout or "").strip()
    except Exception:
        return ""


def detect_waydroid_adb_serial(explicit: str | None = None) -> str | None:
    """Pick the adb device whose wm size is 1706x960 (never guesses another device)."""
    if explicit is None:
        explicit = os.environ.get("WAYDROID_ADB_SERIAL") or os.environ.get("ANDROID_SERIAL") or None
    devices = list_adb_devices()
    if explicit:
        if devices and explicit not in devices:
            raise CaptureError(f"adb serial {explicit!r} not in `adb devices`: {devices}")
        return explicit
    for serial in devices:
        size_txt = adb_screen_size(serial)
        if "1706x960" in size_txt:
            return serial
    return None


class CaptureBackend:
    name = "base"

    def capture(self) -> bytes:
        raise NotImplementedError

    def close(self) -> None:
        pass


class AdbExecOutBackend(CaptureBackend):
    name = "adb_execout"

    def __init__(self, serial: str, timeout: float = 15.0):
        self.serial = serial
        self.timeout = timeout
        self.exe = shutil.which("adb")
        if not self.exe:
            raise CaptureError("adb executable not found")

    def capture(self) -> bytes:
        try:
            r = subprocess.run(
                [self.exe, "-s", self.serial, "exec-out", "screencap", "-p"],
                capture_output=True, timeout=self.timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise CaptureError(f"adb screencap timeout after {self.timeout}s") from exc
        if r.returncode != 0:
            raise CaptureError(f"adb screencap failed rc={r.returncode}: {r.stderr.decode('utf-8', 'ignore')[:200]}")
        return r.stdout


class WaydroidShellBackend(CaptureBackend):
    name = "waydroid_shell"

    def __init__(self, timeout: float = 20.0, remote_path: str = WAYDROID_REMOTE_TMP):
        self.timeout = timeout
        self.remote_path = remote_path
        if not shutil.which("waydroid"):
            raise CaptureError("waydroid executable not found")
        if not shutil.which("sudo"):
            raise CaptureError("sudo executable not found")
        self._check_sudo()

    def _check_sudo(self) -> None:
        try:
            r = subprocess.run(
                ["sudo", "-n", "waydroid", "status"],
                capture_output=True, text=True, timeout=8,
            )
        except Exception as exc:
            raise CaptureError(f"waydroid status probe failed: {exc}") from exc
        if r.returncode != 0:
            raise CaptureError(f"sudo -n waydroid unavailable: {(r.stderr or r.stdout).strip()[:200]}")

    def capture(self) -> bytes:
        # waydroid shell's argparse dislikes leading '-' options, so feed the
        # container command through stdin exactly like the proven manual path.
        try:
            r = subprocess.run(
                ["sudo", "-n", "waydroid", "shell", "sh"],
                input=f"screencap -p {self.remote_path}\n".encode(),
                capture_output=True, timeout=self.timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise CaptureError("waydroid shell screencap timeout") from exc
        if r.returncode != 0:
            raise CaptureError(f"waydroid screencap failed: {r.stderr.decode('utf-8', 'ignore')[:200]}")
        try:
            r2 = subprocess.run(
                ["sudo", "-n", "waydroid", "shell", "cat", self.remote_path],
                capture_output=True, timeout=self.timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise CaptureError("waydroid shell cat timeout") from exc
        if r2.returncode != 0:
            raise CaptureError(f"waydroid cat failed: {r2.stderr.decode('utf-8', 'ignore')[:200]}")
        return r2.stdout

    def close(self) -> None:
        try:
            subprocess.run(
                ["sudo", "-n", "waydroid", "shell", "sh"],
                input=f"rm -f {self.remote_path}\n".encode(),
                capture_output=True, timeout=8,
            )
        except Exception:
            pass


def make_backend(name: str = "auto", adb_serial: str | None = None) -> CaptureBackend:
    """Create backend; 'auto' prefers adb exec-out (1706x960 device) then waydroid shell."""
    name = (name or "auto").lower()
    errors: list[str] = []
    if name in ("auto", "adb", "adb_execout"):
        try:
            serial = detect_waydroid_adb_serial(adb_serial)
            if serial is None:
                raise CaptureError("no adb device reporting 1706x960 (use --adb-serial)")
            return AdbExecOutBackend(serial)
        except CaptureError as exc:
            errors.append(f"adb: {exc}")
            if name != "auto":
                raise
    if name in ("auto", "waydroid", "waydroid_shell"):
        try:
            return WaydroidShellBackend()
        except CaptureError as exc:
            errors.append(f"waydroid: {exc}")
            if name != "auto":
                raise
    raise CaptureError("no working capture backend: " + "; ".join(errors))


# ---------------------------------------------------------------------------
# Manifest + frame writing (pure functions are unit-tested)
# ---------------------------------------------------------------------------

def make_frame_relpath(round_id: str, capture_id: str, frame_idx: int) -> str:
    safe_round = re.sub(r"[^A-Za-z0-9_.-]+", "_", round_id).strip("._") or "round"
    return f"frames/{safe_round}/{capture_id}_f{int(frame_idx):02d}.png"


def load_manifest(manifest_path: Path) -> list[dict]:
    if not manifest_path.exists():
        return []
    out = []
    for line in manifest_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def _max_suffix(records: Iterable[dict], key: str, prefix: str) -> int:
    pat = re.compile(rf"^{re.escape(prefix)}(\d+)$")
    best = 0
    for r in records:
        v = str(r.get(key, ""))
        m = pat.match(v)
        if m:
            best = max(best, int(m.group(1)))
    return best


class ManifestStore:
    """Append-only manifest writer that survives restarts (continues capture_ids)."""

    def __init__(self, out_dir: Path):
        self.out_dir = Path(out_dir)
        self.manifest_path = self.out_dir / "manifest.jsonl"
        self.records = load_manifest(self.manifest_path)
        self._next_cap = _max_suffix(self.records, "capture_id", "cap_") + 1
        self._next_burst = _max_suffix(self.records, "burst_id", "b") + 1

    def new_burst_id(self) -> str:
        bid = f"b{self._next_burst:04d}"
        self._next_burst += 1
        return bid

    def new_capture_id(self) -> str:
        cid = f"cap_{self._next_cap:06d}"
        self._next_cap += 1
        return cid

    def append(self, rec: dict) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        with open(self.manifest_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        self.records.append(rec)


def save_frame(
    store: ManifestStore,
    png_bytes: bytes,
    *,
    round_id: str,
    burst_id: str,
    frame_idx: int,
    event_tag: str,
    game_mode: str,
    source: str,
    trigger: str,
    burst_size: int,
    interval_ms: int,
    capture_ms: float | None = None,
    timestamp: str | None = None,
    notes: str = "",
) -> dict:
    size = validate_png_bytes(png_bytes)
    capture_id = store.new_capture_id()
    relpath = make_frame_relpath(round_id, capture_id, frame_idx)
    abs_path = store.out_dir / relpath
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = abs_path.with_suffix(".png.tmp")
    tmp.write_bytes(png_bytes)
    tmp.replace(abs_path)
    rec = {
        "capture_id": capture_id,
        "timestamp": timestamp or now_iso(),
        "sha256": sha256_bytes(png_bytes),
        "round_id": round_id,
        "burst_id": burst_id,
        "frame_idx": int(frame_idx),
        "event_tag": event_tag,
        "game_mode": game_mode,
        "path": relpath,
        "width": size[0],
        "height": size[1],
        "source": source,
        "trigger": trigger,
        "burst_size": int(burst_size),
        "interval_ms": int(interval_ms),
        "capture_ms": round(float(capture_ms), 2) if capture_ms is not None else None,
        "notes": notes,
    }
    store.append(rec)
    return rec


def grab_one(backend: CaptureBackend) -> tuple[bytes, float]:
    t0 = time.perf_counter()
    data = backend.capture()
    dt = (time.perf_counter() - t0) * 1000.0
    validate_png_bytes(data)
    return data, dt


def capture_burst(
    backend: CaptureBackend,
    store: ManifestStore,
    *,
    round_id: str,
    event_tag: str,
    game_mode: str,
    burst_size: int = 4,
    interval_s: float = 0.18,
    trigger: str = "manual_burst",
    notes: str = "",
    first_frame: tuple[bytes, float] | None = None,
) -> list[dict]:
    burst_size = max(1, int(burst_size))
    interval_ms = int(round(interval_s * 1000))
    burst_id = store.new_burst_id()
    saved = []
    for idx in range(burst_size):
        if idx == 0 and first_frame is not None:
            data, cap_ms = first_frame
            validate_png_bytes(data)
        else:
            if idx > 0:
                time.sleep(max(0.0, interval_s))
            data, cap_ms = grab_one(backend)
        rec = save_frame(
            store, data,
            round_id=round_id, burst_id=burst_id, frame_idx=idx,
            event_tag=event_tag, game_mode=game_mode, source=backend.name,
            trigger=trigger, burst_size=burst_size, interval_ms=interval_ms,
            capture_ms=cap_ms, notes=notes,
        )
        saved.append(rec)
    return saved


# ---------------------------------------------------------------------------
# Stats / progress board
# ---------------------------------------------------------------------------

def compute_progress(records: list[dict], quotas: dict[str, int] | None = None) -> dict[str, Any]:
    quotas = dict(quotas or TAG_QUOTAS)
    counts: dict[str, int] = {}
    bursts: dict[str, set] = {}
    for r in records:
        tag = str(r.get("event_tag", ""))
        counts[tag] = counts.get(tag, 0) + 1
        bursts.setdefault(tag, set()).add(str(r.get("burst_id", "")))
    rounds = sorted({str(r.get("round_id", "")) for r in records if r.get("round_id")})
    burst_ids = {str(r.get("burst_id", "")) for r in records if r.get("burst_id")}
    rows = []
    for tag, target in quotas.items():
        n = counts.get(tag, 0)
        rows.append({
            "event_tag": tag,
            "target": target,
            "captured": n,
            "remaining": max(0, target - n),
            "pct": round(min(1.0, n / target), 4) if target > 0 else None,
            "done": n >= target,
            "bursts": len(bursts.get(tag, set())),
        })
    other_counts = {k: v for k, v in counts.items() if k not in quotas}
    met = sum(1 for x in rows if x["done"])
    return {
        "total_frames": len(records),
        "total_target_min": TOTAL_TARGET_MIN,
        "total_remaining_min": max(0, TOTAL_TARGET_MIN - len(records)),
        "total_rounds": len(rounds),
        "rounds": rounds,
        "total_bursts": len(burst_ids),
        "quotas_met": met,
        "quotas_total": len(rows),
        "per_tag": rows,
        "unlisted_tags": other_counts,
        "latest_timestamp": records[-1].get("timestamp") if records else None,
    }


def progress_board_text(progress: dict[str, Any]) -> str:
    lines = []
    lines.append("Track A M0 采集配额进度看板")
    lines.append(f"总帧数: {progress['total_frames']} (最低目标 {progress['total_target_min']}, 差 {progress['total_remaining_min']})  |  "
                 f"round 数: {progress['total_rounds']}  |  burst 数: {progress['total_bursts']}  |  "
                 f"达标类别: {progress['quotas_met']}/{progress['quotas_total']}")
    if progress.get("latest_timestamp"):
        lines.append(f"最近采集时间: {progress['latest_timestamp']}")
    lines.append("")
    lines.append(f"{'event_tag':<14}{'captured':>9}{'target':>8}{'remain':>8}{'bursts':>8}  progress")
    lines.append("-" * 78)
    for row in progress["per_tag"]:
        pct = row["pct"] if row["pct"] is not None else 0.0
        bar_len = 18
        filled = int(round(pct * bar_len))
        bar = "#" * filled + "." * (bar_len - filled)
        flag = " OK " if row["done"] else "    "
        lines.append(
            f"{row['event_tag']:<14}{row['captured']:>9}{row['target']:>8}{row['remaining']:>8}{row['bursts']:>8}  [{bar}] {pct*100:5.1f}%{flag}"
        )
    if progress["unlisted_tags"]:
        lines.append("")
        lines.append(f"未列入配额的 event_tag: {progress['unlisted_tags']}")
    return "\n".join(lines)


def run_vision_gate_stats(records: list[dict], base_dir: Path) -> dict[str, Any]:
    """Diagnostic only: run frozen vision_gate on captured frames; no threshold changes."""
    from vision_gate.gate import analyze_path

    color_counts: dict[str, int] = {}
    scene_counts: dict[str, int] = {}
    operable = 0
    errors: list[dict] = []
    margins: list[float] = []
    margin_rows: list[dict] = []
    flag_counts: dict[str, int] = {}
    by_tag_operable: dict[str, dict[str, int]] = {}
    compute_ms: list[float] = []
    n_ok = 0
    for r in records:
        rel = str(r.get("path", ""))
        p = base_dir / rel
        if not p.exists():
            p2 = ROOT / rel
            if p2.exists():
                p = p2
        if not p.exists():
            errors.append({"capture_id": r.get("capture_id"), "error": f"missing file {rel}"})
            continue
        try:
            res = analyze_path(p)
        except Exception as exc:
            errors.append({"capture_id": r.get("capture_id"), "error": str(exc)})
            continue
        n_ok += 1
        c = res["effective_color"]
        color_counts[c] = color_counts.get(c, 0) + 1
        s = res["scene"]
        scene_counts[s] = scene_counts.get(s, 0) + 1
        op = bool(res["gate_operable"])
        operable += int(op)
        tag = str(r.get("event_tag", ""))
        t = by_tag_operable.setdefault(tag, {"total": 0, "operable": 0})
        t["total"] += 1
        t["operable"] += int(op)
        mr = float(res.get("effective_color_margin_ratio", 0.0))
        margins.append(mr)
        margin_rows.append({
            "image_id": r.get("capture_id"), "path": rel, "event_tag": tag,
            "effective_color": c, "margin_ratio": mr,
            "effective_color_scores": res.get("effective_color_scores"),
            "scene": s, "gate_operable": op,
        })
        for k, v in (res.get("flags") or {}).items():
            if v:
                flag_counts[k] = flag_counts.get(k, 0) + 1
        compute_ms.append(float(res.get("compute_ms", 0.0)))

    def pct(vals, p):
        if not vals:
            return None
        xs = sorted(vals)
        if len(xs) == 1:
            return round(float(xs[0]), 3)
        k = (len(xs) - 1) * (p / 100.0)
        lo, hi = int(np.floor(k)), int(np.ceil(k))
        if lo == hi:
            return round(float(xs[lo]), 3)
        return round(float(xs[lo] + (xs[hi] - xs[lo]) * (k - lo)), 3)

    lowest = sorted(margin_rows, key=lambda x: x["margin_ratio"])[:10]
    return {
        "note": "vision_gate thresholds untouched; diagnostic distribution only (no GT accuracy claim)",
        "n_frames": len(records),
        "n_analyzed": n_ok,
        "errors": errors,
        "effective_color_distribution": color_counts,
        "scene_distribution": scene_counts,
        "gate_operable": {"true": operable, "false": n_ok - operable,
                          "rate": round(operable / n_ok, 4) if n_ok else None},
        "by_event_tag_operable": {k: {**v, "rate": round(v["operable"] / v["total"], 4) if v["total"] else None}
                                  for k, v in sorted(by_tag_operable.items())},
        "color_margin_ratio": {
            "min": pct(margins, 0), "p10": pct(margins, 10), "p50": pct(margins, 50),
            "p90": pct(margins, 90), "p95": pct(margins, 95), "max": pct(margins, 100),
            "lowest_10": lowest,
        },
        "flag_counts": flag_counts,
        "compute_ms": {"p50": pct(compute_ms, 50), "p95": pct(compute_ms, 95), "max": pct(compute_ms, 100)},
    }


def vision_gate_text(stats: dict[str, Any]) -> str:
    lines = ["", "vision_gate 未见新局诊断分布（阈值未改动，仅诊断）"]
    lines.append(f"- 分析帧数: {stats['n_analyzed']}/{stats['n_frames']}，错误: {len(stats['errors'])}")
    lines.append(f"- 有效色分布: {stats['effective_color_distribution']}")
    lines.append(f"- scene 分布: {stats['scene_distribution']}")
    lines.append(f"- gate_operable: {stats['gate_operable']['true']}/{stats['n_analyzed']} "
                 f"({(stats['gate_operable']['rate'] or 0)*100:.1f}%), false={stats['gate_operable']['false']}")
    cm = stats["color_margin_ratio"]
    lines.append(f"- 颜色 margin_ratio: min={cm['min']} p10={cm['p10']} p50={cm['p50']} p90={cm['p90']} p95={cm['p95']} max={cm['max']}")
    if cm["lowest_10"]:
        lines.append("- 最低 margin_ratio 帧（前 5）:")
        for row in cm["lowest_10"][:5]:
            lines.append(f"    {row['image_id']} tag={row['event_tag']} color={row['effective_color']} "
                         f"margin_ratio={row['margin_ratio']} scores={row['effective_color_scores']} scene={row['scene']}")
    lines.append(f"- vision_gate flags 计数: {stats['flag_counts']}")
    lines.append(f"- vision_gate compute_ms P50/P95/max: {stats['compute_ms']['p50']}/{stats['compute_ms']['p95']}/{stats['compute_ms']['max']}")
    lines.append("- 按 event_tag 的 gate_operable 率:")
    for tag, v in stats["by_event_tag_operable"].items():
        lines.append(f"    {tag:<14} {v['operable']}/{v['total']} ({v['rate']*100:.1f}%)")
    if stats["errors"]:
        lines.append(f"- 错误明细（前 5）: {stats['errors'][:5]}")
    lines.append("- 注意：此处只报告分布与低 margin 帧，不自动改标注、不改阈值。")
    return "\n".join(lines)


def cmd_stats(args) -> int:
    out_dir = Path(args.out)
    manifest_path = out_dir / "manifest.jsonl"
    records = load_manifest(manifest_path)
    progress = compute_progress(records)
    print(progress_board_text(progress))
    payload: dict[str, Any] = {"out_dir": str(out_dir), "progress": progress}
    if not args.no_vision_gate:
        if records:
            vg = run_vision_gate_stats(records, out_dir)
            payload["vision_gate"] = vg
            print(vision_gate_text(vg))
        else:
            print("\n(manifest 为空：尚无采集帧，跳过 vision_gate 诊断)")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nJSON 已写入: {args.json_out}")
    return 0


# ---------------------------------------------------------------------------
# CLI actions
# ---------------------------------------------------------------------------

def _print_saved(saved: list[dict]) -> None:
    for r in saved:
        print(f"  + {r['capture_id']} {r['event_tag']} burst={r['burst_id']} f{r['frame_idx']} "
              f"{r['width']}x{r['height']} sha={r['sha256'][:12]} {r['capture_ms']}ms -> {r['path']}")


def cmd_probe(args) -> int:
    """Read-only backend probe: grabs one frame per candidate and discards it."""
    print("== Track A 采集通道只读探查（不启动游戏、不写文件、不发送输入）==")
    results = []
    devices = list_adb_devices()
    print(f"adb devices: {devices or '无'}")
    serial = None
    try:
        serial = detect_waydroid_adb_serial(args.adb_serial)
        print(f"自动选中的 1706x960 adb 设备: {serial}")
    except CaptureError as exc:
        print(f"adb 设备选择失败: {exc}")
    candidates: list[CaptureBackend] = []
    if serial:
        try:
            candidates.append(AdbExecOutBackend(serial))
        except CaptureError as exc:
            print(f"adb backend init fail: {exc}")
    try:
        candidates.append(WaydroidShellBackend())
    except CaptureError as exc:
        print(f"waydroid backend init fail: {exc}")
    for b in candidates:
        times = []
        sizes = []
        err = None
        for _ in range(int(args.probe_runs)):
            try:
                t0 = time.perf_counter()
                data = b.capture()
                dt = (time.perf_counter() - t0) * 1000.0
                w, h = validate_png_bytes(data)
                times.append(dt)
                sizes.append(len(data))
            except Exception as exc:
                err = f"{type(exc).__name__}: {exc}"
                break
        if err:
            print(f"- {b.name}: FAIL ({err})")
            results.append({"backend": b.name, "ok": False, "error": err})
        else:
            print(f"- {b.name}: OK size={w}x{h} runs={len(times)} times_ms={[round(x,1) for x in times]} "
                  f"bytes={sizes} avg_ms={sum(times)/len(times):.1f}")
            results.append({"backend": b.name, "ok": True, "width": w, "height": h,
                            "times_ms": [round(x, 1) for x in times], "avg_ms": round(sum(times)/len(times), 1)})
        b.close()
    ok_names = [r["backend"] for r in results if r["ok"]]
    print(f"\n推荐后端顺序: {ok_names if ok_names else '无可用后端'}")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if ok_names else 1


def cmd_burst(args) -> int:
    backend = make_backend(args.backend, args.adb_serial)
    store = ManifestStore(Path(args.out))
    tag = normalize_event_tag(args.event_tag)
    mode = normalize_game_mode(args.game_mode)
    notes = args.notes or ""
    print(f"Burst: backend={backend.name} round={args.round_id} mode={mode} tag={tag} "
          f"frames={args.frames} interval={args.interval*1000:.0f}ms out={args.out}")
    try:
        for n in range(int(args.count)):
            saved = capture_burst(
                backend, store,
                round_id=args.round_id, event_tag=tag, game_mode=mode,
                burst_size=args.frames, interval_s=args.interval,
                trigger="manual_burst", notes=notes,
            )
            _print_saved(saved)
            if n + 1 < args.count:
                time.sleep(max(0.0, args.gap))
    finally:
        backend.close()
    return 0


def _diff_score(prev_small: np.ndarray | None, data: bytes) -> tuple[float, np.ndarray]:
    with Image.open(io.BytesIO(data)) as im:
        small = np.asarray(im.convert("L").resize((64, 36), Image.BILINEAR), dtype=np.float32)
    if prev_small is None:
        return 0.0, small
    return float(np.abs(small - prev_small).mean()), small


def cmd_change(args) -> int:
    backend = make_backend(args.backend, args.adb_serial)
    store = ManifestStore(Path(args.out))
    tag = normalize_event_tag(args.event_tag)
    mode = normalize_game_mode(args.game_mode)
    print(f"Change-trigger passive capture: backend={backend.name} round={args.round_id} mode={mode} tag={tag} "
          f"threshold={args.threshold} poll={args.poll_interval}s burst={args.frames} interval={args.interval*1000:.0f}ms")
    print("等待画面变化触发连拍（Ctrl-C 结束）...")
    prev = None
    last_burst_t = -1e9
    n_bursts = 0
    t_start = time.time()
    try:
        while True:
            if args.duration and (time.time() - t_start) >= args.duration:
                break
            if args.max_bursts and n_bursts >= args.max_bursts:
                break
            t_poll = time.perf_counter()
            try:
                data, cap_ms = grab_one(backend)
            except CaptureError as exc:
                print(f"  [warn] capture failed: {exc}")
                time.sleep(args.poll_interval)
                continue
            score, prev = _diff_score(prev, data)
            now = time.time()
            if score >= args.threshold and (now - last_burst_t) >= args.cooldown:
                print(f"  变化触发 diff={score:.2f} >= {args.threshold} -> burst")
                saved = capture_burst(
                    backend, store,
                    round_id=args.round_id, event_tag=tag, game_mode=mode,
                    burst_size=args.frames, interval_s=args.interval,
                    trigger="change", first_frame=(data, cap_ms),
                )
                _print_saved(saved)
                n_bursts += 1
                last_burst_t = time.time()
                # refresh prev after burst to avoid re-triggering on burst tail
                try:
                    fresh, _ = grab_one(backend)
                    _, prev = _diff_score(None, fresh)
                except CaptureError:
                    prev = None
            dt = time.perf_counter() - t_poll
            time.sleep(max(0.0, args.poll_interval - dt))
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        backend.close()
    return 0


INTERACTIVE_MENU = {
    "1": "P", "2": "UP", "3": "UPC", "4": "PC", "5": "C",
    "6": "D", "7": "draw_result", "8": "challenge", "9": "animation",
    "0": "7plus",
}
INTERACTIVE_AUX_MENU = {
    "m": "multi_reveal", "r": "round_end", "o": "other", "n": "N",
}


def _read_single_key(prompt: str) -> str:
    if not sys.stdin.isatty():
        line = input(prompt)
        return (line or "q")[0]
    import termios
    import tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        sys.stdout.write(prompt)
        sys.stdout.flush()
        ch = sys.stdin.read(1)
        return ch
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def cmd_interactive(args) -> int:
    backend = make_backend(args.backend, args.adb_serial)
    store = ManifestStore(Path(args.out))
    round_id = args.round_id
    game_mode = normalize_game_mode(args.game_mode)
    event_tag = normalize_event_tag(args.event_tag)
    burst_size = int(args.frames)
    interval = float(args.interval)

    def status():
        return (f"[round={round_id} | mode={game_mode} | tag={event_tag} | "
                f"burst={burst_size}@{interval*1000:.0f}ms | frames={len(store.records)}]")

    print("Track A 交互式被动采集（仅终端按键触发只读截屏；不发送游戏输入）")
    print("按键: b/Enter=连拍  s=单帧  1-9,0=选 tag(m=multi_reveal r=round_end o=other n=N)")
    print("       t=循环全部 tag  g=切换 duo/solo  R=修改 round_id  q=退出")
    print(INTERACTIVE_MENU)
    print("当前: " + status())
    try:
        while True:
            try:
                raw = _read_single_key("\n> ")
            except EOFError:
                break
            key = raw
            if key in ("q", "Q", "\x03", "\x04"):
                break
            if key in ("", "\n", "\r", "b", "B"):
                saved = capture_burst(
                    backend, store, round_id=round_id, event_tag=event_tag,
                    game_mode=game_mode, burst_size=burst_size, interval_s=interval,
                    trigger="interactive_hotkey",
                )
                _print_saved(saved)
            elif key in ("s", "S"):
                saved = capture_burst(
                    backend, store, round_id=round_id, event_tag=event_tag,
                    game_mode=game_mode, burst_size=1, interval_s=interval,
                    trigger="interactive_single",
                )
                _print_saved(saved)
            elif key in INTERACTIVE_MENU:
                event_tag = INTERACTIVE_MENU[key]
            elif key in INTERACTIVE_AUX_MENU:
                event_tag = INTERACTIVE_AUX_MENU[key]
            elif key in ("t", "T"):
                i = EVENT_TAGS.index(event_tag)
                event_tag = EVENT_TAGS[(i + 1) % len(EVENT_TAGS)]
            elif key in ("g", "G"):
                game_mode = "solo" if game_mode == "duo" else "duo"
            elif key == "R":
                try:
                    new_round = input("新的 round_id: ").strip()
                    if new_round:
                        round_id = new_round
                except EOFError:
                    pass
            else:
                print(f"未知按键 {key!r}")
            print(status())
    except KeyboardInterrupt:
        print("\n已退出。")
    finally:
        backend.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Track A M0 被动只读截屏采集工具（零桌面控制，独立输出目录）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python tools/capture_track_a.py probe\n"
            "  python tools/capture_track_a.py burst --round-id r20261218_01 --event-tag P --game-mode duo --frames 4 --interval 0.18\n"
            "  python tools/capture_track_a.py interactive --round-id r20261218_01 --game-mode duo\n"
            "  python tools/capture_track_a.py change --round-id r20261218_01 --event-tag animation --game-mode duo\n"
            "  python tools/capture_track_a.py stats\n"
        ),
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add_common(p):
        p.add_argument("--out", default=str(DEFAULT_OUT_DIR), help="采集输出目录（默认 data/captures_track_a_v1）")
        p.add_argument("--backend", default="auto", choices=["auto", "adb", "waydroid"])
        p.add_argument("--adb-serial", default=WAYDROID_ADB_SERIAL_DEFAULT, help="指定 adb 设备序列号（默认读 WAYDROID_ADB_SERIAL/ANDROID_SERIAL，否则自动选 1706x960 设备）")

    p_probe = sub.add_parser("probe", help="只读探查可用截屏通道（不保存帧）")
    p_probe.add_argument("--adb-serial", default=WAYDROID_ADB_SERIAL_DEFAULT)
    p_probe.add_argument("--probe-runs", type=int, default=2)
    p_probe.add_argument("--json-out", default=None)
    p_probe.set_defaults(func=cmd_probe)

    p_burst = sub.add_parser("burst", help="立即连拍 N 帧（间隔 ~150-200ms）")
    add_common(p_burst)
    p_burst.add_argument("--round-id", required=True)
    p_burst.add_argument("--event-tag", required=True)
    p_burst.add_argument("--game-mode", default="duo")
    p_burst.add_argument("--frames", type=int, default=4, help="每次连拍帧数（建议 3-5）")
    p_burst.add_argument("--interval", type=float, default=0.18, help="连拍间隔秒（建议 0.15-0.20）")
    p_burst.add_argument("--count", type=int, default=1, help="连拍次数")
    p_burst.add_argument("--gap", type=float, default=1.0, help="多次连拍间隔秒")
    p_burst.add_argument("--notes", default="")
    p_burst.set_defaults(func=cmd_burst)

    p_int = sub.add_parser("interactive", help="终端快捷键交互采集")
    add_common(p_int)
    p_int.add_argument("--round-id", required=True)
    p_int.add_argument("--event-tag", default="P")
    p_int.add_argument("--game-mode", default="duo")
    p_int.add_argument("--frames", type=int, default=4)
    p_int.add_argument("--interval", type=float, default=0.18)
    p_int.set_defaults(func=cmd_interactive)

    p_ch = sub.add_parser("change", help="画面变化触发的被动连拍")
    add_common(p_ch)
    p_ch.add_argument("--round-id", required=True)
    p_ch.add_argument("--event-tag", default="animation")
    p_ch.add_argument("--game-mode", default="duo")
    p_ch.add_argument("--frames", type=int, default=4)
    p_ch.add_argument("--interval", type=float, default=0.18)
    p_ch.add_argument("--threshold", type=float, default=6.0, help="64x36 灰度平均绝对差阈值")
    p_ch.add_argument("--poll-interval", type=float, default=0.2)
    p_ch.add_argument("--cooldown", type=float, default=1.5)
    p_ch.add_argument("--duration", type=float, default=0.0, help="运行秒数，0=直到 Ctrl-C")
    p_ch.add_argument("--max-bursts", type=int, default=0, help="最多触发几次，0=不限")
    p_ch.set_defaults(func=cmd_change)

    p_stats = sub.add_parser("stats", help="离线汇总：配额进度看板 + vision_gate 分布")
    p_stats.add_argument("--out", default=str(DEFAULT_OUT_DIR))
    p_stats.add_argument("--no-vision-gate", action="store_true")
    p_stats.add_argument("--json-out", default=None)
    p_stats.set_defaults(func=cmd_stats)
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except (CaptureError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
