"""Match lifecycle state machine for the real-device agent loop.

Default (no Phase 6 auto flags) behaviour is identical to Phase 4:
  WAITING_FOR_MATCH -> IN_MATCH -> MATCH_ENDED
with zero-click lobby wait and automatic exit after ``end_frames_needed``
consecutive end frames (or zero-click return to WAITING_FOR_MATCH when
``continuous`` is set).

Phase 6 controlled auto-loop extensions (only active when --auto-start /
--auto-continue / --auto-queue are passed):
  WAITING_IN_LOBBY
      Only when auto-start/auto-queue and under max-games.  Requires
      ``lobby_confirm_frames`` (default 3) consecutive confirmed legal 2v2 room
      frames AND a verified ``lobby_start_btn``; emits click_lobby_start then
      enters MATCHMAKING.  Never clicks popups / recharge / mall / solo.
  MATCHMAKING
      Silent wait with timeout protection (matchmaking_timeout_s /
      matchmaking_timeout_frames) and lobby click cooldown.  Enters IN_MATCH
      after ``match_frames_needed`` normal match frames.
  POST_MATCH_RESULT
      Entered after settlement detection.  Caller captures raw result /
      leaderboard frames and writes match_record.json / match_history.jsonl.
      Outcome (WIN/LOSS) recording is strictly decoupled from ready-button
      clickability: any calibrated result page/card/loading/ready frame records
      the outcome, but click_leaderboard_continue is only emitted after
      ``leaderboard_confirm_frames`` consecutive frames where the real bottom
      green ``再来一局`` + yellow ``和队友再来一局`` buttons are detected
      (legacy dicts without readiness keys stay ready for backward compat).
      If auto-continue/auto-queue and under max-games and the continue button
      is verified -> emits click_leaderboard_continue and moves to
      LEAVING_LEADERBOARD; otherwise clean auto_exit (max_games_reached /
      auto_exit).  Phase 11 QoL: on >=2 consecutive confirmed 4-person LOSS
      settlement card frames with visible bottom 点击跳过, emits bounded,
      cooldown-protected ``click_settlement_skip`` (verified independent
      ``settlement_skip_btn``, never counted in continue_click_count and never
      enters LEAVING_LEADERBOARD).
  LEAVING_LEADERBOARD
      Post-click confirmation state.  Never assumes a click succeeded: waits
      for a legal 2v2 lobby frame before returning to WAITING_IN_LOBBY.  If
      still on the ready leaderboard after ``continue_retry_interval_s``
      (1.8s), retries the verified continue tap with cooldown up to
      ``continue_max_clicks`` (3) total, then safe-stops after timeout.
  Unknown / coin-insufficient popup -> safe stop_popup, never clicks.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

WAITING_FOR_MATCH = "WAITING_FOR_MATCH"
IN_MATCH = "IN_MATCH"
MATCH_ENDED = "MATCH_ENDED"
WAITING_IN_LOBBY = "WAITING_IN_LOBBY"
MATCHMAKING = "MATCHMAKING"
POST_MATCH_RESULT = "POST_MATCH_RESULT"
LEAVING_LEADERBOARD = "LEAVING_LEADERBOARD"

_UNKNOWN_TOP = (None, "", "unknown", "None")
_ROOT = Path(__file__).resolve().parents[1]


def _parse_ts(ts: Any) -> float | None:
    if ts is None:
        return None
    s = str(ts).strip()
    if not s:
        return None
    try:
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        try:
            return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S").timestamp()
        except Exception:
            return None


def _config_button_verified(name: str) -> bool:
    try:
        cfg = json.loads(
            (_ROOT / "config/waydroid_buttons_1706x960.json").read_text(encoding="utf-8")
        )
        return bool((cfg.get("buttons") or {}).get(name, {}).get("verified") is True)
    except Exception:
        return False


def _ui_flag(frame: dict[str, Any], key: str, dict_key: str) -> bool:
    for src in (frame, frame.get("ui") if isinstance(frame.get("ui"), dict) else {}):
        if not isinstance(src, dict):
            continue
        val = src.get(key)
        if isinstance(val, dict):
            if bool(val.get(dict_key)):
                return True
        elif val is True:
            return True
    return False


def _ui_dict(frame: dict[str, Any], key: str) -> dict[str, Any]:
    for src in (frame, frame.get("ui") if isinstance(frame.get("ui"), dict) else {}):
        if not isinstance(src, dict):
            continue
        val = src.get(key)
        if isinstance(val, dict):
            return val
    return {}


class MatchLifecycle:
    """Deterministic lobby-wait / in-match / settlement detector."""

    def __init__(
        self,
        *,
        exit_on_round_end: bool = True,
        continuous: bool = False,
        match_frames_needed: int = 3,
        end_frames_needed: int = 10,
        auto_start: bool = False,
        auto_continue: bool = False,
        auto_queue: bool = False,
        max_games: int | None = None,
        lobby_button_verified: bool | None = None,
        continue_button_verified: bool | None = None,
        lobby_confirm_frames: int = 3,
        leaderboard_confirm_frames: int = 3,
        matchmaking_timeout_s: float = 60.0,
        matchmaking_timeout_frames: int = 0,
        lobby_click_cooldown_s: float = 0.0,
        continue_retry_interval_s: float = 1.8,
        continue_max_clicks: int = 3,
        continue_leave_timeout_s: float = 12.0,
        continue_retry_frames: int = 54,
        continue_leave_timeout_frames: int = 360,
        settlement_skip_confirm_frames: int = 2,
        settlement_skip_cooldown_s: float = 2.5,
        settlement_skip_max_clicks: int = 3,
        settlement_skip_button_verified: bool | None = None,
        settlement_skip_cooldown_frames: int = 3,
    ) -> None:
        self.exit_on_round_end = bool(exit_on_round_end)
        self.continuous = bool(continuous)
        self.match_frames_needed = max(1, int(match_frames_needed))
        self.end_frames_needed = max(1, int(end_frames_needed))
        self.auto_start = bool(auto_start or auto_queue)
        self.auto_continue = bool(auto_continue or auto_queue)
        self.auto_queue = bool(auto_queue)
        self.max_games = int(max_games) if max_games is not None else None
        self.lobby_button_verified = (
            _config_button_verified("lobby_start_btn")
            if lobby_button_verified is None else bool(lobby_button_verified)
        )
        self.continue_button_verified = (
            _config_button_verified("leaderboard_continue_btn")
            if continue_button_verified is None else bool(continue_button_verified)
        )
        self.lobby_confirm_frames = max(1, int(lobby_confirm_frames))
        self.leaderboard_confirm_frames = max(1, int(leaderboard_confirm_frames))
        self.matchmaking_timeout_s = float(matchmaking_timeout_s)
        self.matchmaking_timeout_frames = max(0, int(matchmaking_timeout_frames))
        self.lobby_click_cooldown_s = max(0.0, float(lobby_click_cooldown_s))
        self.continue_retry_interval_s = max(0.0, float(continue_retry_interval_s))
        self.continue_max_clicks = max(1, int(continue_max_clicks))
        self.continue_leave_timeout_s = max(0.0, float(continue_leave_timeout_s))
        self.continue_retry_frames = max(1, int(continue_retry_frames))
        self.continue_leave_timeout_frames = max(1, int(continue_leave_timeout_frames))
        self.settlement_skip_button_verified = (
            _config_button_verified("settlement_skip_btn")
            if settlement_skip_button_verified is None
            else bool(settlement_skip_button_verified)
        )
        self.settlement_skip_confirm_frames = max(1, int(settlement_skip_confirm_frames))
        self.settlement_skip_cooldown_s = max(0.0, float(settlement_skip_cooldown_s))
        self.settlement_skip_max_clicks = max(1, int(settlement_skip_max_clicks))
        self.settlement_skip_cooldown_frames = max(1, int(settlement_skip_cooldown_frames))
        self.phase6_auto = bool(self.auto_start or self.auto_continue or self.auto_queue)
        self.state = WAITING_IN_LOBBY if self.auto_start else WAITING_FOR_MATCH
        self.match_streak = 0
        self.end_streak = 0
        self.lobby_streak = 0
        self.leaderboard_streak = 0
        self.matchmaking_frames = 0
        self.matchmaking_started_ts: str | None = None
        self._matchmaking_start_epoch: float | None = None
        self.last_lobby_click_ts: str | None = None
        self.last_lobby_click_epoch: float | None = None
        self.entered_match = False
        self.match_entered_frame: int | None = None
        self.match_entered_ts: str | None = None
        self.match_end_frame: int | None = None
        self.match_end_ts: str | None = None
        self.waiting_frames = 0
        self.in_match_frames = 0
        self.end_frame_count = 0
        self.games_started = 0
        self.games_completed = 0
        self.results: list[dict[str, Any]] = []
        self.last_outcome = "UNKNOWN"
        self.post_match_frames = 0
        self.continue_click_count = 0
        self.last_continue_click_ts: str | None = None
        self._last_continue_click_epoch: float | None = None
        self._last_continue_click_fi: int | None = None
        self._leave_start_epoch: float | None = None
        self._leave_start_fi: int | None = None
        self._leave_frames = 0
        self.continue_retry_count = 0
        self.settlement_cards_streak = 0
        self.settlement_skip_click_count = 0
        self.last_settlement_skip_ts: str | None = None
        self._last_settlement_skip_epoch: float | None = None
        self._last_settlement_skip_fi: int | None = None

    # -- frame predicates -------------------------------------------------
    @staticmethod
    def is_match_frame(frame: dict[str, Any]) -> bool:
        scene = str(frame.get("scene") or "")
        if scene != "normal":
            return False
        try:
            hand_count = int(frame.get("hand_count", 0) or 0)
        except Exception:
            hand_count = 0
        top = frame.get("top_card_label", frame.get("top"))
        if hand_count < 1:
            return False
        return top not in _UNKNOWN_TOP

    @staticmethod
    def is_end_frame(frame: dict[str, Any]) -> bool:
        scene = str(frame.get("scene") or "")
        if scene in ("round_end", "lobby", "settlement"):
            return True
        gate = frame.get("gate") or {}
        flags = gate.get("flags") or {}
        try:
            hand_count = int(frame.get("hand_count", 0) or 0)
        except Exception:
            hand_count = 0
        top = frame.get("top_card_label", frame.get("top"))
        # Legacy / degraded logs: lobby frames were labelled challenge_prompt
        # without a real challenge button/table context.  Never classify a
        # real challenge prompt (table hand + known top card) as end.
        if scene == "challenge_prompt":
            if bool(flags.get("challenge_prompt", False)):
                return False
            if hand_count <= 1 and top in _UNKNOWN_TOP:
                return True
        # Lobby/settlement big blue panel without the real challenge buttons.
        features = gate.get("features") or {}
        panel = 0
        for src in (features, gate, frame):
            if isinstance(src, dict) and src.get("panel_count") is not None:
                try:
                    panel = int(src.get("panel_count") or 0)
                except Exception:
                    panel = 0
                if panel:
                    break
        if panel > 50000 and not bool(flags.get("challenge_prompt", False)) \
                and not bool(flags.get("draw_result", False)):
            return True
        # Settlement screen whose empty hand/top lookup previously looked like
        # a normal operable turn (182914 f251-f446).
        if scene == "normal" and hand_count == 0 and top in _UNKNOWN_TOP:
            return True
        # Calibrated result/leaderboard/splash pages can arrive with scene
        # labelled "animation" (m003: only 9 round_end frames then WIN splash
        # / 恭喜! leaderboard).  Treat any real result page as an end frame.
        for key in ("leaderboard", "result_leaderboard", "ui_leaderboard"):
            det = _ui_dict(frame, key)
            if (det.get("is_result_page") is True
                    or det.get("is_leaderboard") is True
                    or det.get("is_victory_splash") is True):
                return True
        if (frame.get("is_result_page") is True
                or frame.get("is_victory_splash") is True):
            return True
        return False

    def _is_legal_lobby_frame(self, frame: dict[str, Any]) -> bool:
        if _ui_flag(frame, "lobby_room", "is_lobby_room") or _ui_flag(
            frame, "ui_lobby_room", "is_lobby_room"
        ):
            return True
        for key in ("lobby_room", "ui_lobby_room"):
            d = _ui_dict(frame, key)
            if d.get("is_lobby_room") is True or d.get("is_legal_room") is True:
                return True
        if frame.get("lobby_room_valid") is True:
            return True
        return False

    def _is_leaderboard_frame(self, frame: dict[str, Any]) -> bool:
        for key, dk in (
            ("leaderboard", "is_leaderboard"),
            ("result_leaderboard", "is_leaderboard"),
            ("ui_leaderboard", "is_leaderboard"),
        ):
            if _ui_flag(frame, key, dk):
                return True
            d = _ui_dict(frame, key)
            # Only an explicit leaderboard (with verified 再来一局 button) counts;
            # a victory splash is is_result_page but must not trigger the
            # leaderboard-continue click.
            if d.get("is_leaderboard") is True:
                return True
        if frame.get("leaderboard_valid") is True:
            return True
        return False

    @staticmethod
    def _leaderboard_det(frame: dict[str, Any]) -> dict[str, Any]:
        for key in ("leaderboard", "result_leaderboard", "ui_leaderboard"):
            det = _ui_dict(frame, key)
            if det:
                return det
        return {}

    def _is_result_page_frame(self, frame: dict[str, Any]) -> bool:
        det = self._leaderboard_det(frame)
        if (det.get("is_result_page") is True
                or det.get("is_victory_splash") is True):
            return True
        return False

    def _is_leaderboard_ready_frame(self, frame: dict[str, Any]) -> bool:
        """True only when the real bottom ready buttons are detected.

        Legacy test/back-compat dicts that only provide is_leaderboard=True
        without any readiness key are treated as ready (old behavior).
        """
        if not self._is_leaderboard_frame(frame):
            return False
        det = self._leaderboard_det(frame)
        for key in ("continue_button_ready", "leaderboard_ready",
                    "is_leaderboard_ready"):
            if key in det:
                return bool(det.get(key))
        phase = det.get("leaderboard_phase")
        if phase is not None:
            return str(phase) == "ready"
        for key in ("continue_button_ready", "leaderboard_ready",
                    "is_leaderboard_ready"):
            if frame.get(key) is not None:
                return bool(frame.get(key))
        return True

    def _is_leaderboard_loading_frame(self, frame: dict[str, Any]) -> bool:
        det = self._leaderboard_det(frame)
        if det.get("is_leaderboard_loading") is True:
            return True
        return str(det.get("leaderboard_phase") or "") in ("loading", "cards")

    def _is_settlement_card_frame(self, frame: dict[str, Any]) -> bool:
        """Confirmed 4-person LOSS settlement card page with visible 点击跳过.

        Explicitly excludes legal lobby rooms, ready leaderboards / victory
        splash and loading pages.  Only such frames may trigger the optional
        bounded bottom-skip tap.
        """
        if self._is_legal_lobby_frame(frame):
            return False
        if self._is_leaderboard_ready_frame(frame):
            return False
        det = self._leaderboard_det(frame)
        if det.get("is_victory_splash") is True:
            return False
        if det.get("continue_button_ready") is True:
            return False
        if det.get("is_leaderboard_loading") is True:
            return False
        phase = str(det.get("leaderboard_phase") or "")
        if phase and phase != "cards":
            return False
        if not (det.get("is_loss_cards") is True
                or det.get("is_settlement_card_page") is True):
            return False
        if det.get("settlement_skip_visible") is not True:
            return False
        return True

    def _popup_info(self, frame: dict[str, Any]) -> tuple[bool, str]:
        for key in ("popup_blocker", "popup", "ui_popup"):
            val = frame.get(key)
            if isinstance(val, dict):
                if val.get("is_popup") is True or val.get("popup") is True:
                    kind = str(val.get("kind") or "unknown_popup")
                    if val.get("coin_insufficient") is True:
                        kind = "coin_insufficient"
                    return True, kind
            elif val is True:
                return True, str(frame.get("popup_kind") or "unknown_popup")
        if frame.get("popup_detected") is True:
            return True, str(frame.get("popup_kind") or "unknown_popup")
        if frame.get("coin_insufficient") is True:
            return True, "coin_insufficient"
        return False, ""

    def _frame_epoch(self, frame: dict[str, Any]) -> float | None:
        for k in ("now", "ts_epoch", "epoch"):
            v = frame.get(k)
            if isinstance(v, (int, float)):
                return float(v)
        return _parse_ts(frame.get("ts"))

    def _can_continue(self) -> bool:
        if not self.auto_continue:
            return False
        if self.max_games is not None and self.games_completed >= self.max_games:
            return False
        return True

    def _matchmaking_timed_out(self, frame: dict[str, Any]) -> bool:
        self.matchmaking_frames += 1
        if self.matchmaking_timeout_frames > 0 and self.matchmaking_frames > self.matchmaking_timeout_frames:
            return True
        now = self._frame_epoch(frame)
        if now is not None and self._matchmaking_start_epoch is not None:
            if self.matchmaking_timeout_s <= 0 or (
                now - self._matchmaking_start_epoch
            ) >= self.matchmaking_timeout_s:
                return True
        return False

    def _record_result_outcome(self, frame: dict[str, Any]) -> None:
        det = self._leaderboard_det(frame)
        # Prefer a real calibrated outcome over an UNKNOWN/empty placeholder.
        for raw in (frame.get("outcome"), det.get("outcome")):
            outcome = str(raw or "").strip().upper()
            if outcome and outcome not in ("UNKNOWN", "NONE", "NULL"):
                self.last_outcome = outcome
                return

    # -- state update -----------------------------------------------------
    def update(self, frame: dict[str, Any]) -> dict[str, Any]:
        """Advance one frame.  Returns state + action flags for the caller."""
        fi = frame.get("frame_idx")
        ts = frame.get("ts")
        out: dict[str, Any] = {
            "state": self.state,
            "action": "continue",
            "entered_match": False,
            "auto_exit": False,
            "round_ended_continue": False,
            "click_button": None,
            "popup_blocked": False,
        }
        popup, popup_kind = self._popup_info(frame)
        if popup and self.phase6_auto and self.state in (
            WAITING_IN_LOBBY, MATCHMAKING, POST_MATCH_RESULT,
            LEAVING_LEADERBOARD,
        ):
            out.update({
                "action": "stop_popup",
                "popup_blocked": True,
                "popup_kind": popup_kind,
                "auto_exit": True,
                "state": MATCH_ENDED,
            })
            self.state = MATCH_ENDED
            return out

        if self.state == WAITING_IN_LOBBY:
            self.waiting_frames += 1
            if self.max_games is not None and self.games_started >= self.max_games:
                self.state = MATCH_ENDED
                out.update({
                    "state": MATCH_ENDED, "action": "max_games_reached",
                    "auto_exit": True, "max_games_reached": True,
                })
                return out
            if self._is_legal_lobby_frame(frame):
                self.lobby_streak += 1
                self.match_streak = 0
            else:
                self.lobby_streak = 0
                # Robustness: if user already started a real match manually,
                # still enter IN_MATCH after match_frames_needed normal frames.
                if self.is_match_frame(frame):
                    self.match_streak += 1
                else:
                    self.match_streak = 0
            if self.lobby_streak >= self.lobby_confirm_frames:
                # Button verification is mandatory; never click unverified.
                frame_verified = frame.get("lobby_button_verified", True)
                if not (self.lobby_button_verified and frame_verified is not False):
                    self.state = MATCH_ENDED
                    out.update({
                        "state": MATCH_ENDED,
                        "action": "unverified_button_blocked",
                        "unverified_button": "lobby_start_btn",
                        "auto_exit": True,
                    })
                    return out
                now = self._frame_epoch(frame)
                cooldown_ok = True
                if (self.lobby_click_cooldown_s > 0
                        and now is not None and self.last_lobby_click_epoch is not None):
                    cooldown_ok = (now - self.last_lobby_click_epoch) >= self.lobby_click_cooldown_s
                if cooldown_ok:
                    self.state = MATCHMAKING
                    self.games_started += 1
                    self.lobby_streak = 0
                    self.match_streak = 0
                    self.matchmaking_frames = 0
                    self.matchmaking_started_ts = ts
                    self._matchmaking_start_epoch = now
                    self.last_lobby_click_ts = ts
                    self.last_lobby_click_epoch = now
                    out.update({
                        "state": MATCHMAKING,
                        "action": "click_lobby_start",
                        "click_button": "lobby_start_btn",
                        "lobby_start_click": True,
                    })
                    out["state"] = self.state
                    return out
            elif self.match_streak >= self.match_frames_needed:
                self.state = IN_MATCH
                self.match_streak = 0
                self.end_streak = 0
                self.entered_match = True
                self.games_started = max(self.games_started, self.games_completed + 1)
                if not self.match_entered_frame:
                    self.match_entered_frame = fi
                    self.match_entered_ts = ts
                out.update({"state": IN_MATCH, "entered_match": True})
                return out

        elif self.state == WAITING_FOR_MATCH:
            self.waiting_frames += 1
            if self.is_match_frame(frame):
                self.match_streak += 1
                if self.match_streak >= self.match_frames_needed:
                    self.state = IN_MATCH
                    self.match_streak = 0
                    self.end_streak = 0
                    self.entered_match = True
                    self.games_started = max(self.games_started, self.games_completed + 1)
                    if not self.match_entered_frame:
                        self.match_entered_frame = fi
                        self.match_entered_ts = ts
                    out["entered_match"] = True
            else:
                self.match_streak = 0

        elif self.state == MATCHMAKING:
            self.waiting_frames += 1
            if self._matchmaking_timed_out(frame):
                self.state = MATCH_ENDED
                out.update({
                    "state": MATCH_ENDED,
                    "action": "matchmaking_timeout",
                    "auto_exit": True,
                    "matchmaking_timeout": True,
                })
                return out
            if self.is_match_frame(frame):
                self.match_streak += 1
                if self.match_streak >= self.match_frames_needed:
                    self.state = IN_MATCH
                    self.match_streak = 0
                    self.end_streak = 0
                    self.entered_match = True
                    self.match_entered_frame = self.match_entered_frame or fi
                    self.match_entered_ts = self.match_entered_ts or ts
                    out.update({"state": IN_MATCH, "entered_match": True})
                    return out
            else:
                self.match_streak = 0

        elif self.state == IN_MATCH:
            self.in_match_frames += 1
            if self.is_end_frame(frame):
                self.end_streak += 1
                self.end_frame_count += 1
                if self.end_streak >= self.end_frames_needed:
                    self.match_end_frame = fi
                    self.match_end_ts = ts
                    if self.phase6_auto:
                        self.games_completed += 1
                        self.post_match_frames = 0
                        self.leaderboard_streak = 0
                        self.last_outcome = "UNKNOWN"
                        self.continue_click_count = 0
                        self.last_continue_click_ts = None
                        self.continue_retry_count = 0
                        self.settlement_cards_streak = 0
                        self.settlement_skip_click_count = 0
                        self.last_settlement_skip_ts = None
                        self._last_settlement_skip_epoch = None
                        self._last_settlement_skip_fi = None
                        self._last_continue_click_epoch = None
                        self._last_continue_click_fi = None
                        self._leave_start_epoch = None
                        self._leave_start_fi = None
                        self._leave_frames = 0
                        # Record calibrated outcome from the transition frame
                        # (m003 enters POST on a WIN splash/leaderboard frame).
                        self._record_result_outcome(frame)
                        self.match_end_frame = fi
                        self.match_end_ts = ts
                        self.state = POST_MATCH_RESULT
                        can_cont = self._can_continue()
                        max_reached = (
                            self.max_games is not None
                            and self.games_completed >= self.max_games
                        )
                        self.end_streak = 0
                        self.match_streak = 0
                        self.entered_match = False
                        out.update({
                            "state": POST_MATCH_RESULT,
                            "action": "post_match_result",
                            "match_completed": True,
                            "can_continue": bool(can_cont),
                            "max_games_reached": bool(max_reached),
                            "auto_exit_after_capture": bool(not can_cont),
                            "outcome": self.last_outcome,
                        })
                        return out
                    if self.exit_on_round_end and not self.continuous:
                        self.state = MATCH_ENDED
                        out["auto_exit"] = True
                        out["action"] = "auto_exit"
                    else:
                        # --continuous: wait zero-click for the next match.
                        self.state = WAITING_FOR_MATCH
                        self.match_streak = 0
                        self.end_streak = 0
                        out["round_ended_continue"] = True
                        out["action"] = "round_ended_continue"
                        self.entered_match = False
            else:
                self.end_streak = 0

        elif self.state == POST_MATCH_RESULT:
            self.post_match_frames += 1
            self.waiting_frames += 1
            det = self._leaderboard_det(frame)
            is_lb = self._is_leaderboard_frame(frame)
            ready = self._is_leaderboard_ready_frame(frame)
            # Outcome recording is decoupled from readiness: cards / loading /
            # ready leaderboard / splash all record WIN/LOSS.
            if is_lb or self._is_result_page_frame(frame):
                self._record_result_outcome(frame)
            if ready:
                self.leaderboard_streak += 1
            else:
                self.leaderboard_streak = 0
            card_frame = self._is_settlement_card_frame(frame)
            if card_frame:
                self.settlement_cards_streak += 1
            else:
                self.settlement_cards_streak = 0
            can_cont = self._can_continue()
            max_reached = (
                self.max_games is not None
                and self.games_completed >= self.max_games
            )
            if not can_cont:
                self.state = MATCH_ENDED
                out.update({
                    "state": MATCH_ENDED,
                    "action": "max_games_reached" if max_reached else "auto_exit",
                    "auto_exit": True,
                    "max_games_reached": bool(max_reached),
                    "outcome": self.last_outcome,
                })
                return out
            # Phase 11 QoL: bounded skip on the 4-person card page only.
            # state stays POST_MATCH_RESULT; continue_click_count / results are
            # untouched and LEAVING_LEADERBOARD is never entered from here.
            if card_frame and not ready:
                skip_frame_verified = frame.get("settlement_skip_button_verified", True)
                skip_button_ok = (
                    self.settlement_skip_button_verified
                    and skip_frame_verified is not False
                )
                now_skip = self._frame_epoch(frame)
                cooldown_ok = True
                if (self._last_settlement_skip_epoch is not None
                        and now_skip is not None):
                    cooldown_ok = (
                        now_skip - self._last_settlement_skip_epoch
                    ) >= self.settlement_skip_cooldown_s
                elif (self._last_settlement_skip_fi is not None
                      and fi is not None):
                    try:
                        cooldown_ok = (
                            int(fi) - int(self._last_settlement_skip_fi)
                        ) >= self.settlement_skip_cooldown_frames
                    except Exception:
                        cooldown_ok = True
                if (skip_button_ok
                        and self.settlement_cards_streak >= self.settlement_skip_confirm_frames
                        and self.settlement_skip_click_count < self.settlement_skip_max_clicks
                        and cooldown_ok):
                    self.settlement_skip_click_count += 1
                    self.last_settlement_skip_ts = ts
                    self._last_settlement_skip_epoch = now_skip
                    self._last_settlement_skip_fi = fi
                    out.update({
                        "state": POST_MATCH_RESULT,
                        "action": "click_settlement_skip",
                        "click_button": "settlement_skip_btn",
                        "settlement_skip_clicked": True,
                        "settlement_skip_click_count": self.settlement_skip_click_count,
                        "continue_click_count": self.continue_click_count,
                        "outcome": self.last_outcome,
                    })
                    return out
            frame_verified = frame.get("continue_button_verified", True)
            button_ok = self.continue_button_verified and frame_verified is not False
            if not button_ok:
                if self.leaderboard_streak >= self.leaderboard_confirm_frames:
                    self.state = MATCH_ENDED
                    out.update({
                        "state": MATCH_ENDED,
                        "action": "unverified_button_blocked",
                        "unverified_button": "leaderboard_continue_btn",
                        "auto_exit": True,
                    })
                    return out
            elif self.leaderboard_streak >= self.leaderboard_confirm_frames:
                # Click verified ready button and move to post-click
                # confirmation state (never blindly WAITING_IN_LOBBY).
                now = self._frame_epoch(frame)
                self.state = LEAVING_LEADERBOARD
                self.leaderboard_streak = 0
                self.settlement_cards_streak = 0
                self.match_streak = 0
                self.end_streak = 0
                self.entered_match = False
                self.lobby_streak = 0
                self.continue_click_count = 1
                self.continue_retry_count = 0
                self.last_continue_click_ts = ts
                self._last_continue_click_epoch = now
                self._last_continue_click_fi = fi
                self._leave_start_epoch = now
                self._leave_start_fi = fi
                self._leave_frames = 0
                self.results.append({
                    "match_index": self.games_completed,
                    "outcome": self.last_outcome,
                })
                out.update({
                    "state": self.state,
                    "action": "click_leaderboard_continue",
                    "click_button": "leaderboard_continue_btn",
                    "continue_clicked": True,
                    "continue_retry": False,
                    "continue_click_count": self.continue_click_count,
                    "outcome": self.last_outcome,
                })
                return out

        elif self.state == LEAVING_LEADERBOARD:
            self.waiting_frames += 1
            self.post_match_frames += 1
            self._leave_frames += 1
            self._record_result_outcome(frame)
            # Confirm a real legal 2v2 lobby room before returning to lobby
            # wait / lobby_start_btn.  Carry one frame into lobby_streak so the
            # standard lobby_confirm_frames count still triggers on the 3rd
            # legal lobby frame.
            if self._is_legal_lobby_frame(frame):
                self.state = (
                    WAITING_IN_LOBBY if self.auto_start else WAITING_FOR_MATCH
                )
                self.leaderboard_streak = 0
                self.match_streak = 0
                self.end_streak = 0
                self.lobby_streak = 1 if self.state == WAITING_IN_LOBBY else 0
                self.entered_match = False
                self._leave_start_epoch = None
                self._leave_start_fi = None
                out.update({
                    "state": self.state,
                    "action": "continue",
                    "leaderboard_left": True,
                    "lobby_confirmed": True,
                    "continue_click_count": self.continue_click_count,
                    "outcome": self.last_outcome,
                })
                return out
            now = self._frame_epoch(frame)
            if now is not None and self._leave_start_epoch is not None:
                elapsed = max(0.0, now - self._leave_start_epoch)
            else:
                elapsed = (
                    self._leave_frames * self.continue_leave_timeout_s
                    / max(1, self.continue_leave_timeout_frames)
                )
            if now is not None and self._last_continue_click_epoch is not None:
                since_click = max(0.0, now - self._last_continue_click_epoch)
            elif self._last_continue_click_fi is not None and fi is not None:
                since_click = (
                    max(0, int(fi) - int(self._last_continue_click_fi))
                    * self.continue_retry_interval_s
                    / max(1, self.continue_retry_frames)
                )
            else:
                since_click = (
                    self._leave_frames * self.continue_retry_interval_s
                    / max(1, self.continue_retry_frames)
                )
            # Still on ready leaderboard: retry with cooldown protection.
            if self._is_leaderboard_ready_frame(frame):
                frame_verified = frame.get("continue_button_verified", True)
                button_ok = self.continue_button_verified and frame_verified is not False
                if not button_ok:
                    self.state = MATCH_ENDED
                    out.update({
                        "state": MATCH_ENDED,
                        "action": "unverified_button_blocked",
                        "unverified_button": "leaderboard_continue_btn",
                        "auto_exit": True,
                    })
                    return out
                if (since_click >= self.continue_retry_interval_s
                        and self.continue_click_count < self.continue_max_clicks):
                    self.continue_click_count += 1
                    self.continue_retry_count += 1
                    self.last_continue_click_ts = ts
                    self._last_continue_click_epoch = now
                    self._last_continue_click_fi = fi
                    out.update({
                        "state": LEAVING_LEADERBOARD,
                        "action": "click_leaderboard_continue",
                        "click_button": "leaderboard_continue_btn",
                        "continue_clicked": True,
                        "continue_retry": True,
                        "continue_click_count": self.continue_click_count,
                        "outcome": self.last_outcome,
                    })
                    return out
            # Bounded retries exhausted / never left leaderboard -> safe stop.
            if elapsed >= self.continue_leave_timeout_s:
                self.state = MATCH_ENDED
                out.update({
                    "state": MATCH_ENDED,
                    "action": "leaderboard_leave_timeout",
                    "auto_exit": True,
                    "leaderboard_leave_timeout": True,
                    "continue_click_count": self.continue_click_count,
                    "outcome": self.last_outcome,
                })
                return out
            out.update({
                "state": LEAVING_LEADERBOARD,
                "action": "continue",
                "leaderboard_left": False,
                "continue_click_count": self.continue_click_count,
                "outcome": self.last_outcome,
            })
            return out

        out["state"] = self.state
        out["match_streak"] = self.match_streak
        out["end_streak"] = self.end_streak
        out["lobby_streak"] = self.lobby_streak
        out["leaderboard_streak"] = self.leaderboard_streak
        return out

    def summary(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "match_entered_frame": self.match_entered_frame,
            "match_entered_ts": self.match_entered_ts,
            "match_end_frame": self.match_end_frame,
            "match_end_ts": self.match_end_ts,
            "waiting_frames": self.waiting_frames,
            "in_match_frames": self.in_match_frames,
            "end_frame_count": self.end_frame_count,
            "exit_on_round_end": self.exit_on_round_end,
            "continuous": self.continuous,
            "auto_start": self.auto_start,
            "auto_continue": self.auto_continue,
            "auto_queue": self.auto_queue,
            "max_games": self.max_games,
            "games_started": self.games_started,
            "games_completed": self.games_completed,
            "continue_click_count": self.continue_click_count,
            "continue_retry_count": self.continue_retry_count,
            "settlement_skip_click_count": self.settlement_skip_click_count,
            "last_outcome": self.last_outcome,
            "results": list(self.results),
        }
