"""Phase 3 Waydroid ADB executor for UNO Duo (config-driven, guarded).

Executes deterministic engine decisions as precise ADB taps using the formally
verified button coordinates in ``config/waydroid_buttons_1706x960.json``.

Supported action sequences (two-step play + auto-float real-device rules):
  * P  (x, y)       : tap card -> select_confirm_delay_ms (default 180ms) -> tap card
  * UP (x, y)       : tap uno_btn -> uno_to_play_delay_ms -> two-step P
  * PC (x, y, color): two-step P -> poll color_select popup (timeout) -> tap color_<C>
  * UPC             : tap uno_btn -> delay -> two-step P -> poll popup -> tap color
  * C  (color)      : single tap color_<C> on standalone color_select popup
  * D               : single tap draw_pile (only ordinary no-legal-card draw)
  * CHALLENGE_DECLINE: single tap plus4_decline_btn.
  * CHALLENGE_CALL (Phase 13): single tap plus4_challenge_btn ONLY under the
    explicit conservative-EV config (CHALLENGE_CALL_ENABLED=true +
    CHALLENGE_DECISION_MODE=CONSERVATIVE_EV); legacy P/unknown actions trying
    to tap the challenge button remain hard-forbidden.
  * DRAW_PLAY / DRAW_KEEP: single tap draw_result_play_btn / keep_btn.

Safety layers:
  * hand click fence y_norm >= 550 + canvas bounds for every tap;
  * round_end/lobby/other scenes: absolute silence (zero taps);
  * strict turn lock + post-action cooldown requiring visible state change
    (hand count change / leaving MY_TURN / popup disappears) before unlocking;
  * same-turn stuck after 2s: at most 1 safe retry, then suspend turn;
  * >35 taps in a sliding 60s window => permanent fuse stop;
  * anti-double-tap minimum interval + stop_evt checked before every tap;
  * dry-run plans steps without calling ADB or mutating guards.

This module never executes any ADB command unless ``allow_taps=True`` and a
caller explicitly invokes execution (dry-run is always zero-tap).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from runtime.waydroid_capture import ADB_BIN, DEFAULT_SERIAL, resolve_serial

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "config/waydroid_buttons_1706x960.json"
CANVAS_W, CANVAS_H = 1706, 960
HAND_FENCE_Y_NORM = 550
MODAL_SCENES = {"challenge_prompt", "color_select", "draw_result"}
HAND_KINDS = {"P", "UP", "PC", "UPC"}
ALLOWED_SCENES = {
    "P": {"normal", "uno_two_cards", "plus2_stack"},
    "UP": {"normal", "uno_two_cards", "plus2_stack"},
    "PC": {"normal", "uno_two_cards", "plus2_stack"},
    "UPC": {"normal", "uno_two_cards", "plus2_stack"},
    "C": {"color_select"},
    "D": {"normal", "uno_two_cards", "plus2_stack", "plus2_stack"},
    "CHALLENGE_DECLINE": {"challenge_prompt"},
    "CHALLENGE_CALL": {"challenge_prompt"},
    "DRAW_PLAY": {"draw_result"},
    "DRAW_KEEP": {"draw_result"},
}
COLOR_BUTTONS = {"R": "color_R", "B": "color_B", "G": "color_G", "Y": "color_Y"}
COLOR_CUBE_BUTTONS = {
    "R": "color_cube_R", "B": "color_cube_B",
    "G": "color_cube_G", "Y": "color_cube_Y",
}
FORBIDDEN_BUTTONS = {"plus4_challenge_btn"}
UI_BUTTON_WHITELIST = {"lobby_start_btn", "leaderboard_continue_btn", "settlement_skip_btn"}
SILENT_SCENES = {"round_end", "lobby", "menu", "start", "replay", "other", "animation", "unknown", "partial"}
# Phase 16: terminal / settlement scenes where a final winning wild card
# skips the colour wheel and goes straight to the result page.
TERMINAL_SCENES = {
    "round_end", "settlement", "result", "result_page", "leaderboard",
    "game_over", "match_end", "end",
}
# Explicit settlement/result pages always end the round.  ``round_end`` and
# ``hand_empty`` flags are weaker visual cues (dark/mock frames can also show
# them), so they only skip the wheel when the hand context confirms the win
# (hand_count <= 1 or winning-hand start observation).
STRONG_TERMINAL_SCENES = {
    "settlement", "result", "result_page", "leaderboard",
    "game_over", "match_end", "end",
}


class ExecutorSafetyError(RuntimeError):
    """Raised when a caller asks for an unsafe / forbidden tap plan."""


class _BlockedExecution(Exception):
    def __init__(self, status: str, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


@dataclass(frozen=True)
class ExecutorConfig:
    serial: str | None = DEFAULT_SERIAL
    config_path: str | Path = DEFAULT_CONFIG
    # Two-step play + auto-float timing defaults.
    select_confirm_delay_ms: float = 180.0
    second_tap_dy_norm: float = 0.0
    uno_to_play_delay_ms: float = 180.0
    # Color-select popup polling fallback (never deadlock).
    # Wild fly-in animation can exceed 1.2s before the four-colour wheel
    # appears; the 万能+4 render on 200804 f206 showed the wheel only after
    # ~2.6s (2400ms poll timed out at ~2.59s and the main loop saw the wheel
    # on f207+).  3200ms covers that observed +4 delay with margin while
    # still bounding a missing-popup wait.
    color_select_timeout_ms: float = 3200.0
    color_select_poll_interval_ms: float = 40.0
    # Phase 8: wait for the wild colour wheel / 3D cube opening animation to
    # settle before tapping a target colour, then verify after the tap and
    # allow one supplemental retry only if the selector is still visible.
    color_select_settle_ms: float = 160.0
    color_select_verify_ms: float = 550.0
    # Short lock for independent main-loop C takeover: the wheel lingers for
    # 1-2 capture frames after the colour tap (200804 f65/f66 were 0.46s
    # apart).  Do not send a second colour tap for the same wheel fade-out.
    standalone_color_cooldown_ms: float = 800.0
    # Safety / turn lock / fuse.
    post_action_cooldown_ms: float = 650.0
    # Phase 14 P0: after tapping CHALLENGE_CALL, the challenge verdict
    # animation (hammer / check / fail +6) runs for ~1-2s.  Block the next
    # P/UP/PC/UPC/D until this window elapses AND the scene has left
    # challenge_prompt/animation (m003 f869/f981 stole plays 1s after tap).
    post_challenge_guard_ms: float = 2200.0
    stuck_retry_after_ms: float = 2000.0
    max_safe_retries: int = 1
    rate_limit_window_s: float = 60.0
    rate_limit_max_taps: int = 35
    min_tap_interval_ms: float = 40.0
    hand_fence_y_min_norm: int = HAND_FENCE_Y_NORM
    canvas_w: int = CANVAS_W
    canvas_h: int = CANVAS_H
    allow_taps: bool = True
    dry_run: bool = False


@dataclass
class TapStep:
    role: str
    x_norm: int
    y_norm: int
    x_px: int
    y_px: int
    delay_before_ms: float = 0.0
    wait_for_popup: Optional[str] = None
    popup_timeout_ms: float = 0.0
    description: str = ""

    def as_dict(self) -> dict:
        return {
            "role": self.role,
            "x_norm": self.x_norm,
            "y_norm": self.y_norm,
            "x_px": self.x_px,
            "y_px": self.y_px,
            "delay_before_ms": float(self.delay_before_ms),
            "wait_for_popup": self.wait_for_popup,
            "popup_timeout_ms": float(self.popup_timeout_ms),
            "description": self.description,
        }


@dataclass
class ExecutionResult:
    action_kind: str = "N"
    line: str = "N"
    status: str = "ok"  # ok | noop | dry_run | blocked | timeout | stopped | fused
    blocked_reason: str = ""
    planned_steps: list[dict] = field(default_factory=list)
    taps: list[dict] = field(default_factory=list)
    retry: bool = False
    retry_count: int = 0
    color_select_retry_count: int = 0
    error: str = ""
    post_challenge_guard_remaining_ms: float = 0.0
    # Phase 16 diagnostics: final-card wild win skipped the colour wheel.
    color_select_skipped_on_win: bool = False
    win_skip_reason: str = ""

    @property
    def ok(self) -> bool:
        return self.status in ("ok", "dry_run", "noop")

    def as_dict(self) -> dict:
        return {
            "action_kind": self.action_kind,
            "line": self.line,
            "status": self.status,
            "ok": self.ok,
            "blocked_reason": self.blocked_reason,
            "planned_steps": self.planned_steps,
            "taps": self.taps,
            "retry": self.retry,
            "retry_count": self.retry_count,
            "color_select_retry_count": self.color_select_retry_count,
            "post_challenge_guard_remaining_ms": round(float(self.post_challenge_guard_remaining_ms), 1),
            "error": self.error,
            "color_select_skipped_on_win": bool(self.color_select_skipped_on_win),
            "win_skip_reason": self.win_skip_reason,
        }


def norm_to_pixel(x_norm: float, y_norm: float, w: int = CANVAS_W, h: int = CANVAS_H) -> tuple[int, int]:
    x = int(round(float(x_norm) / 1000.0 * (w - 1)))
    y = int(round(float(y_norm) / 1000.0 * (h - 1)))
    return x, y


def load_button_config(path: str | Path = DEFAULT_CONFIG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


class AdbTapSender:
    """Thin ADB tap sender locked behind allow_taps (never used in dry-run)."""

    def __init__(self, serial: str | None = DEFAULT_SERIAL, *, adb_bin: str = ADB_BIN,
                 allow_taps: bool = True, runner: Callable[..., Any] = subprocess.run) -> None:
        self.serial = serial
        self.adb_bin = adb_bin
        self.allow_taps = bool(allow_taps)
        self.runner = runner

    def command_for(self, x: int, y: int) -> list[str]:
        serial = resolve_serial(self.serial)
        return [self.adb_bin, "-s", serial, "shell", "input", "tap", str(int(x)), str(int(y))]

    def tap(self, x: int, y: int) -> Any:
        if not self.allow_taps:
            raise ExecutorSafetyError("taps disabled (allow_taps=False)")
        if not (0 <= int(x) < CANVAS_W and 0 <= int(y) < CANVAS_H):
            raise ExecutorSafetyError(f"tap pixel out of bounds: ({x}, {y})")
        return self.runner(self.command_for(int(x), int(y)), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=10.0, check=False)


class WaydroidExecutor:
    def __init__(
        self,
        config: Optional[ExecutorConfig] = None,
        *,
        tap_fn: Optional[Callable[[int, int], Any]] = None,
        probe_fn: Optional[Callable[[], Optional[dict]]] = None,
        capture_fn: Optional[Callable[[], Any]] = None,
        clock_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
        log_fn: Optional[Callable[[dict], None]] = None,
        stop_fn: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.cfg = config or ExecutorConfig()
        self.config_data = load_button_config(self.cfg.config_path)
        self.policy = str(self.config_data.get("CHALLENGE_POLICY") or "")
        self.challenge_call_enabled = bool(
            self.config_data.get("CHALLENGE_CALL_ENABLED") is True
            and str(self.config_data.get("CHALLENGE_DECISION_MODE") or "").upper()
            == "CONSERVATIVE_EV"
        )
        self.buttons = dict(self.config_data.get("buttons") or {})
        self.clock = clock_fn
        self.sleep = sleep_fn
        self.probe_fn = probe_fn
        self.capture_fn = capture_fn
        self.log_fn = log_fn
        self.stop_fn = stop_fn
        self.dry_run = bool(self.cfg.dry_run)
        if self.cfg.allow_taps and not self.dry_run:
            self._sender: Optional[AdbTapSender] = AdbTapSender(
                self.cfg.serial, allow_taps=self.cfg.allow_taps)
            self.tap_fn = tap_fn or self._sender.tap
        else:
            self._sender = None
            self.tap_fn = tap_fn  # may be None; guarded by allow/dry-run
        # Guard state.
        self._awaiting_change = False
        self._locked_action_sig: Optional[tuple] = None
        self._start_obs: Optional[dict] = None
        self._last_action_time: float = 0.0
        self._cooldown_until: float = 0.0
        self._retry_count = 0
        self._suspended = False
        self._fused = False
        self._tap_times: list[float] = []
        self._last_tap_time: float = -1e9
        self._last_tap_coord: Optional[tuple[int, int]] = None
        self._last_color_tap_time: float = -1e9
        self._post_challenge_until: float = 0.0
        self._post_challenge_armed_at: float = 0.0
        self._last_observed_scene: str = ""
        self._last_popup_frame_rgb: Any = None
        self._last_popup_was_cube: bool = False
        self._last_popup_probe_info: dict[str, Any] = {}
        self._last_popup_skipped_on_win: bool = False
        self._last_popup_win_skip_reason: str = ""
        self.guard_events: list[dict] = []

    # ------------------------------------------------------------------ utils
    def _log(self, event: dict) -> None:
        event = dict(event)
        event.setdefault("ts", time.strftime("%Y-%m-%dT%H:%M:%S"))
        event.setdefault("mono", self.clock())
        self.guard_events.append(event)
        if self.log_fn is not None:
            self.log_fn(event)

    def _button_norm(self, name: str) -> tuple[int, int]:
        if name in FORBIDDEN_BUTTONS:
            raise ExecutorSafetyError(f"forbidden button (CHALLENGE_POLICY=DO_NOT_CHALLENGE): {name}")
        b = self.buttons.get(name)
        if not isinstance(b, dict) or "x_norm" not in b or "y_norm" not in b:
            raise ExecutorSafetyError(f"missing button config: {name}")
        if not bool(b.get("verified")):
            raise ExecutorSafetyError(f"button not formally verified: {name}")
        return int(b["x_norm"]), int(b["y_norm"])

    def _make_step(self, role: str, x_norm: float | int, y_norm: float | int, *,
                   delay_before_ms: float = 0.0, wait_for_popup: Optional[str] = None,
                   popup_timeout_ms: float = 0.0, description: str = "") -> TapStep:
        if role in FORBIDDEN_BUTTONS:
            raise ExecutorSafetyError(f"forbidden button tap: {role}")
        if not (0 <= float(x_norm) <= 1000 and 0 <= float(y_norm) <= 1000):
            raise ExecutorSafetyError(f"norm out of range: ({x_norm}, {y_norm})")
        x_px, y_px = norm_to_pixel(x_norm, y_norm, self.cfg.canvas_w, self.cfg.canvas_h)
        if not (0 <= x_px < self.cfg.canvas_w and 0 <= y_px < self.cfg.canvas_h):
            raise ExecutorSafetyError(f"pixel out of bounds: ({x_px}, {y_px})")
        return TapStep(role=role, x_norm=int(round(float(x_norm))), y_norm=int(round(float(y_norm))),
                       x_px=x_px, y_px=y_px, delay_before_ms=float(delay_before_ms),
                       wait_for_popup=wait_for_popup, popup_timeout_ms=float(popup_timeout_ms),
                       description=description)

    def _challenge_button_norm(self) -> tuple[int, int]:
        """Return separately verified challenge-button coords for CHALLENGE_CALL.

        ``_button_norm`` / ``_make_step`` keep hard-forbidding the button for
        all legacy action paths; this dedicated path is reachable only from
        explicit kind=CHALLENGE_CALL when the conservative-EV config is on.
        """
        if not self.challenge_call_enabled:
            raise ExecutorSafetyError(
                "CHALLENGE_CALL disabled (CHALLENGE_CALL_ENABLED/CONSERVATIVE_EV required)"
            )
        if self.policy and self.policy != "DO_NOT_CHALLENGE":
            raise ExecutorSafetyError("unexpected legacy CHALLENGE_POLICY tampering")
        name = "plus4_challenge_btn"
        b = self.buttons.get(name)
        if not isinstance(b, dict) or "x_norm" not in b or "y_norm" not in b:
            raise ExecutorSafetyError(f"missing button config: {name}")
        if not bool(b.get("verified")) or bool(b.get("deprecated")):
            raise ExecutorSafetyError(f"button not formally verified: {name}")
        return int(b["x_norm"]), int(b["y_norm"])

    def _make_challenge_step(
        self, x_norm: float | int, y_norm: float | int, *,
        description: str = "challenge +4",
    ) -> TapStep:
        if not self.challenge_call_enabled:
            raise ExecutorSafetyError("CHALLENGE_CALL disabled")
        if not (0 <= float(x_norm) <= 1000 and 0 <= float(y_norm) <= 1000):
            raise ExecutorSafetyError(f"norm out of range: ({x_norm}, {y_norm})")
        x_px, y_px = norm_to_pixel(x_norm, y_norm, self.cfg.canvas_w, self.cfg.canvas_h)
        if not (0 <= x_px < self.cfg.canvas_w and 0 <= y_px < self.cfg.canvas_h):
            raise ExecutorSafetyError(f"pixel out of bounds: ({x_px}, {y_px})")
        return TapStep(
            role="plus4_challenge_btn",
            x_norm=int(round(float(x_norm))),
            y_norm=int(round(float(y_norm))),
            x_px=x_px, y_px=y_px,
            delay_before_ms=0.0, wait_for_popup=None, popup_timeout_ms=0.0,
            description=description,
        )

    def _validate_hand_point(self, x_norm: float, y_norm: float) -> None:
        if not (0 <= float(x_norm) <= 1000 and 0 <= float(y_norm) <= 1000):
            raise ExecutorSafetyError(f"hand target norm out of range: ({x_norm}, {y_norm})")
        if float(y_norm) < float(self.cfg.hand_fence_y_min_norm):
            raise ExecutorSafetyError(
                f"hand target outside bottom fence y_norm>={self.cfg.hand_fence_y_min_norm}: ({x_norm}, {y_norm})")
        x_px, y_px = norm_to_pixel(x_norm, y_norm, self.cfg.canvas_w, self.cfg.canvas_h)
        if not (0 <= x_px < self.cfg.canvas_w and 0 <= y_px < self.cfg.canvas_h):
            raise ExecutorSafetyError(f"hand target pixel out of bounds: ({x_px}, {y_px})")

    @staticmethod
    def _step_text(step: TapStep) -> str:
        return "wait_color_select" if step.wait_for_popup else f"tap({step.x_px},{step.y_px})"

    def format_plan_text(self, steps: list[TapStep]) -> str:
        parts: list[str] = []
        for i, st in enumerate(steps):
            if i > 0 and st.delay_before_ms > 0:
                parts.append(f"{int(round(st.delay_before_ms))}ms")
            if st.wait_for_popup:
                parts.append(f"wait({st.wait_for_popup},<={int(st.popup_timeout_ms)}ms)")
            parts.append(f"tap({st.x_px},{st.y_px})")
        return " -> ".join(parts)

    # ------------------------------------------------------------ action plan
    def normalize_action(
        self, action: Any, *, scene: Optional[str] = None,
        observation: Optional[dict] = None,
    ) -> dict:
        res = action if isinstance(action, dict) else None
        if res is not None and isinstance(res.get("decision"), dict):
            dec = res["decision"]
            kind = str(res.get("action_kind") or dec.get("kind") or "N")
            x_norm = res.get("x_norm", dec.get("x_norm"))
            y_norm = res.get("y_norm", dec.get("y_norm"))
            flags = dict(dec.get("flags") or res.get("flags") or {})
            color = (res.get("color") or dec.get("color")
                     or flags.get("selected_color") or flags.get("color"))
            selected = dec.get("selected_card")
            line = str(res.get("action_line") or dec.get("line") or kind)
            scene = scene or res.get("scene") or (res.get("gate") or {}).get("scene")
        elif res is not None:
            kind = str(res.get("action_kind") or res.get("kind") or "N")
            dec = res.get("decision") if isinstance(res.get("decision"), dict) else {}
            x_norm = res.get("x_norm", dec.get("x_norm"))
            y_norm = res.get("y_norm", dec.get("y_norm"))
            flags = dict(res.get("flags") or dec.get("flags") or {})
            color = (res.get("color") or dec.get("color")
                     or flags.get("selected_color") or flags.get("color"))
            selected = res.get("selected_card", dec.get("selected_card"))
            line = str(res.get("action_line") or res.get("line") or dec.get("line") or kind)
            scene = scene or res.get("scene")
        else:
            kind = str(getattr(action, "kind", "N"))
            x_norm = getattr(action, "x_norm", None)
            y_norm = getattr(action, "y_norm", None)
            color = getattr(action, "color", None)
            flags = dict(getattr(action, "flags", {}) or {})
            selected = getattr(action, "selected_card", None)
            line = str(getattr(action, "line", kind))
        obs_scene = (observation or {}).get("scene") if isinstance(observation, dict) else None
        scene = str(scene or obs_scene or "").strip().lower()
        # Phase 13 explicit challenge-call marker: normalize only when kind is
        # already CHALLENGE_CALL (legacy P + plus4_challenge_btn stays P and is
        # blocked below / by scene mismatch with zero taps).
        if kind == "CHALLENGE_CALL" and scene == "challenge_prompt":
            flags["button"] = "plus4_challenge_btn"
            if not selected:
                selected = "质疑!"
        # Challenge policy mapping: pipeline legacy emits P + decline-button flag.
        if kind != "CHALLENGE_CALL" and scene == "challenge_prompt" and (
            kind == "CHALLENGE_DECLINE"
            or flags.get("button") == "plus4_decline_btn"
            or selected == "接受加牌"
        ):
            kind = "CHALLENGE_DECLINE"
        if kind == "CHALLENGE_DECLINE" and self.policy and self.policy != "DO_NOT_CHALLENGE":
            # Even if config was tampered, code-level hard forbid persists.
            raise ExecutorSafetyError("CHALLENGE_POLICY must remain DO_NOT_CHALLENGE")
        return {
            "kind": kind, "x_norm": x_norm, "y_norm": y_norm, "color": color,
            "flags": flags, "selected_card": selected, "line": line, "scene": scene,
        }

    def plan_action(self, action: Any, *, scene: Optional[str] = None,
                    observation: Optional[dict] = None) -> list[TapStep]:
        a = self.normalize_action(action, scene=scene, observation=observation)
        kind = a["kind"]
        scene = a["scene"]
        color = str(a["color"]).upper() if a["color"] else None
        x_norm, y_norm = a["x_norm"], a["y_norm"]
        steps: list[TapStep] = []
        if kind not in ALLOWED_SCENES:
            if kind in ("N", "WAIT", ""):
                return []
            raise ExecutorSafetyError(f"unsupported action kind: {kind}")
        if scene and scene in SILENT_SCENES:
            raise _BlockedExecution("blocked", f"silent_scene:{scene}")
        allowed = ALLOWED_SCENES[kind]
        if scene and scene not in allowed:
            raise _BlockedExecution("blocked", f"action_scene_mismatch:{kind}@{scene}")
        if kind in HAND_KINDS:
            if x_norm is None or y_norm is None:
                raise ExecutorSafetyError(f"{kind} requires hand coordinates")
            self._validate_hand_point(x_norm, y_norm)
            second_y = float(y_norm) + float(self.cfg.second_tap_dy_norm)
            self._validate_hand_point(x_norm, second_y)
            if kind == "UP":
                ux, uy = self._button_norm("uno_btn")
                steps.append(self._make_step("uno_btn", ux, uy, delay_before_ms=0.0,
                                             description="UNO button"))
            elif kind == "UPC":
                ux, uy = self._button_norm("uno_btn")
                steps.append(self._make_step("uno_btn", ux, uy, delay_before_ms=0.0,
                                             description="UNO button"))
            # Two-step play: first tap selects target card (others drop), second
            # tap on the same card actually plays it.
            steps.append(self._make_step("hand_card", x_norm, y_norm,
                                         delay_before_ms=(self.cfg.uno_to_play_delay_ms if kind in ("UP", "UPC") else 0.0),
                                         description="select card"))
            steps.append(self._make_step("hand_card", x_norm, second_y,
                                         delay_before_ms=self.cfg.select_confirm_delay_ms,
                                         description="confirm play"))
            if kind in ("PC", "UPC"):
                if color not in COLOR_BUTTONS:
                    raise ExecutorSafetyError(f"{kind} requires valid color R/B/G/Y, got {color}")
                bx, by = self._button_norm(COLOR_BUTTONS[color])
                steps.append(self._make_step(COLOR_BUTTONS[color], bx, by, delay_before_ms=0.0,
                                             wait_for_popup="color_select",
                                             popup_timeout_ms=self.cfg.color_select_timeout_ms,
                                             description=f"color {color}"))
            return steps
        if kind == "C":
            if color not in COLOR_BUTTONS:
                raise ExecutorSafetyError(f"C requires valid color R/B/G/Y, got {color}")
            bx, by = self._button_norm(COLOR_BUTTONS[color])
            return [self._make_step(COLOR_BUTTONS[color], bx, by, description=f"color {color}")]
        if kind == "D":
            dx, dy = self._button_norm("draw_pile")
            return [self._make_step("draw_pile", dx, dy, description="intentional draw")]
        if kind == "CHALLENGE_DECLINE":
            if self.policy != "DO_NOT_CHALLENGE":
                raise ExecutorSafetyError("CHALLENGE_POLICY must be DO_NOT_CHALLENGE")
            bx, by = self._button_norm("plus4_decline_btn")
            return [self._make_step("plus4_decline_btn", bx, by, description="accept/decline +4")]
        if kind == "CHALLENGE_CALL":
            if not self.challenge_call_enabled:
                raise ExecutorSafetyError(
                    "CHALLENGE_CALL disabled (CHALLENGE_CALL_ENABLED/CONSERVATIVE_EV required)"
                )
            flags = a.get("flags") or {}
            if flags.get("challenge_authorized") is False:
                raise ExecutorSafetyError("CHALLENGE_CALL not authorized by conservative evaluation")
            bx, by = self._challenge_button_norm()
            return [self._make_challenge_step(bx, by, description="challenge +4 (质疑!)")]
        if kind == "DRAW_PLAY":
            bx, by = self._button_norm("draw_result_play_btn")
            steps.append(self._make_step("draw_result_play_btn", bx, by,
                                         description="draw_result play"))
            # Drawn wild / wild+4: after tapping play the game opens the
            # colour wheel just like PC/UPC.  Chain the wait+colour tap so the
            # action completes in-frame instead of idling to timeout.
            selected_txt = str(a.get("selected_card") or "")
            flags = a.get("flags") or {}
            drawn_txt = str(flags.get("drawn_card") or flags.get("drawn_card_label") or "")
            is_wild = ("万能" in selected_txt or "wild" in selected_txt.lower()
                       or "万能" in drawn_txt or "wild" in drawn_txt.lower())
            if is_wild:
                if color not in COLOR_BUTTONS:
                    raise ExecutorSafetyError(
                        f"DRAW_PLAY wild requires valid color R/B/G/Y, got {color}")
                cx, cy = self._button_norm(COLOR_BUTTONS[color])
                steps.append(self._make_step(
                    COLOR_BUTTONS[color], cx, cy, delay_before_ms=0.0,
                    wait_for_popup="color_select",
                    popup_timeout_ms=self.cfg.color_select_timeout_ms,
                    description=f"color {color}"))
            return steps
        if kind == "DRAW_KEEP":
            bx, by = self._button_norm("draw_result_keep_btn")
            return [self._make_step("draw_result_keep_btn", bx, by, description="draw_result keep")]
        return []

    # ------------------------------------------------------------- guard state
    @staticmethod
    def _start_obs_snapshot(observation: Optional[dict], scene: str) -> dict:
        obs = observation if isinstance(observation, dict) else {}
        gate = obs.get("gate") if isinstance(obs.get("gate"), dict) else {}
        operable = obs.get("operable", obs.get("gate_operable", gate.get("gate_operable", scene in MODAL_SCENES)))
        return {
            "scene": str(obs.get("scene") or scene or ""),
            "operable": bool(operable),
            "hand_count": int(obs.get("hand_count", 0) or 0),
            "top_card_label": str(obs.get("top_card_label") or ""),
        }

    @staticmethod
    def _visible_change(start: Optional[dict], cur: Optional[dict]) -> bool:
        if not start or not cur:
            return False
        if int(cur.get("hand_count", 0)) != int(start.get("hand_count", 0)):
            return True
        if str(cur.get("scene") or "") != str(start.get("scene") or ""):
            return True
        if bool(start.get("operable")) and not bool(cur.get("operable")):
            return True
        # Popup disappears / returns to normal is caught by scene change;
        # leaving MY_TURN is caught by operable true->false.  A mere label
        # jitter on the top card does NOT unlock (strict visible change).
        return False

    def observe(self, observation: Optional[dict]) -> bool:
        """Feed a fresh observation; returns True if a visible change unlocked."""
        if observation is not None:
            self._last_observed_scene = str(observation.get("scene") or "").lower()
        if observation is None or not self._awaiting_change:
            return False
        cur = self._start_obs_snapshot(observation, str(observation.get("scene") or ""))
        if self._visible_change(self._start_obs, cur):
            self._awaiting_change = False
            self._suspended = False
            self._retry_count = 0
            self._locked_action_sig = None
            self._start_obs = None
            self._log({"event": "turn_unlock", "reason": "visible_state_change", "obs": cur})
            return True
        return False

    def reset_guard(self) -> None:
        self._awaiting_change = False
        self._locked_action_sig = None
        self._start_obs = None
        self._last_action_time = 0.0
        self._cooldown_until = 0.0
        self._retry_count = 0
        self._suspended = False
        self._fused = False
        self._tap_times.clear()
        self._last_tap_time = -1e9
        self._last_tap_coord = None
        self._last_color_tap_time = -1e9
        self._post_challenge_until = 0.0
        self._post_challenge_armed_at = 0.0

    def post_challenge_guard_state(self, now: Optional[float] = None) -> dict:
        """Diagnostic snapshot of the Phase 14 post-challenge settle guard."""
        t = self.clock() if now is None else float(now)
        if self._post_challenge_until <= 0.0:
            return {"armed": False, "remaining_ms": 0.0, "scene": self._last_observed_scene}
        return {
            "armed": True,
            "remaining_ms": round(max(0.0, (self._post_challenge_until - t) * 1000.0), 1),
            "guard_ms": float(self.cfg.post_challenge_guard_ms),
            "scene": self._last_observed_scene,
        }

    @staticmethod
    def _action_signature(a: dict) -> tuple:
        return (
            a["kind"], a["x_norm"], a["y_norm"], a["color"],
            a["flags"].get("button"), a["flags"].get("target_slot"),
            a.get("selected_card"), a.get("scene"),
        )

    # ------------------------------------------------------------- execution
    def take_timeout_frame(self) -> Any:
        """Return (and clear) the last captured poll frame for timeout evidence."""
        frame = self._last_popup_frame_rgb
        self._last_popup_frame_rgb = None
        return frame

    def _has_popup_probe(self) -> bool:
        return self.probe_fn is not None or self.capture_fn is not None

    @staticmethod
    def _popup_probe_info(payload: dict, *, scene: str) -> dict[str, Any]:
        """Extract terminal / winning-hand signals from a probe payload."""
        flags = payload.get("flags") if isinstance(payload.get("flags"), dict) else {}
        raw_hc = payload.get("hand_count", flags.get("hand_count"))
        hand_count: Optional[int] = None
        if raw_hc is not None:
            try:
                hand_count = int(raw_hc)
            except (TypeError, ValueError):
                hand_count = None
        hand_empty = bool(payload.get("hand_empty") or flags.get("hand_empty"))
        round_end = bool(payload.get("round_end") or flags.get("round_end"))
        scene_l = str(scene or "").strip().lower()
        explicit_terminal = bool(
            payload.get("terminal") or payload.get("settlement")
            or flags.get("terminal") or flags.get("settlement")
            or flags.get("game_over") or flags.get("match_end")
        )
        strong_terminal = bool(
            scene_l in STRONG_TERMINAL_SCENES
            or explicit_terminal
        )
        terminal = bool(
            scene_l in TERMINAL_SCENES or hand_empty or round_end
            or explicit_terminal
        )
        terminal_reason = ""
        if scene_l in STRONG_TERMINAL_SCENES:
            terminal_reason = f"terminal_scene:{scene_l}"
        elif explicit_terminal:
            terminal_reason = "terminal_flag"
        elif round_end:
            terminal_reason = "round_end_flag"
        elif hand_empty:
            terminal_reason = "hand_empty"
        return {
            "scene": scene_l,
            "hand_count": hand_count,
            "hand_empty": hand_empty,
            "round_end": round_end,
            "terminal": terminal,
            "strong_terminal": strong_terminal,
            "terminal_reason": terminal_reason,
        }

    def _probe_popup_state(self, popup: str) -> tuple[bool, bool]:
        """Probe once; return ``(popup_present, is_cube_color_selector)``.

        ``popup_present`` is true for the exact scene or, for color_select, the
        real self-active 3D cube candidate.  ``is_cube_color_selector`` records
        which layout was seen so cube-centered coordinates can be used without
        changing the verified flat-wheel points.

        Also records a compact probe snapshot in ``_last_popup_probe_info`` so
        a final-card wild win (no wheel, settlement / hand_empty) can be told
        apart from a genuinely missing popup without changing this API.
        """
        self._last_popup_probe_info = {}
        if self.probe_fn is None and self.capture_fn is not None:
            from vision_gate.gate import GateConfig, analyze_rgb
            gate_cfg = GateConfig(legacy_animation_draw_result=False)
            try:
                rgb = self.capture_fn()
                # Retain the latest poll frame as evidence if this wait times
                # out; no copy needed while polling.
                self._last_popup_frame_rgb = rgb
                res = analyze_rgb(rgb, gate_cfg)
            except Exception as exc:
                return False, False
            scene = str(res.get("scene") or "")
            cube = bool(res.get("cube_color_select_candidate", False))
            self._last_popup_probe_info = self._popup_probe_info(res, scene=scene)
            present = scene == popup or (
                popup == "color_select" and scene != popup and cube
            )
            return present, bool(popup == "color_select" and present and cube)
        if self.probe_fn is None:
            return True, False
        try:
            obs = self.probe_fn()
        except Exception:
            return False, False
        if not isinstance(obs, dict):
            return False, False
        scene = str(obs.get("scene") or "")
        cube = bool(
            obs.get("cube_color_select_candidate")
            or obs.get("cube")
            or obs.get("is_cube")
        )
        self._last_popup_probe_info = self._popup_probe_info(obs, scene=scene)
        present = scene == popup or (
            popup == "color_select" and scene != popup and cube
        )
        return present, bool(popup == "color_select" and present and cube)

    @staticmethod
    def _extract_hand_count(value: Any) -> Optional[int]:
        if not isinstance(value, dict):
            return None
        raw = value.get("hand_count")
        if raw is None and isinstance(value.get("decision"), dict):
            raw = value["decision"].get("hand_count")
        if raw is None:
            return None
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None

    def _wild_win_context(self, kind: str, a: dict, action: Any,
                          start_obs: Optional[dict], obs: Optional[dict]) -> tuple[bool, str]:
        """Detect a final-card wild play (hand_count == 1 -> immediate win)."""
        if kind not in ("PC", "UPC", "DRAW_PLAY"):
            return False, ""
        counts = [
            self._extract_hand_count(start_obs),
            self._extract_hand_count(obs),
            self._extract_hand_count(action),
        ]
        if any(c == 1 for c in counts):
            return True, "last_card_win_hand_count_1"
        return False, ""

    def _poll_for_popup(self, popup: str, timeout_ms: float, *,
                        win_context: bool = False,
                        win_reason: str = "") -> bool:
        self._last_popup_frame_rgb = None
        self._last_popup_was_cube = False
        self._last_popup_probe_info = {}
        self._last_popup_skipped_on_win = False
        self._last_popup_win_skip_reason = ""
        if not self._has_popup_probe():
            return True  # no probe available: caller mocks assume popup present
        t0 = self.clock()
        while True:
            present, is_cube = self._probe_popup_state(popup)
            if present:
                self._last_popup_frame_rgb = None
                self._last_popup_was_cube = bool(is_cube)
                return True
            if popup == "color_select":
                info = self._last_popup_probe_info or {}
                skip_reason = ""
                if info.get("strong_terminal"):
                    skip_reason = str(info.get("terminal_reason") or "terminal")
                elif info.get("hand_count") in (0, 1):
                    skip_reason = (
                        f"winning_hand_probe_hand_count_{info.get('hand_count')}"
                    )
                elif win_context:
                    skip_reason = str(
                        info.get("terminal_reason")
                        or win_reason or "last_card_win"
                    )
                if skip_reason:
                    # Final-card wild win: the game settles directly instead
                    # of opening the colour wheel.  Treat the play as a
                    # success without waiting out the popup timeout or tapping
                    # a stale wheel coordinate.
                    self._last_popup_frame_rgb = None
                    self._last_popup_skipped_on_win = True
                    self._last_popup_win_skip_reason = skip_reason
                    return True
            elapsed_ms = (self.clock() - t0) * 1000.0
            if elapsed_ms >= timeout_ms:
                return False
            self.sleep(max(0.001, self.cfg.color_select_poll_interval_ms / 1000.0))

    def _color_step_for_layout(
        self, base_step: TapStep, *, color_role: str, cube: bool
    ) -> TapStep:
        if not cube:
            return base_step
        cube_name = COLOR_CUBE_BUTTONS.get(color_role)
        if not cube_name:
            return base_step
        try:
            cx, cy = self._button_norm(cube_name)
        except ExecutorSafetyError:
            return base_step
        return self._make_step(
            base_step.role, cx, cy,
            delay_before_ms=base_step.delay_before_ms,
            wait_for_popup=base_step.wait_for_popup,
            popup_timeout_ms=base_step.popup_timeout_ms,
            description=base_step.description,
        )

    def _send_tap(self, step: TapStep, a: dict, frame_idx: Any = None) -> dict:
        if self.dry_run:
            return {**step.as_dict(), "actual": False}
        if self.stop_fn is not None and self.stop_fn():
            raise _BlockedExecution("stopped", "stop_requested")
        if self._fused:
            raise _BlockedExecution("fused", "rate_limit_fused")
        if self.cfg.allow_taps and self.tap_fn is None:
            raise ExecutorSafetyError("no tap_fn / taps disabled")
        now = self.clock()
        # Sliding-window fuse: >35 taps in 60s => stop permanently.
        cutoff = now - float(self.cfg.rate_limit_window_s)
        self._tap_times = [t for t in self._tap_times if t > cutoff]
        if len(self._tap_times) >= int(self.cfg.rate_limit_max_taps):
            self._fused = True
            self._log({"event": "fuse", "reason": "rate_limit_exceeded", "taps_in_window": len(self._tap_times)})
            raise _BlockedExecution("fused", "rate_limit_fused")
        # Anti-double-tap minimum interval.
        min_gap = float(self.cfg.min_tap_interval_ms) / 1000.0
        if now - self._last_tap_time < min_gap:
            self.sleep(min_gap - (now - self._last_tap_time))
            now = self.clock()
            if now - self._last_tap_time < min_gap - 1e-6:
                raise _BlockedExecution("blocked", "double_tap_guard")
        if not (0 <= step.x_px < self.cfg.canvas_w and 0 <= step.y_px < self.cfg.canvas_h):
            raise ExecutorSafetyError(f"tap pixel out of bounds: ({step.x_px}, {step.y_px})")
        if step.role in FORBIDDEN_BUTTONS:
            _allow_challenge = bool(
                step.role == "plus4_challenge_btn"
                and a.get("kind") == "CHALLENGE_CALL"
                and self.challenge_call_enabled
            )
            if not _allow_challenge:
                raise ExecutorSafetyError("forbidden challenge button tap attempted")
        if self.cfg.allow_taps and not self.dry_run:
            assert self.tap_fn is not None
            self.tap_fn(step.x_px, step.y_px)
        self._tap_times.append(now)
        self._last_tap_time = now
        self._last_tap_coord = (step.x_px, step.y_px)
        if step.role in COLOR_BUTTONS.values():
            self._last_color_tap_time = now
        rec = {
            "actual": True,
            "action_kind": a["kind"],
            "line": a["line"],
            "role": step.role,
            "x_norm": step.x_norm,
            "y_norm": step.y_norm,
            "x_px": step.x_px,
            "y_px": step.y_px,
            "frame_idx": frame_idx,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "mono": round(now, 4),
        }
        self._log({"event": "tap", **rec})
        return rec

    # --------------------------------------------------- Phase 6 UI buttons
    def button_is_verified(self, name: str) -> bool:
        if name in FORBIDDEN_BUTTONS or name not in UI_BUTTON_WHITELIST:
            return False
        b = self.buttons.get(name)
        return bool(
            isinstance(b, dict)
            and b.get("verified") is True
            and not bool(b.get("deprecated"))
            and "x_norm" in b and "y_norm" in b
        )

    def plan_ui_button(self, name: str) -> TapStep:
        """Plan a single verified Phase 6 lobby/leaderboard button tap.

        Code-level verification guard: unverified/deprecated/unknown buttons
        (including any popup/recharge/mall buttons) are hard-blocked even if a
        caller asks explicitly or config is edited."""
        if name in FORBIDDEN_BUTTONS:
            raise ExecutorSafetyError(f"forbidden button: {name}")
        if name not in UI_BUTTON_WHITELIST:
            raise ExecutorSafetyError(f"ui button not whitelisted: {name}")
        b = self.buttons.get(name)
        if not isinstance(b, dict) or "x_norm" not in b or "y_norm" not in b:
            raise ExecutorSafetyError(f"missing button config: {name}")
        if b.get("verified") is not True:
            raise ExecutorSafetyError(f"button not formally verified: {name}")
        if bool(b.get("deprecated")):
            raise ExecutorSafetyError(f"deprecated button blocked: {name}")
        x_norm, y_norm = self._button_norm(name)
        return self._make_step(
            name, x_norm, y_norm,
            description=f"verified UI button {name}",
        )

    def tap_ui_button(
        self,
        name: str,
        *,
        frame_idx: Any = None,
        reason: str = "",
    ) -> ExecutionResult:
        """Single tap on a verified lobby/leaderboard button with code guard."""
        line = f"UI_BUTTON {name}"
        try:
            step = self.plan_ui_button(name)
        except ExecutorSafetyError as exc:
            self._log({
                "event": "blocked_ui_button", "button": name,
                "reason": str(exc), "frame_idx": frame_idx,
            })
            return ExecutionResult(
                action_kind="UI_BUTTON", line=line, status="blocked",
                blocked_reason=f"ui_button_blocked:{exc}", error=str(exc),
            )
        planned = [step.as_dict()]
        if self.dry_run:
            return ExecutionResult(
                action_kind="UI_BUTTON", line=line, status="dry_run",
                planned_steps=planned,
            )
        if not self.cfg.allow_taps:
            return ExecutionResult(
                action_kind="UI_BUTTON", line=line, status="blocked",
                blocked_reason="taps_disabled", planned_steps=planned,
            )
        try:
            rec = self._send_tap(
                step,
                {"kind": "UI_BUTTON", "line": line, "reason": reason},
                frame_idx=frame_idx,
            )
        except _BlockedExecution as exc:
            self._log({"event": "blocked", "action_kind": "UI_BUTTON", "button": name,
                       "reason": exc.reason})
            return ExecutionResult(
                action_kind="UI_BUTTON", line=line, status=exc.status,
                blocked_reason=exc.reason, planned_steps=planned,
            )
        except ExecutorSafetyError as exc:
            self._log({"event": "blocked", "action_kind": "UI_BUTTON", "button": name,
                       "reason": str(exc)})
            return ExecutionResult(
                action_kind="UI_BUTTON", line=line, status="blocked",
                blocked_reason=str(exc), error=str(exc), planned_steps=planned,
            )
        return ExecutionResult(
            action_kind="UI_BUTTON", line=line, status="ok",
            planned_steps=planned, taps=[rec],
        )

    def execute(
        self,
        action: Any,
        *,
        scene: Optional[str] = None,
        observation: Optional[dict] = None,
        frame_idx: Any = None,
        confirm_fn: Optional[Callable[[dict, list[TapStep], str], Any]] = None,
    ) -> ExecutionResult:
        if observation is not None:
            # Feed fresh state even on N/noop frames so a visible state change
            # unlocks a pending turn lock as soon as it is observed.
            self.observe(observation)
        try:
            a = self.normalize_action(action, scene=scene, observation=observation)
        except ExecutorSafetyError as exc:
            return ExecutionResult(action_kind="?", status="blocked", blocked_reason=str(exc), error=str(exc))
        kind = a["kind"]
        if kind in ("N", "WAIT", ""):
            return ExecutionResult(action_kind=kind or "N", line=a["line"], status="noop")
        # Phase 14 P0: post-challenge settlement cooldown.  Only the next
        # play/draw actions are held; the guard lifts once the time window has
        # elapsed AND the scene is no longer challenge_prompt/animation.  A
        # successful challenge that hands the turn back to self can therefore
        # play immediately after the cooldown without waiting to time out.
        if kind in (set(HAND_KINDS) | {"D", "DRAW_PLAY"}) and self._post_challenge_until > 0.0:
            guard_obs = observation if isinstance(observation, dict) else None
            guard_scene = str(
                (guard_obs.get("scene") if guard_obs is not None else "")
                or scene
                or self._last_observed_scene
                or ""
            ).lower()
            now_guard = self.clock()
            remaining_ms = max(0.0, (self._post_challenge_until - now_guard) * 1000.0)
            if remaining_ms > 0.0 or guard_scene in ("challenge_prompt", "animation", ""):
                self._log({
                    "event": "blocked",
                    "action_kind": kind,
                    "reason": "post_challenge_guard",
                    "remaining_ms": round(remaining_ms, 1),
                    "scene": guard_scene,
                })
                return ExecutionResult(
                    action_kind=kind, line=a["line"], status="blocked",
                    blocked_reason="post_challenge_guard",
                    post_challenge_guard_remaining_ms=round(remaining_ms, 1),
                )
            self._post_challenge_until = 0.0
            self._log({
                "event": "post_challenge_guard_cleared",
                "action_kind": kind, "scene": guard_scene,
            })
        try:
            steps = self.plan_action(action, scene=scene, observation=observation)
        except _BlockedExecution as exc:
            self._log({"event": "blocked", "action_kind": kind, "reason": exc.reason})
            return ExecutionResult(action_kind=kind, line=a["line"], status=exc.status,
                                   blocked_reason=exc.reason)
        except ExecutorSafetyError as exc:
            self._log({"event": "blocked", "action_kind": kind, "reason": str(exc)})
            return ExecutionResult(action_kind=kind, line=a["line"], status="blocked",
                                   blocked_reason=str(exc), error=str(exc))
        if not steps:
            return ExecutionResult(action_kind=kind, line=a["line"], status="noop")
        planned = [s.as_dict() for s in steps]

        # Check observation-level scene silence / self-turn guard.
        obs = observation if isinstance(observation, dict) else None
        if obs is not None:
            obs_scene = str(obs.get("scene") or "").lower()
            if obs_scene in SILENT_SCENES:
                return ExecutionResult(action_kind=kind, line=a["line"], status="blocked",
                                       blocked_reason=f"silent_scene:{obs_scene}", planned_steps=planned)
        if self.dry_run:
            return ExecutionResult(action_kind=kind, line=a["line"], status="dry_run",
                                   planned_steps=planned)
        if not self.cfg.allow_taps:
            return ExecutionResult(action_kind=kind, line=a["line"], status="blocked",
                                   blocked_reason="taps_disabled", planned_steps=planned)

        sig = self._action_signature(a)
        now = self.clock()
        standalone_color = bool(
            kind == "C" and (
                str(scene or "").lower() == "color_select"
                or (obs is not None and str(obs.get("scene") or "").lower() == "color_select")
            )
        )
        if standalone_color:
            # Short same-wheel cooldown: after one colour tap the wheel can
            # remain visible for 1-2 more capture frames while fading out.
            # Re-tapping there lands on the table and can mis-click; block
            # duplicates for ~800ms while still allowing a genuinely new
            # wheel after the cooldown expires.
            since_color = (now - self._last_color_tap_time) * 1000.0
            if since_color < float(self.cfg.standalone_color_cooldown_ms):
                self._log({"event": "blocked", "action_kind": kind,
                           "reason": "standalone_color_cooldown",
                           "since_color_ms": round(since_color, 1)})
                return ExecutionResult(action_kind=kind, line=a["line"],
                                       status="blocked",
                                       blocked_reason="standalone_color_cooldown",
                                       planned_steps=planned)
            # Independent main-loop C takeover: even if an inline PC/UPC poll
            # timed out and left turn-lock/cooldown active, a later confirmed
            # color_select frame must immediately tap the colour button.
            self._awaiting_change = False
            self._suspended = False
            self._retry_count = 0
            self._locked_action_sig = None
            self._start_obs = None
        # Cooldown always applies after a real tap sequence (except standalone C takeover).
        if now < self._cooldown_until and not standalone_color:
            return ExecutionResult(action_kind=kind, line=a["line"], status="blocked",
                                   blocked_reason="post_action_cooldown", planned_steps=planned)
        retry = False
        if self._awaiting_change and not standalone_color:
            # Visible change above would have cleared it; still locked.
            if self._suspended:
                return ExecutionResult(action_kind=kind, line=a["line"], status="blocked",
                                       blocked_reason="turn_suspended", planned_steps=planned,
                                       retry_count=self._retry_count)
            elapsed = now - self._last_action_time
            if sig != self._locked_action_sig:
                return ExecutionResult(action_kind=kind, line=a["line"], status="blocked",
                                       blocked_reason="turn_locked_waiting_state_change",
                                       planned_steps=planned)
            if elapsed * 1000.0 < self.cfg.stuck_retry_after_ms:
                return ExecutionResult(action_kind=kind, line=a["line"], status="blocked",
                                       blocked_reason="awaiting_visible_state_change",
                                       planned_steps=planned)
            if self._retry_count < int(self.cfg.max_safe_retries):
                retry = True
                self._retry_count += 1
                self._log({"event": "retry", "action_kind": kind, "retry_count": self._retry_count})
            else:
                self._suspended = True
                self._log({"event": "suspend", "action_kind": kind, "reason": "stuck_after_retry"})
                return ExecutionResult(action_kind=kind, line=a["line"], status="blocked",
                                       blocked_reason="turn_suspended_after_retry",
                                       planned_steps=planned, retry_count=self._retry_count)

        if self._fused:
            return ExecutionResult(action_kind=kind, line=a["line"], status="fused",
                                   blocked_reason="rate_limit_fused", planned_steps=planned)
        # Optional interactive confirmation (supervised mode) happens after all
        # guards pass and before any tap is sent.
        if confirm_fn is not None:
            plan_text = self.format_plan_text(steps)
            try:
                approved = bool(confirm_fn(a, steps, plan_text))
            except _BlockedExecution as exc:
                self._log({"event": "confirm_aborted", "action_kind": kind, "reason": exc.reason})
                return ExecutionResult(action_kind=kind, line=a["line"], status=exc.status,
                                       blocked_reason=exc.reason, planned_steps=planned,
                                       retry=retry, retry_count=self._retry_count)
            if not approved:
                self._log({"event": "confirm_declined", "action_kind": kind})
                return ExecutionResult(action_kind=kind, line=a["line"], status="declined",
                                       blocked_reason="human_declined", planned_steps=planned,
                                       retry=retry, retry_count=self._retry_count)
        # Snapshot observation at action start (for visible-change unlock check).
        start_obs = self._start_obs_snapshot(obs, a["scene"])
        # Retry path must keep original retry count; fresh action resets to 0.
        if not retry:
            self._retry_count = 0
        taps: list[dict] = []
        status = "ok"
        blocked_reason = ""
        error = ""
        color_select_retries = 0
        color_select_skipped_on_win = False
        win_skip_reason = ""
        try:
            for i, step in enumerate(steps):
                if step.delay_before_ms > 0:
                    self.sleep(step.delay_before_ms / 1000.0)
                popup_was_cube = False
                popup_detected = False
                if step.wait_for_popup:
                    win_ctx, win_ctx_reason = self._wild_win_context(
                        kind, a, action, start_obs, obs
                    )
                    popup_ok = self._poll_for_popup(
                        step.wait_for_popup, step.popup_timeout_ms,
                        win_context=win_ctx, win_reason=win_ctx_reason,
                    )
                    if not popup_ok:
                        status = "timeout"
                        blocked_reason = f"popup_timeout:{step.wait_for_popup}"
                        self._log({"event": "popup_timeout", "action_kind": kind,
                                   "popup": step.wait_for_popup,
                                   "timeout_ms": step.popup_timeout_ms})
                        break
                    if self._last_popup_skipped_on_win:
                        color_select_skipped_on_win = True
                        win_skip_reason = self._last_popup_win_skip_reason
                        info = self._last_popup_probe_info or {}
                        self._log({"event": "color_select_skipped_on_win",
                                   "action_kind": kind,
                                   "reason": win_skip_reason,
                                   "scene": info.get("scene", "")})
                        continue
                    popup_detected = True
                    popup_was_cube = bool(self._last_popup_was_cube)
                is_color_step = step.role in COLOR_BUTTONS.values()
                color_role = step.role.rsplit("_", 1)[-1]
                base_step = step
                actual_step = step
                if (step.wait_for_popup == "color_select" and is_color_step):
                    # Let the colour wheel / 3D cube unfurl before tapping.
                    settle_ms = max(0.0, float(self.cfg.color_select_settle_ms))
                    if settle_ms > 0:
                        if self.stop_fn is not None and self.stop_fn():
                            raise _BlockedExecution("stopped", "stop_requested")
                        self.sleep(settle_ms / 1000.0)
                        if self.stop_fn is not None and self.stop_fn():
                            raise _BlockedExecution("stopped", "stop_requested")
                        self._log({"event": "color_select_settle", "action_kind": kind,
                                   "ms": settle_ms, "cube": popup_was_cube})
                    actual_step = self._color_step_for_layout(
                        base_step, color_role=color_role, cube=popup_was_cube
                    )
                rec = self._send_tap(actual_step, a, frame_idx=frame_idx)
                taps.append(rec)

                # Closed-loop colour verification + at most one supplemental
                # tap when the selector is still visible after the wait.
                if (popup_detected and step.wait_for_popup == "color_select"
                        and is_color_step and self._has_popup_probe()
                        and color_select_retries == 0):
                    verify_ms = max(0.0, float(self.cfg.color_select_verify_ms))
                    if verify_ms > 0:
                        self.sleep(verify_ms / 1000.0)
                    if self.stop_fn is not None and self.stop_fn():
                        raise _BlockedExecution("stopped", "stop_requested")
                    still_open, verify_cube = self._probe_popup_state("color_select")
                    if still_open:
                        retry_cube = bool(popup_was_cube or verify_cube)
                        retry_step = self._color_step_for_layout(
                            base_step, color_role=color_role, cube=retry_cube
                        )
                        self._log({
                            "event": "color_select_verify", "action_kind": kind,
                            "still_open": True, "cube": retry_cube,
                            "verify_ms": verify_ms,
                        })
                        rec2 = self._send_tap(retry_step, a, frame_idx=frame_idx)
                        taps.append(rec2)
                        color_select_retries = 1
                        self._log({
                            "event": "color_select_retry", "action_kind": kind,
                            "role": retry_step.role,
                            "x_px": retry_step.x_px, "y_px": retry_step.y_px,
                            "cube": retry_cube,
                        })
                    else:
                        self._log({
                            "event": "color_select_verify", "action_kind": kind,
                            "still_open": False, "cube": popup_was_cube,
                            "verify_ms": verify_ms,
                        })
        except _BlockedExecution as exc:
            status = exc.status
            blocked_reason = exc.reason
        except ExecutorSafetyError as exc:
            status = "blocked"
            blocked_reason = str(exc)
            error = str(exc)

        if taps or (kind in HAND_KINDS and status == "timeout"):
            self._awaiting_change = True
            self._locked_action_sig = sig
            self._start_obs = start_obs
            self._last_action_time = self.clock()
            self._cooldown_until = self._last_action_time + self.cfg.post_action_cooldown_ms / 1000.0
        if kind == "CHALLENGE_CALL" and any(t.get("actual") for t in taps):
            now_arm = self.clock()
            self._post_challenge_armed_at = now_arm
            self._post_challenge_until = now_arm + float(self.cfg.post_challenge_guard_ms) / 1000.0
            self._log({
                "event": "post_challenge_guard_armed",
                "action_kind": kind,
                "guard_ms": float(self.cfg.post_challenge_guard_ms),
                "until_mono": self._post_challenge_until,
            })
        return ExecutionResult(
            action_kind=kind, line=a["line"], status=status,
            blocked_reason=blocked_reason, planned_steps=planned, taps=taps,
            retry=retry, retry_count=self._retry_count,
            color_select_retry_count=color_select_retries, error=error,
            color_select_skipped_on_win=color_select_skipped_on_win,
            win_skip_reason=win_skip_reason,
        )
