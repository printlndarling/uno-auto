"""Per-match archive: raw result frames, match_record.json and history index.

Layout:
  * default single-match run: artifacts live at ``<out_dir>/``
  * multi-match run (--continuous / --auto-queue / auto multi-game):
    each match is isolated in ``<out_dir>/matches/match_001/``,
    ``match_002/`` ... while session audit logs stay at ``<out_dir>/``.

Each match directory contains:
  match_events.jsonl, decision_trace.jsonl, taps.jsonl, match_record.json,
  frame_result.png / frame_leaderboard.png (when raw settlement frames exist).
The global index is appended to ``runs/match_history.jsonl`` (overridable for
tests via history_path).
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ACTION_KEYS = (
    "P", "UP", "PC", "UPC", "C", "D",
    "DRAW_PLAY", "DRAW_KEEP", "CHALLENGE_DECLINE", "CHALLENGE_CALL",
)


def _jsonl_append(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _zero_actions() -> dict[str, int]:
    return {k: 0 for k in ACTION_KEYS}


class MatchArchive:
    def __init__(
        self,
        out_dir: str | Path,
        *,
        multi_match: bool = False,
        history_path: str | Path | None = None,
        mode: str = "auto",
        time_fn: Any = None,
    ) -> None:
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.multi_match = bool(multi_match)
        self.history_path = Path(history_path) if history_path else (ROOT / "runs/match_history.jsonl")
        self.mode = mode
        self.time_fn = time_fn or time.time
        self.match_index = 0
        self.current: dict[str, Any] | None = None
        self.records: list[dict[str, Any]] = []
        self._session_started_ts = time.strftime("%Y-%m-%dT%H:%M:%S")

    # ----------------------------------------------------------- match start
    def start_match(
        self,
        *,
        frame_idx: int = 0,
        ts: str | None = None,
        trigger: str = "run_start",
        lifecycle_state: str | None = None,
    ) -> Path:
        if self.current is not None and not self.current.get("finalized"):
            # A match is already open; keep it (idempotent for repeated frames).
            return Path(self.current["match_dir"])
        self.match_index += 1
        if self.multi_match:
            mdir = self.out_dir / "matches" / f"match_{self.match_index:03d}"
        else:
            mdir = self.out_dir
        mdir.mkdir(parents=True, exist_ok=True)
        # Truncate/create per-match streams so reruns are deterministic.
        for fname in ("match_events.jsonl", "decision_trace.jsonl", "taps.jsonl"):
            try:
                (mdir / fname).write_text("", encoding="utf-8")
            except Exception:
                pass
        started_ts = ts or time.strftime("%Y-%m-%dT%H:%M:%S")
        match_id = f"{self.out_dir.name}_m{self.match_index:03d}"
        self.current = {
            "match_id": match_id,
            "match_index": self.match_index,
            "session_id": self.out_dir.name,
            "match_dir": str(mdir),
            "start_time": started_ts,
            "start_epoch": float(self.time_fn()),
            "start_frame_idx": int(frame_idx),
            "end_time": None,
            "end_frame_idx": None,
            "duration_s": 0.0,
            "trigger": trigger,
            "lifecycle_state": lifecycle_state,
            "outcome": "UNKNOWN",
            "settlement": {
                "outcome": "UNKNOWN",
                "own_final_score": None,
                "teammate_final_score": None,
                "opponent_final_scores": None,
                "team_rank": None,
                "own_rank": None,
                "rank": None,
                "coin_delta": None,
                "own_coin_delta": None,
                "teammate_coin_delta": None,
                "extraction_source": "unavailable",
                "uncertain_fields": [
                    "own_final_score", "teammate_final_score", "opponent_final_scores",
                    "rank", "coin_delta",
                ],
            },
            "own_action_distribution": _zero_actions(),
            "recommended_action_distribution": _zero_actions(),
            "total_turns": 0,
            "frames": 0,
            "stats": {
                "popup_timeout": 0,
                "retry": 0,
                "exception": 0,
                "blocked": 0,
                "declined": 0,
                "fused": 0,
            },
            "popup_timeout": 0,
            "retry_count": 0,
            "exception_count": 0,
            "artifacts": {
                "frame_result": str(mdir / "frame_result.png"),
                "frame_leaderboard": str(mdir / "frame_leaderboard.png"),
            },
            "frame_result_saved": False,
            "frame_leaderboard_saved": False,
            "finalized": False,
        }
        return mdir

    def ensure_current(self, *, frame_idx: int = 0, ts: str | None = None) -> dict[str, Any]:
        if self.current is None:
            self.start_match(frame_idx=frame_idx, ts=ts, trigger="auto")
        assert self.current is not None
        return self.current

    @property
    def match_dir(self) -> Path:
        if self.current is None:
            return self.start_match(trigger="auto")
        return Path(self.current["match_dir"])

    def artifacts(self) -> dict[str, Path]:
        d = self.match_dir
        return {
            "match_events": d / "match_events.jsonl",
            "decision_trace": d / "decision_trace.jsonl",
            "taps": d / "taps.jsonl",
            "record": d / "match_record.json",
            "frame_result": d / "frame_result.png",
            "frame_leaderboard": d / "frame_leaderboard.png",
        }

    # ------------------------------------------------------------ stream logs
    def append_event(self, ev: dict[str, Any]) -> None:
        self.ensure_current()
        _jsonl_append(self.artifacts()["match_events"], ev)

    def append_decision(self, row: dict[str, Any]) -> None:
        self.ensure_current()
        _jsonl_append(self.artifacts()["decision_trace"], row)

    def append_tap(self, tap: dict[str, Any]) -> None:
        self.ensure_current()
        _jsonl_append(self.artifacts()["taps"], tap)

    # -------------------------------------------------------------- counters
    def note_frame(self, frame_idx: int, turn_seq: int | None = None) -> None:
        cur = self.ensure_current(frame_idx=frame_idx)
        cur["frames"] = max(int(cur.get("frames", 0)), int(frame_idx) + 1)
        if turn_seq is not None:
            try:
                cur["total_turns"] = max(int(cur.get("total_turns", 0)), int(turn_seq))
            except (TypeError, ValueError):
                pass

    def note_action(self, kind: str, *, executed: bool, recommended: bool = False) -> None:
        cur = self.ensure_current()
        k = str(kind or "")
        if recommended and k in cur["recommended_action_distribution"]:
            cur["recommended_action_distribution"][k] += 1
        if executed and k in cur["own_action_distribution"]:
            cur["own_action_distribution"][k] += 1

    def note_execution(self, status: str, blocked_reason: str = "", *, retry: bool = False) -> None:
        cur = self.ensure_current()
        if status == "timeout" and str(blocked_reason).startswith("popup_timeout"):
            cur["popup_timeout"] += 1
            cur["stats"]["popup_timeout"] += 1
        if retry:
            cur["retry_count"] += 1
            cur["stats"]["retry"] += 1
        if status == "declined":
            cur["stats"]["declined"] += 1
        elif status == "fused":
            cur["stats"]["fused"] += 1
        elif status == "blocked":
            cur["stats"]["blocked"] += 1

    def note_exception(self, exc: BaseException | str) -> None:
        cur = self.ensure_current()
        cur["exception_count"] += 1
        cur["stats"]["exception"] += 1
        cur.setdefault("exceptions", [])
        if len(cur["exceptions"]) < 20:
            cur["exceptions"].append(str(exc)[:300])

    # ------------------------------------------------------ settlement/results
    def save_frame(self, which: str, rgb: Any) -> Path | None:
        """Save raw frame_result.png / frame_leaderboard.png (never fabricated)."""
        if rgb is None or which not in ("frame_result", "frame_leaderboard"):
            return None
        cur = self.ensure_current()
        path = self.artifacts()[which]
        try:
            from PIL import Image
            Image.fromarray(rgb).save(path)
            cur[f"{which}_saved"] = True
            cur["artifacts"][which] = str(path)
            return path
        except Exception as exc:
            self.note_exception(f"save_{which}:{exc}")
            return None

    def update_settlement(self, det: dict[str, Any] | None) -> None:
        if not isinstance(det, dict):
            return
        cur = self.ensure_current()
        is_lb = bool(det.get("is_leaderboard"))
        is_result = bool(det.get("is_result_page") or det.get("is_victory_splash"))
        if not (is_lb or is_result):
            return
        outcome = str(det.get("outcome") or "UNKNOWN").upper()
        if outcome not in ("WIN", "LOSS", "DRAW", "UNKNOWN"):
            outcome = "UNKNOWN"
        if is_result and not is_lb and outcome == "UNKNOWN":
            # Result-page (victory splash) frame without a calibrated outcome:
            # do not overwrite anything.
            return
        cur["outcome"] = outcome
        base = dict(det.get("settlement") or {})
        if base.get("outcome") is None:
            base["outcome"] = outcome
        else:
            base["outcome"] = outcome
        # Never fabricate uncertain numeric fields; keep detector nulls.
        for k in (
            "own_final_score", "teammate_final_score", "opponent_final_scores",
            "team_rank", "own_rank", "rank", "coin_delta",
            "own_coin_delta", "teammate_coin_delta",
        ):
            base.setdefault(k, None)
        base["detector_confidence"] = det.get("confidence")
        base["template_score"] = det.get("template_score")
        base["detector_sources"] = det.get("sources")
        base["detector_note"] = det.get("note")
        cur["settlement"] = base
        cur["leaderboard_checks"] = det.get("checks")

    # --------------------------------------------------------------- finalize
    def finalize_match(
        self,
        *,
        end_frame_idx: int | None = None,
        end_ts: str | None = None,
        lifecycle_summary: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        if self.current is None:
            return None
        cur = self.current
        if cur.get("finalized"):
            return cur.get("record")
        ended = end_ts or time.strftime("%Y-%m-%dT%H:%M:%S")
        cur["end_time"] = ended
        cur["end_frame_idx"] = end_frame_idx
        try:
            dur = max(0.0, float(self.time_fn()) - float(cur.get("start_epoch", self.time_fn())))
        except Exception:
            dur = 0.0
        cur["duration_s"] = round(dur, 3)
        mdir = Path(cur["match_dir"])
        art = self.artifacts()
        settlement = dict(cur.get("settlement") or {})
        outcome = str(cur.get("outcome") or settlement.get("outcome") or "UNKNOWN").upper()
        if outcome not in ("WIN", "LOSS", "DRAW", "UNKNOWN"):
            outcome = "UNKNOWN"
        settlement["outcome"] = outcome
        record: dict[str, Any] = {
            "match_id": cur["match_id"],
            "match_index": cur["match_index"],
            "session_id": cur["session_id"],
            "mode": self.mode,
            "match_dir": str(mdir),
            "start_time": cur["start_time"],
            "end_time": ended,
            "started_at": cur["start_time"],
            "ended_at": ended,
            "duration_s": cur["duration_s"],
            "start_frame_idx": cur["start_frame_idx"],
            "end_frame_idx": end_frame_idx,
            "outcome": outcome,
            "settlement": settlement,
            "total_turns": int(cur.get("total_turns", 0)),
            "own_action_distribution": dict(cur.get("own_action_distribution") or _zero_actions()),
            "recommended_action_distribution": dict(
                cur.get("recommended_action_distribution") or _zero_actions()
            ),
            "popup_timeout": int(cur.get("popup_timeout", 0)),
            "retry_count": int(cur.get("retry_count", 0)),
            "exception_count": int(cur.get("exception_count", 0)),
            "stats": dict(cur.get("stats") or {}),
            "frames": int(cur.get("frames", 0)),
            "trigger": cur.get("trigger"),
            "lifecycle": lifecycle_summary or {},
            "artifacts": {
                "match_events_jsonl": str(art["match_events"]),
                "decision_trace_jsonl": str(art["decision_trace"]),
                "taps_jsonl": str(art["taps"]),
                "match_record_json": str(art["record"]),
                "frame_result_png": str(art["frame_result"]) if cur.get("frame_result_saved") else None,
                "frame_leaderboard_png": (
                    str(art["frame_leaderboard"]) if cur.get("frame_leaderboard_saved") else None
                ),
            },
            # Convenient top-level aliases (explicitly requested path fields).
            "match_events_jsonl": str(art["match_events"]),
            "decision_trace_jsonl": str(art["decision_trace"]),
            "taps_jsonl": str(art["taps"]),
            "paths": {
                "match_events": str(art["match_events"]),
                "decision_trace": str(art["decision_trace"]),
                "taps": str(art["taps"]),
                "match_record": str(art["record"]),
                "frame_result": str(art["frame_result"]) if cur.get("frame_result_saved") else None,
                "frame_leaderboard": (
                    str(art["frame_leaderboard"]) if cur.get("frame_leaderboard_saved") else None
                ),
            },
        }
        if extra:
            record.update(extra)
        cur["record"] = record
        cur["finalized"] = True
        try:
            art["record"].write_text(
                json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except Exception:
            pass
        history_row = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "match_id": record["match_id"],
            "session_id": record["session_id"],
            "match_index": record["match_index"],
            "match_dir": record["match_dir"],
            "match_record_path": str(art["record"]),
            "start_time": record["start_time"],
            "end_time": record["end_time"],
            "duration_s": record["duration_s"],
            "outcome": record["outcome"],
            "outcome_settlement": settlement.get("outcome"),
            "total_turns": record["total_turns"],
            "own_action_distribution": record["own_action_distribution"],
            "popup_timeout": record["popup_timeout"],
            "retry_count": record["retry_count"],
            "exception_count": record["exception_count"],
            "stats": record["stats"],
            "match_events_jsonl": record["match_events_jsonl"],
            "decision_trace_jsonl": record["decision_trace_jsonl"],
            "taps_jsonl": record["taps_jsonl"],
        }
        try:
            _jsonl_append(self.history_path, history_row)
        except Exception:
            pass
        self.records.append(record)
        return record

    def close_current_after_finalize(self) -> None:
        self.current = None


def summarize_results(records: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(records)
    wins = sum(1 for r in records if str(r.get("outcome") or "UNKNOWN").upper() == "WIN")
    losses = sum(1 for r in records if str(r.get("outcome") or "UNKNOWN").upper() == "LOSS")
    draws = sum(1 for r in records if str(r.get("outcome") or "UNKNOWN").upper() == "DRAW")
    unknown = total - wins - losses - draws
    rows = [
        {
            "match_id": r.get("match_id"),
            "outcome": r.get("outcome"),
            "duration_s": r.get("duration_s"),
            "total_turns": r.get("total_turns"),
            "own_action_distribution": r.get("own_action_distribution"),
            "popup_timeout": r.get("popup_timeout"),
            "match_dir": r.get("match_dir"),
        }
        for r in records
    ]
    return {
        "games": total,
        "wins": wins,
        "losses": losses,
        "draws": draws,
        "unknown": unknown,
        "win_rate": round(wins / total, 4) if total else None,
        "results_table": rows,
    }
