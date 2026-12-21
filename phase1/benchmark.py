"""Phase 1 benchmark orchestrator: screenshots -> HTTP inference -> parse ->
coordinate mapping -> overlay -> statistics.  No clicking, no state machine.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import time
from collections import defaultdict
from pathlib import Path
from typing import Optional

from .annotations import load as load_annotations
from .client import LlamaClient, InferenceResult
from .config import Config
from .imageops import PreparedImage, draw_overlay, prepare
from .prompt import STATE_PROBE, build_system_prompt
from .protocol import parse_action, map_to_crop
from .report import build_summary, evaluate_row, render_markdown

JSON_RE = re.compile(r"\{.*\}", re.DOTALL)


def _jsonl_append(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def _now() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _parse_probe(text: str) -> Optional[dict]:
    s = (text or "").strip().strip("`").strip()
    m = JSON_RE.search(s)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return d if isinstance(d, dict) else None


class Benchmark:
    def __init__(self, cfg: Config, run_id: str, *, annotations_path: Optional[Path] = None,
                 images: Optional[list[Path]] = None, targets: Optional[list[str]] = None,
                 max_tokens_list: Optional[list[int]] = None, extra_latency: Optional[int] = None,
                 probe: Optional[bool] = None, overlay: bool = True, note: str = "",
                 system_prompt: Optional[str] = None, probe_prompt: Optional[str] = None,
                 prompt_version: str = "v150"):
        self.cfg = cfg
        self.run_id = run_id
        self.run_dir = cfg.path("runs") / run_id
        self.overlay_dir = cfg.path("overlays") / run_id
        self.client = LlamaClient(cfg)
        self.system_prompt = system_prompt if system_prompt is not None else build_system_prompt(cfg.game.get("mode", "solo"))
        self.probe_prompt = probe_prompt if probe_prompt is not None else STATE_PROBE
        self.prompt_version = prompt_version
        self.user_instruction = cfg.inference.get("user_instruction", "")
        self.annotations_path = annotations_path or cfg.path("annotations")
        self.annotations = {r["image_id"]: r for r in load_annotations(self.annotations_path)}
        self.images = images
        self.targets = targets or list(cfg.image["variants"])
        self.max_tokens_list = max_tokens_list or list(cfg.protocol["max_tokens_variants"])
        self.extra_latency = int(cfg.benchmark.get("extra_latency_repeats", 0) if extra_latency is None else extra_latency)
        self.probe = bool(cfg.raw.get("probe", {}).get("enabled", False) if probe is None else probe)
        self.probe_max_tokens = int(cfg.raw.get("probe", {}).get("max_tokens", 192))
        self.overlay = overlay
        self.note = note

    # ---- dataset -------------------------------------------------------
    def records(self) -> list[dict]:
        if self.images is not None:
            out = []
            for p in self.images:
                p = Path(p)
                rel = p.resolve().relative_to(self.cfg.root.resolve()).as_posix()
                ann = next((r for r in self.annotations.values() if r["image_path"] == rel or r["image_id"] == p.stem), None)
                out.append(ann or {"image_id": p.stem, "image_path": rel, "crop": None})
            return out
        recs = load_annotations(self.annotations_path)
        return [r for r in recs if (self.cfg.root / r["image_path"]).exists()]

    # ---- single inference ---------------------------------------------
    def _infer_once(self, rec: dict, prepared: PreparedImage, variant: str, target: str,
                    max_tokens: int) -> dict:
        res = self.client.chat(prepared, self.system_prompt, self.user_instruction, max_tokens=max_tokens)
        action = parse_action(res.content, self.cfg.fence)
        row: dict = {
            "run_id": self.run_id,
            "variant": variant,
            "image_id": rec["image_id"],
            "image_target": target,
            "max_tokens": max_tokens,
            "crop_box": list(prepared.crop_box),
            "crop_size": list(prepared.crop_size),
            "sent_size": list(prepared.sent_size),
            "action": action.as_dict(),
            "action_kind": action.kind,
            "x_norm": action.x_norm,
            "y_norm": action.y_norm,
            "color": action.color,
            "parse_note": action.note,
            "x_crop": None,
            "y_crop": None,
            "x_screen": None,
            "y_screen": None,
            "wall_ms": round(res.wall_ms, 2),
            "http_status": res.http_status,
            "finish_reason": res.finish_reason,
            "error": res.error,
            "worker_seconds": round(time.time(), 3),
        }
        row.update(self._timing_fields(res))
        if error := res.error:
            row["parse_note"] = row["parse_note"] or f"http_error:{error[:120]}"
        if action.has_coords:
            # §5.3: normalized model coords -> ORIGINAL cropped-canvas pixels.
            xc, yc = map_to_crop(action.x_norm, action.y_norm, prepared.crop_size[0], prepared.crop_size[1])
            row["x_crop"], row["y_crop"] = xc, yc
            origin = rec.get("screen_origin") or [0, 0]
            row["x_screen"], row["y_screen"] = int(origin[0]) + xc, int(origin[1]) + yc
        gt = self.annotations.get(rec["image_id"])
        row.update(evaluate_row(row, gt))
        return row

    @staticmethod
    def _timing_fields(res: InferenceResult) -> dict:
        t = res.timings or {}
        u = res.usage or {}
        return {
            "server_prompt_n": t.get("prompt_n"),
            "server_prompt_ms": t.get("prompt_ms"),
            "server_predicted_n": t.get("predicted_n"),
            "server_predicted_ms": t.get("predicted_ms"),
            "prompt_tokens": u.get("prompt_tokens"),
            "completion_tokens": u.get("completion_tokens"),
            "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
        }

    def _overlay(self, rec: dict, prepared: PreparedImage, row: dict) -> None:
        if not self.overlay:
            return
        gt = self.annotations.get(rec["image_id"])
        out = self.overlay_dir / f"{rec['image_id']}__{row['variant']}.png"
        draw_overlay(
            prepared, out,
            action_kind=row["action_kind"],
            x_crop=row.get("x_crop"), y_crop=row.get("y_crop"),
            label=f"{row['variant']} -> {row['action_kind']} ({row.get('x_norm')},{row.get('y_norm')}) {row.get('color') or ''}",
            gt_boxes=(gt or {}).get("clickable_boxes") if (gt or {}).get("annotated_by") == "human" else None,
            fence=self.cfg.fence,
            color_hint=row.get("color"),
        )
        row["overlay"] = out.relative_to(self.cfg.root).as_posix()

    # ---- run ------------------------------------------------------------
    def run(self) -> dict:
        ok, msg = self.client.health()
        if not ok:
            raise RuntimeError(f"llama-server is not healthy at {self.cfg.server['base_url']}: {msg}")
        recs = self.records()
        if not recs:
            raise RuntimeError(f"no images found (screenshots dir / annotations: {self.annotations_path})")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.overlay_dir.mkdir(parents=True, exist_ok=True)

        # Ready to reproduce: snapshot the effective config + exact prompts + server identity.
        (self.run_dir / "config_snapshot.json").write_text(json.dumps(self.cfg.raw, ensure_ascii=False, indent=2), encoding="utf-8")
        (self.run_dir / "system_prompt.txt").write_text(self.system_prompt, encoding="utf-8")
        (self.run_dir / "probe_prompt.txt").write_text(self.probe_prompt, encoding="utf-8")
        try:
            server_models = self.client.models()
        except Exception as exc:  # noqa: BLE001
            server_models = {"error": str(exc)}

        pred_rows, extra_rows, probe_rows, warmups = [], [], [], []
        variant_ids = [f"{t}_mt{mt}" for t in self.targets for mt in self.max_tokens_list]

        for variant, target, mt in [(v, v.rsplit("_mt", 1)[0], int(v.rsplit("_mt", 1)[1])) for v in variant_ids]:
            # Mandatory warmup with a real screenshot (not timed, not recorded as data).
            prepared_cache: dict[tuple[str, str], PreparedImage] = {}
            first = recs[0]
            p0 = self._prepare(first, target, prepared_cache)
            w = self.client.chat(p0, self.system_prompt, self.user_instruction, max_tokens=mt)
            warmups.append({"variant": variant, "content": w.content, "wall_ms": round(w.wall_ms, 1),
                            "error": w.error, "usage": w.usage})

            for rec in recs:
                prepared = self._prepare(rec, target, prepared_cache)
                row = self._infer_once(rec, prepared, variant, target, mt)
                row["warm"] = False
                self._overlay(rec, prepared, row)
                pred_rows.append(row)

            # Latency-only repeats: never counted as recognition samples.
            for i in range(self.extra_latency):
                for rec in recs:
                    prepared = self._prepare(rec, target, prepared_cache)
                    res = self.client.chat(prepared, self.system_prompt, self.user_instruction, max_tokens=mt)
                    row = {"run_id": self.run_id, "variant": variant, "image_id": rec["image_id"],
                           "image_target": target, "max_tokens": mt, "wall_ms": round(res.wall_ms, 2),
                           "http_status": res.http_status, "finish_reason": res.finish_reason,
                           "error": res.error}
                    row.update(self._timing_fields(res))
                    extra_rows.append(row)

            if self.probe:
                for rec in recs:
                    prepared = self._prepare(rec, target, prepared_cache)
                    res = self.client.chat(prepared, self.probe_prompt, "请输出 JSON：", max_tokens=self.probe_max_tokens)
                    parsed = _parse_probe(res.content)
                    prow = {"run_id": self.run_id, "variant": variant, "image_id": rec["image_id"],
                            "image_target": target, "max_tokens": self.probe_max_tokens,
                            "raw": res.content, "probe": parsed, "probe_parsed": parsed is not None,
                            "wall_ms": round(res.wall_ms, 2), "error": res.error}
                    gt = self.annotations.get(rec["image_id"])
                    prow["annotated"] = bool(gt and gt.get("annotated_by") == "human")
                    if prow["annotated"] and parsed is not None:
                        from .report import normalize_card, normalize_color
                        prow["top_card_ok"] = normalize_card(parsed.get("top_card")) == normalize_card(gt.get("top_card"))
                        prow["effective_color_ok"] = normalize_color(parsed.get("effective_color")) == normalize_color(gt.get("effective_color"))
                        prow["countdown_ok"] = str(parsed.get("countdown_s")) == str(gt.get("countdown_s"))
                    probe_rows.append(prow)

        _jsonl_append(self.run_dir / "predictions.jsonl", pred_rows)
        _jsonl_append(self.run_dir / "latency_only.jsonl", extra_rows)
        _jsonl_append(self.run_dir / "probe.jsonl", probe_rows)

        n_ann = sum(1 for r in recs if (self.annotations.get(r["image_id"]) or {}).get("annotated_by") == "human")
        meta = {
            "run_id": self.run_id,
            "generated_at": _now(),
            "base_url": self.cfg.server["base_url"],
            "model": self.cfg.server.get("model", ""),
            "prompt_version": self.prompt_version,
            "system_prompt_sha256": __import__("hashlib").sha256(self.system_prompt.encode("utf-8")).hexdigest(),
            "probe_prompt_sha256": __import__("hashlib").sha256(self.probe_prompt.encode("utf-8")).hexdigest(),
            "n_images": len(recs),
            "n_annotated": n_ann,
            "targets": self.targets,
            "max_tokens": self.max_tokens_list,
            "extra_latency_repeats": self.extra_latency,
            "probe_enabled": self.probe,
            "warmups": warmups,
            "server_models": server_models,
            "note": self.note or ("annotated dataset" if n_ann else "NO human annotations yet: latency/protocol only, accuracy is n/a"),
        }
        summary = build_summary(pred_rows, probe_rows, extra_rows, self.annotations, self.cfg, meta)
        summary["notes"] = [
            "Ground truth comes only from data/annotations/annotations.jsonl written by a human (annotated_by == 'human').",
            "Latency is client wall-clock per HTTP request against a warm llama-server; P95 budget 2500 ms per §7.4.",
            "Coordinates are mapped from model 0..1000 space to original crop pixels with round((x/1000)*(W_c-1)); no 32-align rounding.",
            "Extra latency-only repeats are excluded from recognition samples.",
        ]
        if n_ann == 0:
            summary["notes"].append("No annotated images in this run: accuracy metrics are intentionally n/a.")
        (self.run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=list), encoding="utf-8")
        (self.run_dir / "report.md").write_text(render_markdown(summary), encoding="utf-8")
        return summary

    def _prepare(self, rec: dict, target: str, cache: dict) -> PreparedImage:
        key = (rec["image_id"], target)
        if key not in cache:
            imcfg = self.cfg.image
            cache[key] = prepare(
                self.cfg.root / rec["image_path"], target,
                crop=tuple(rec["crop"]) if rec.get("crop") else None,
                allow_upscale=bool(imcfg.get("allow_upscale", False)),
                pad_to_multiple=int(imcfg.get("pad_to_multiple", 0)),
                resample=imcfg.get("resample", "lanczos"),
                fmt=imcfg.get("encode_format", "png"),
            )
        return cache[key]
