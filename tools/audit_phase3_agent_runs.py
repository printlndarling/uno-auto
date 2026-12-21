#!/usr/bin/env python3
"""Read-only Phase 3 audit of the four real Waydroid agent runs.

Reads only existing logs/frames and writes diagnostic crops + audit_report.md
under runs/phase3_tactical_audit/.  Never touches the device, never taps.
"""
from __future__ import annotations
import json, sys
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runs/phase3_tactical_audit"
DIAG = OUT / "diag"
RUNS = {
    "165642": ROOT / "runs/agent_supervised_20261219_165642",
    "170642": ROOT / "runs/agent_auto_20261219_170642",
    "170848": ROOT / "runs/agent_auto_20261219_170848",
    "171147": ROOT / "runs/agent_auto_20261219_171147",
}
DRAWN = [
    ("165642", 206, "红7"), ("165642", 399, "红8"),
    ("170642", 58, "红7"), ("170848", 436, "黄8"),
]
OVERLAY_COLORS = [(0,210,255),(0,150,90),(255,40,40),(255,220,0),(230,30,30)]
# Current production crop (x, y, side) used before Phase 3 fix.
CUR_CROP = (945, 540, 440)
# Tight drawn-card face crop observed on the 4 real popup frames.
TIGHT_CROP = (825, 385, 1065, 562)


def load_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def clean_overlay(rgb: np.ndarray) -> np.ndarray:
    """Remove exact diagnostic overlay strokes for crop inspection."""
    m = np.zeros(rgb.shape[:2], np.uint8)
    for r, g, b in OVERLAY_COLORS:
        m |= ((rgb[..., 0] == r) & (rgb[..., 1] == g) & (rgb[..., 2] == b)).astype(np.uint8)
    m = cv2.dilate(m, np.ones((3, 3), np.uint8), iterations=1) * 255
    return cv2.inpaint(rgb, m, 3, cv2.INPAINT_TELEA)


def audit_drawn() -> list[str]:
    lines = ["## Bug C — draw_result drawn-card crop diagnostics", ""]
    for run, frame, truth in DRAWN:
        p = RUNS[run] / f"frame_{frame:06d}_rec.png"
        rgb = np.asarray(Image.open(p).convert("RGB"))
        clean = clean_overlay(rgb)
        x, y, s = CUR_CROP
        cur = rgb[y:y+s, x:x+s]
        cln = clean[y:y+s, x:x+s]
        tx0, ty0, tx1, ty1 = TIGHT_CROP
        tight = clean[ty0:ty1, tx0:tx1]
        Image.fromarray(cur).save(DIAG / f"{run}_{frame}_cur.png")
        Image.fromarray(cln).save(DIAG / f"{run}_{frame}_clean.png")
        Image.fromarray(tight).save(DIAG / f"{run}_{frame}_tight.png")
        # Side-by-side diagnosis strip (raw current crop | cleaned | tight face)
        panels = []
        for a, title in ((cur, "current 440"), (cln, "clean 440"), (tight, "tight face")):
            im = Image.fromarray(a).resize((330, 330))
            canvas = Image.new("RGB", (330, 354), (20, 20, 20))
            canvas.paste(im, (0, 24))
            ImageDraw.Draw(canvas).text((6, 5), f"{run} f{frame} {title}", fill=(255, 255, 255))
            panels.append(canvas)
        strip = Image.new("RGB", (330 * 3, 354))
        for i, im in enumerate(panels):
            strip.paste(im, (i * 330, 0))
        strip.save(DIAG / f"drawn_{run}_{frame}_diag.png")
        lines.append(
            f"- `{run}` f{frame} truth={truth}: saved `diag/{run}_{frame}_cur.png` "
            f"(old crop x={x},y={y},s={s}), `_clean.png`, `_tight.png` "
            f"(face box x={tx0}..{tx1},y={ty0}..{ty1}). Old crop includes popup "
            f"panel/overlay and puts the card small off-centre -> classifier `unknown`."
        )
    lines += ["", "Root cause: `_recognize_drawn_card` used the wide 440px crop below/around "
              "the popup; the actual drawn face is ~235x177px at x=825..1065,y=385..562. "
              "Fix: tight face crop + top-left corner-glyph synthetic card reconstruction "
              "using existing `top_color`/`top_symbol` heads.", ""]
    return lines


