"""Signal -> feature vector extraction."""

import itertools
import math
from collections.abc import Mapping, Sequence
from typing import Any

type FeatureVector = dict[str, float]

FEATURE_NAMES = (
    "duration_ms",
    "n_moves",
    "n_clicks",
    "mean_speed",
    "max_speed",
    "speed_cv",
    "straightness",
    "direction_changes",
    "pause_count",
    "mean_pause_ms",
    "webdriver",
)
"""Names of the features :func:`extract_features` returns. The order is the model's column
order (docs/mvp-decisions.md, section 4), so do not reorder it without retraining."""

MOVE_INTERVAL_MS = 50.0
"""Moves closer in time than this to the last kept one are dropped: the widget's page collector
samples at this interval (``DEFAULT_MOVE_INTERVAL_MS`` in ``apps/widget/src/lib/signals/
collector.ts``), so a denser trace (the route CAPTCHA drag, training data) is measured the same
way. Keep the two in sync."""

PAUSE_MS = 200.0
"""A gap between two consecutive pointer events longer than this counts as a pause (ms)."""

TURN_RAD = math.radians(45)
"""A change of direction sharper than this counts as a turn."""

GRID = 200.0
"""Side of the CaptchaSolve30k logical grid the model is trained on: a pointer drag in a frame
(``payload["frame"]``) is measured in these units, whatever the frame's size in pixels."""


def extract_features(payload: Mapping[str, Any]) -> FeatureVector:
    """Turn raw behavioural signals collected by the widget into a feature vector.

    This is the single source of truth for feature extraction. Both the API
    (online inference in the Risk Engine) and the ML stream (offline training)
    MUST call this function, so that training and serving never drift apart
    (train/serve skew).

    ``payload`` is ``{"signals": [...], "request": {...}}``: ``signals`` are all stored signals
    of the session, flattened from its batches, each as validated by ``SignalBatchIn`` in the
    API's sessions module (``move``, ``click`` and ``env``). ``request`` is accepted for the
    request rules' inputs but no feature uses it yet.

    With ``"frame": {"width", "height"}`` the signals are a drag inside a box of that many
    pixels (the route CAPTCHA canvas), and speeds are in :data:`GRID` units per ms, the units of
    the training data: the longer side of the frame is ``GRID`` units. Without a frame, speeds
    are in pixels per ms. The other features do not depend on the scale.

    Every feature in :data:`FEATURE_NAMES` is present and finite; missing data gives ``0.0``.
    """
    signals = sorted(payload.get("signals") or (), key=lambda s: float(s.get("t", 0.0)))
    moves = _throttled([s for s in signals if s.get("type") == "move"])
    clicks = [s for s in signals if s.get("type") == "click"]
    pointer = sorted([*moves, *clicks], key=lambda s: float(s["t"]))

    features: FeatureVector = {
        "duration_ms": _duration_ms(signals),
        "n_moves": float(len(moves)),
        "n_clicks": float(len(clicks)),
        **_speed_features(moves, _scale(payload.get("frame"))),
        "straightness": _straightness(moves),
        "direction_changes": _direction_changes(moves),
        **_pause_features(pointer),
        "webdriver": float(any(s.get("type") == "env" and s.get("webdriver") for s in signals)),
    }
    return {name: _finite(features[name]) for name in FEATURE_NAMES}


def _finite(value: float) -> float:
    return value if math.isfinite(value) else 0.0


def _throttled(moves: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    kept: list[Mapping[str, Any]] = []
    for move in moves:
        if not kept or float(move["t"]) - float(kept[-1]["t"]) >= MOVE_INTERVAL_MS:
            kept.append(move)
    return kept


def _scale(frame: Mapping[str, Any] | None) -> float:
    """Grid units per pixel of ``frame``; 1 without a usable frame."""
    if not frame:
        return 1.0
    side = max(float(frame.get("width", 0)), float(frame.get("height", 0)))
    return GRID / side if side > 0 else 1.0


def _duration_ms(signals: Sequence[Mapping[str, Any]]) -> float:
    if len(signals) < 2:
        return 0.0
    return float(signals[-1]["t"]) - float(signals[0]["t"])


def _point(signal: Mapping[str, Any]) -> tuple[float, float]:
    return float(signal["x"]), float(signal["y"])


def _speed_features(moves: Sequence[Mapping[str, Any]], scale: float) -> FeatureVector:
    """Speed between consecutive moves in ``scale`` units per pixel per ms; pairs without
    elapsed time are skipped. The coefficient of variation does not depend on the scale."""
    speeds: list[float] = []
    for a, b in itertools.pairwise(moves):
        dt = float(b["t"]) - float(a["t"])
        if dt > 0:
            speeds.append(math.dist(_point(a), _point(b)) * scale / dt)
    if not speeds:
        return {"mean_speed": 0.0, "max_speed": 0.0, "speed_cv": 0.0}
    mean = sum(speeds) / len(speeds)
    std = math.sqrt(sum((s - mean) ** 2 for s in speeds) / len(speeds))
    return {"mean_speed": mean, "max_speed": max(speeds), "speed_cv": std / mean if mean else 0.0}


def _straightness(moves: Sequence[Mapping[str, Any]]) -> float:
    """Straight distance from the first to the last move over the path length."""
    path = sum(math.dist(_point(a), _point(b)) for a, b in itertools.pairwise(moves))
    if path == 0:
        return 0.0
    return math.dist(_point(moves[0]), _point(moves[-1])) / path


def _direction_changes(moves: Sequence[Mapping[str, Any]]) -> float:
    """Turns sharper than :data:`TURN_RAD` per 100 moves; moves in place have no direction."""
    headings = [
        math.atan2(y1 - y0, x1 - x0)
        for (x0, y0), (x1, y1) in itertools.pairwise(map(_point, moves))
        if (x0, y0) != (x1, y1)
    ]
    turns = 0
    for a, b in itertools.pairwise(headings):
        delta = abs(b - a) % (2 * math.pi)
        if min(delta, 2 * math.pi - delta) > TURN_RAD:
            turns += 1
    return 100.0 * turns / len(moves) if moves else 0.0


def _pause_features(pointer: Sequence[Mapping[str, Any]]) -> FeatureVector:
    """Gaps longer than :data:`PAUSE_MS` between consecutive move or click events."""
    gaps = [float(b["t"]) - float(a["t"]) for a, b in itertools.pairwise(pointer)]
    pauses = [gap for gap in gaps if gap > PAUSE_MS]
    return {
        "pause_count": float(len(pauses)),
        "mean_pause_ms": sum(pauses) / len(pauses) if pauses else 0.0,
    }
