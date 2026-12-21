#!/usr/bin/env python3
"""Validate Track A v1 annotations + round/burst split anti-leak check.

Usage:
  python3 tools/check_track_a_split.py --annotations path/to/annotations.jsonl \
      [--manifest path/to/manifest.jsonl]
  python3 tools/check_track_a_split.py --annotations path/to/annotations.jsonl --propose-splits

``--annotations`` is required (or set ``TRACK_A_ANNOTATIONS``); no default GT path is assumed.
Exit code 0 if no errors (and no leaks), 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.track_a import schema_v1 as S  # noqa: E402



def run_check(annotations_path: Path, manifest_path: Path | None, *, schema: bool = True, quiet: bool = False) -> int:
    records = S.load_jsonl(str(annotations_path))
    manifest = S.load_jsonl(str(manifest_path)) if manifest_path and manifest_path.exists() else None
    res = S.validate_dataset(records, manifest=manifest) if schema else {
        "n_records": len(records), "record_errors": [],
        "split_leakage_errors": S.check_split_leakage(records, manifest=manifest),
        "ok": not S.check_split_leakage(records, manifest=manifest),
    }
    if not quiet:
        print(f"annotations: {annotations_path} ({res['n_records']} records)")
        print(f"manifest:    {manifest_path if manifest is not None else '(none)'}")
        n_human = sum(1 for r in records if isinstance(r, dict) and r.get("annotated_by") == "human")
        n_draft = sum(1 for r in records if isinstance(r, dict) and r.get("annotated_by") == "draft_model")
        rounds = sorted({str(r.get("round_id")) for r in records if isinstance(r, dict) and r.get("round_id")})
        bursts = sorted({str(r.get("burst_id")) for r in records if isinstance(r, dict) and r.get("burst_id")})
        print(f"records: human={n_human} draft_model={n_draft} rounds={len(rounds)} bursts={len(bursts)}")
        for item in res["record_errors"]:
            print(f"[schema] record #{item['index']} image_id={item['image_id']}: " + "; ".join(item["errors"]))
        for e in res["split_leakage_errors"]:
            print(f"[split] {e}")
        print("RESULT:", "OK" if res["ok"] else f"FAIL ({len(res['record_errors'])} schema, {len(res['split_leakage_errors'])} split)")
    return 0 if res["ok"] else 1


def propose(annotations_path: Path, manifest_path: Path | None, *, apply: bool = False, seed: str = "track_a_v1") -> int:
    records = S.load_jsonl(str(annotations_path))
    manifest = S.load_jsonl(str(manifest_path)) if manifest_path and manifest_path.exists() else []
    rounds = {str(r.get("round_id")) for r in records if isinstance(r, dict) and r.get("round_id")}
    rounds |= {str(m.get("round_id")) for m in manifest if isinstance(m, dict) and m.get("round_id")}
    mapping = S.assign_round_splits(rounds, seed=seed)
    print(json.dumps(mapping, ensure_ascii=False, indent=2, sort_keys=True))
    if apply:
        if not records:
            print("nothing to annotate")
            return 0
        out = S.apply_round_splits(records, mapping)
        if out and all(r.get("annotated_by") == "human" and r.get("split") in S.SPLITS for r in out):
            S.save_jsonl(str(annotations_path), out)
            print(f"applied splits to {len(out)} records -> {annotations_path}")
            return 0
        print("apply refused: only human-confirmed records with valid splits can be written")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    env_ann = os.environ.get("TRACK_A_ANNOTATIONS")
    ap.add_argument("--annotations", type=Path, default=Path(env_ann) if env_ann else None,
                    help="Track A GT JSONL (required; or set TRACK_A_ANNOTATIONS)")
    ap.add_argument("--manifest", type=Path, default=None,
                    help="optional capture manifest JSONL for split-leak checks")
    ap.add_argument("--no-schema", action="store_true", help="skip per-record schema validation, only split leak check")
    ap.add_argument("--propose-splits", action="store_true", help="print deterministic round->split mapping")
    ap.add_argument("--apply-splits", action="store_true", help="write proposed splits into human records (offline)")
    ap.add_argument("--seed", default="track_a_v1")
    args = ap.parse_args(argv)
    if args.annotations is None:
        ap.error("--annotations is required (or set TRACK_A_ANNOTATIONS)")
    if args.propose_splits or args.apply_splits:
        return propose(args.annotations, args.manifest, apply=args.apply_splits, seed=args.seed)
    return run_check(args.annotations, args.manifest, schema=not args.no_schema)


if __name__ == "__main__":
    raise SystemExit(main())