def audit_bug_a() -> list[str]:
    jobs = load_jsonl(RUNS["170848"] / "agent_audit.jsonl")
    rows = [r for r in jobs if 470 <= int(r.get("frame_idx", -1)) <= 520]
    no_d = [r for r in rows if r.get("action_kind") == "N" and r.get("scene") == "normal"]
    lines = ["## Bug A — 170848 self-turn no playable card, never tapped D", ""]
    for r in rows:
        lines.append(
            f"- f{r.get('frame_idx')}: scene={r.get('scene')} operable={r.get('gate_operable')} "
            f"hand={r.get('hand_count')} top={r.get('top_card_label')} "
            f"action={r.get('action_kind')} reason={r.get('reason')} exec={r.get('execution')}"
        )
    lines += ["", f"- Count of normal N frames in f470..f520: {len(no_d)}. "
              "No frame reports `float_gate_blocked`; the engine returns early on "
              "`hand_card_unparsed:unknown` before the float-truth check. "
              "Fix principle: confirmed self normal turn + zero floated cards => "
              "immediately emit `D` (except active +2 auto-penalty wait).", ""]
    return lines


def audit_bug_b() -> list[str]:
    rows = load_jsonl(RUNS["171147"] / "agent_audit.jsonl")
    sel = [r for r in rows if 70 <= int(r.get("frame_idx", -1)) <= 112]
    taps = load_jsonl(RUNS["171147"] / "taps.jsonl")
    guard = load_jsonl(RUNS["171147"] / "agent_guard.jsonl")
    lines = ["## Bug B — 171147 f74 wild -> color_select fallback", ""]
    for r in sel:
        if r.get("scene") in ("color_select", "draw_result") or r.get("action_kind") in ("PC", "UPC", "C") or r.get("execution"):
            lines.append(
                f"- f{r.get('frame_idx')}: scene={r.get('scene')} operable={r.get('gate_operable')} "
                f"action={r.get('action_kind')} {r.get('action_line')} reason={r.get('reason')} "
                f"stable={r.get('stable')} rec={r.get('recommend')} exec={r.get('execution')}"
            )
    lines.append(f"- taps f74..f110: {[t for t in taps if 70 <= int(t.get('frame_idx', -1)) <= 112]}")
    lines.append(f"- guard popup events: {[g for g in guard if 'popup' in str(g.get('reason','')) or 'popup' in str(g.get('event',''))]}")
    lines += ["", "Root cause: (1) 1200ms popup poll is shorter than the wild fly-in animation "
              "(popup appears ~32 frames later, f106); (2) debouncer requires 2 stable frames, "
              "so single color_select frame f106 was never recommended; (3) no independent "
              "main-loop C takeover when inline PC poll timed out. Real positive wheel "
              "`data/captures_track_a_v1/frames/r20261218_04/cap_000312_f00.png`; negatives "
              "cap137/cap505/g14. Fix: gate guards + 2400ms/40ms poll + immediate standalone "
              "`C <best_color>` takeover bypassing debounce/turn-lock/cooldown.", ""]
    return lines


def build_report() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    DIAG.mkdir(parents=True, exist_ok=True)
    lines = ["# Phase 3 real-run audit (read-only)", ""]
    lines.append("## Scene / event index of the 4 runs")
    for tag, d in RUNS.items():
        evs = load_jsonl(d / "shadow_events.jsonl")
        aud = load_jsonl(d / "agent_audit.jsonl")
        scenes: dict[str, int] = {}
        for r in aud:
            scenes[str(r.get("scene"))] = scenes.get(str(r.get("scene")), 0) + 1
        lines.append(f"### {tag} — {d.name}")
        lines.append(f"- audit frames={len(aud)} scenes={scenes}")
        for ev in evs:
            lines.append(
                f"  - f{ev.get('frame_idx')} scene={ev.get('scene')} "
                f"top={ev.get('top_card_label')} hand={ev.get('hand_count')} "
                f"action={ev.get('recommended_action')} reason={ev.get('reason')} "
                f"exec={(ev.get('execution') or {}).get('status')}"
            )
        lines.append("")
    lines += audit_bug_a()
    lines += audit_bug_b()
    lines += audit_drawn()
    (OUT / "audit_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {OUT / 'audit_report.md'}")


if __name__ == "__main__":
    build_report()
