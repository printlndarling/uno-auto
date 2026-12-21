"""Command line entry point for Phase 1.

    python -m phase1 smoke [--image PATH]
    python -m phase1 bench --run-id NAME [--images ...] [--targets ...] [--max-tokens ...] [--probe] [--extra-latency N]
    python -m phase1 report --run-id NAME
    python -m phase1 selftest
    python -m phase1 annotate {init|set|list|validate|progress}
    python -m phase1 analyze-errors --run-id NAME
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path

from .annotations import load as load_annotations
from .benchmark import Benchmark, _jsonl_append
from .client import LlamaClient
from .config import load_config
from .imageops import prepare
from .prompt import build_system_prompt
from .tuned_prompts import get_prompt_set
from .protocol import parse_action
from .report import build_summary, evaluate_row, render_markdown


def cmd_smoke(cfg, args) -> int:
    c = LlamaClient(cfg)
    ok, msg = c.health()
    print(f"server health: ok={ok} ({msg.strip()[:80]})")
    if not ok:
        return 1
    models = c.models()
    m = models["data"][0]
    print(f"server model: id={m['id']} modalities_in={m.get('architecture', {}).get('input_modalities')} "
          f"n_params={m.get('meta', {}).get('n_params')} ftype={m.get('meta', {}).get('ftype')}")
    image = Path(args.image) if args.image else sorted(cfg.path("raw_screenshots").glob("*.png"))[-1]
    print(f"probe image: {image}")
    out = {"image": str(image), "health": ok, "server_model": m, "requests": []}
    sys_prompt = build_system_prompt(cfg.game.get("mode", "solo"))

    # Real perception request with a simple question (proves the image reaches the encoder).
    cp = [prep for prep in [prepare(image, args.perception_target)]][0]
    pr = c.chat(cp, "你是图像描述助手，只输出简洁答案。",
                "请用一句话描述这张截图里最显眼的中文文字或按钮文字，不要解释。", max_tokens=48)
    print(f"[perception] {pr.content!r} tokens={pr.usage.get('prompt_tokens')} wall={pr.wall_ms:.0f}ms")
    out["requests"].append({"kind": "perception", **pr.as_dict(), "sent_size": list(cp.sent_size)})

    for target in args.targets:
        imp = prepare(image, target)
        for mt in args.max_tokens:
            r = c.chat(imp, sys_prompt, cfg.inference["user_instruction"], max_tokens=mt)
            a = parse_action(r.content, cfg.fence)
            xc = yc = None
            if a.has_coords:
                from .protocol import map_to_crop
                xc, yc = map_to_crop(a.x_norm, a.y_norm, imp.crop_size[0], imp.crop_size[1])
            rec = {
                "kind": "action", "target": target, "max_tokens": mt,
                "sent_size": list(imp.sent_size), "crop_size": list(imp.crop_size),
                "action": a.as_dict(), "mapped_crop_px": [xc, yc],
                "wall_ms": round(r.wall_ms, 1), "finish_reason": r.finish_reason,
                "prompt_tokens": (r.usage or {}).get("prompt_tokens"),
                "completion_tokens": (r.usage or {}).get("completion_tokens"),
                "server_prompt_ms": (r.timings or {}).get("prompt_ms"),
                "server_predicted_ms": (r.timings or {}).get("predicted_ms"),
                "error": r.error,
            }
            out["requests"].append(rec)
            print(f"[{target} mt={mt}] raw={r.content!r} parsed={a.kind} note={a.note} "
                  f"crop_px={xc},{yc} wall={r.wall_ms:.0f}ms prompt_tok={rec['prompt_tokens']} "
                  f"finish={r.finish_reason} err={r.error}")
    if args.out:
        Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"saved {args.out}")
    return 0


def cmd_bench(cfg, args) -> int:
    run_id = args.run_id or _dt.datetime.now().strftime("run_%Y%m%d_%H%M%S")
    images = [Path(p) for p in args.images] if args.images else None
    targets = [t for t in args.targets.split(",")] if args.targets else None
    mts = [int(x) for x in args.max_tokens.split(",")] if args.max_tokens else None
    pset = get_prompt_set(args.prompt_version, cfg.game.get("mode", "solo"))
    b = Benchmark(cfg, run_id, images=images, annotations_path=(Path(args.annotations) if args.annotations else None),
                  targets=targets, max_tokens_list=mts,
                  extra_latency=args.extra_latency, probe=(True if args.probe else None),
                  overlay=not args.no_overlay, note=args.note or "",
                  system_prompt=pset["system"], probe_prompt=pset["probe"],
                  prompt_version=pset["version"])
    s = b.run()
    print(render_markdown(s))
    print(f"\nrun artifacts: {b.run_dir}")
    return 0


def cmd_report(cfg, args) -> int:
    run_dir = cfg.path("runs") / args.run_id
    def rd(name):
        p = run_dir / name
        if not p.exists():
            return []
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    pred = rd("predictions.jsonl")
    probe = rd("probe.jsonl")
    extra = rd("latency_only.jsonl")
    old = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    anns = {r["image_id"]: r for r in load_annotations(cfg.path("annotations"))}
    # Re-evaluate every prediction row against the CURRENT human annotations.
    # (Rows were evaluated at bench time, when annotations may have been empty;
    #  never trust stale annotated/kind_ok/color_ok/coord_hit flags here.)
    eval_keys = ("annotated", "kind_ok", "color_ok", "coord_hit")
    reeval = []
    for r in pred:
        base = {k: v for k, v in r.items() if k not in eval_keys}
        base.update(evaluate_row(r, anns.get(r.get("image_id"))))
        reeval.append(base)
    pred = reeval
    meta = dict(old.get("metadata", {}))
    run_images = {r["image_id"] for r in pred} | {r["image_id"] for r in probe}
    meta["n_annotated"] = sum(1 for i in run_images if (anns.get(i) or {}).get("annotated_by") == "human")
    rerender_at = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    if meta.get("n_annotated", 0) > 0:
        note = str(meta.get("note", ""))
        stale = "No human annotations yet: accuracy n/a; latency/protocol/probe only (screening-scale, NOT acceptance)."
        if stale in note:
            note = note.replace(stale, "Original run-time note recorded before annotations; accuracy below is recomputed live against current official annotations (screening-scale, NOT acceptance).")
        meta["note"] = note
        meta["accuracy_annotation_note"] = (
            f"Accuracy re-evaluated at {rerender_at} against current official annotations; "
            "original run files remain untouched when --no-write is used."
        )
    summary = build_summary(pred, probe, extra, anns, cfg, meta)
    notes = [n for n in old.get("notes", []) if "No annotated images in this run" not in n]
    if meta.get("n_annotated", 0) > 0:
        notes.append(
            f"Accuracy metrics in this re-render were evaluated at {rerender_at} against current records in "
            "data/annotations/annotations.jsonl; original run artifacts were not modified when --no-write was used."
        )
    summary["notes"] = notes
    md = render_markdown(summary)
    if not args.no_write:
        (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=list), encoding="utf-8")
        (run_dir / "report.md").write_text(md, encoding="utf-8")
    if args.out:
        out = Path(args.out)
        if not out.is_absolute():
            out = cfg.root / out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        print(f"report written: {out}")
    if not args.quiet:
        print(md)
    return 0


def cmd_analyze_errors(cfg, args) -> int:
    from .analysis import analyze_errors
    res = analyze_errors(cfg, args.run_id, args.out, args.out_dir)
    s = res["stats"]
    print(f"analysis written: {res['md']}")
    print(f"artifacts: {res['dir']}")
    print(f"images={s['n_images']} predictions={s['n_predictions']} probe_rows={s['n_probe_rows']} "
          f"annotation_state={s['annotation_state']['counts']}")
    return 0


def cmd_selftest(cfg, args) -> int:
    from .protocol import PROTOCOL_RE
    cases = [
        ("P 500 900", "P"), ("UP 120 880", "UP"), ("PC 300 700 R", "PC"),
        ("UPC 999 1000 B", "UPC"), ("C G", "C"), ("D", "D"), ("N", "N"),
        ("`P 10 600`", "P"), (" P 10 560 \n", "P"), ("P 1001 500", "N"),
        ("P 100 200", "N"), ("PC 10 600 Z", "N"), ("UPC 10 600", "N"),
        ("P 1 2 extra", "N"), ("p 1 2", "N"), ("P 12345 600", "N"),
        ("```\nP 1 600\n```", "N"), ("P 002 0600", "P"), ("", "N"),
        ("UPC 1000 1000 G", "UPC"), ("C R", "C"), ("PC 0 1000 Y", "PC"), ("PC 0 0 Y", "N"),
        ("UP 0 1000", "UP"), ("P 500 550", "P"), ("P 500 549", "N"),
    ]
    bad = 0
    for text, exp in cases:
        a = parse_action(text, cfg.fence)
        got = a.kind
        mark = "ok" if got == exp else "FAIL"
        if got != exp:
            bad += 1
        print(f"{mark:4} {text!r:24} -> {got:4} (expected {exp}) note={a.note}")
    print(f"protocol selftest: {len(cases)-bad}/{len(cases)} passed; fence={cfg.fence}")
    return 0 if bad == 0 else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m phase1", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config/phase1.toml")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("smoke", help="health check + one real multimodal request + action-protocol requests")
    p.add_argument("--image", default=None)
    p.add_argument("--targets", nargs="*", default=["original", "1024", "960"])
    p.add_argument("--max-tokens", nargs="*", type=int, default=[32, 48])
    p.add_argument("--perception-target", default="1024")
    p.add_argument("--out", default="logs/smoke_result.json")

    p = sub.add_parser("bench", help="run the offline benchmark and write runs/<id>/")
    p.add_argument("--run-id", default=None)
    p.add_argument("--images", nargs="*", default=None)
    p.add_argument("--annotations", default=None, help="override annotations JSONL path (default from config)")
    p.add_argument("--targets", default=None, help="comma list, default from config")
    p.add_argument("--max-tokens", default=None, help="comma list, default from config")
    p.add_argument("--extra-latency", type=int, default=None)
    p.add_argument("--probe", action="store_true")
    p.add_argument("--no-overlay", action="store_true")
    p.add_argument("--note", default="")
    p.add_argument("--prompt-version", choices=["v150", "tuned"], default="v150",
                   help="prompt version for diagnostic A/B (default frozen v1.50)")

    p = sub.add_parser("report", help="re-render a run's report from predictions + current annotations")
    p.add_argument("--run-id", required=True)
    p.add_argument("--no-write", action="store_true", help="do not modify runs/<id>/{report.md,summary.json}; print only")
    p.add_argument("--out", default=None, help="also write the recomputed markdown to this path")
    p.add_argument("--quiet", action="store_true", help="do not echo markdown to stdout")

    sub.add_parser("selftest", help="protocol parser self-test")

    p = sub.add_parser("analyze-errors", help="read-only objective error analysis of an existing run (no truth needed)")
    p.add_argument("--run-id", required=True)
    p.add_argument("--out", default="docs/MODEL_ERROR_ANALYSIS.md", help="markdown report path")
    p.add_argument("--out-dir", default="runs/model_error_analysis_20261217", help="machine-readable artifact dir")

    p = sub.add_parser("annotate", help="manual annotation management (init/set/list/validate/progress)")
    p.add_argument("annotate_args", nargs=argparse.REMAINDER)

    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    if args.cmd == "annotate":
        from .annotations import main as ann_main
        return ann_main(["--config", args.config] + args.annotate_args)
    return {"smoke": cmd_smoke, "bench": cmd_bench, "report": cmd_report, "selftest": cmd_selftest,
            "analyze-errors": cmd_analyze_errors}[args.cmd](cfg, args)


if __name__ == "__main__":
    raise SystemExit(main())
