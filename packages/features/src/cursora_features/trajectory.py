"""Pointer trajectory -> behavioural feature vector.

One function used by the notebooks, the evaluation script and (later) the API, so training and
serving compute features the same way (Transform pattern, CAPTHCA-50).

Input is a list of ticks ``{"x", "y", ...}`` sampled at a fixed rate ``tick_hz``, on the
200x200 logical grid of CaptchaSolve30k. Human sessions and generator bots are 240 Hz ticks
that may repeat the same raw sample on consecutive ticks (``sampleIndex``); older bot files
without ``sampleIndex`` are 60 Hz, one sample per tick.
Both are reduced to their distinct samples and resampled to one common rate before any feature
is computed (DR-5), so the sampling rate itself cannot tell humans and bots apart.
"""

import itertools
import math
from collections.abc import Mapping, Sequence
from typing import Any

from cursora_features.extract import FeatureVector

TRAJECTORY_FEATURES = ("speed_mean", "speed_std", "speed_max", "accel_mean", "pause_frac")
"""Names of the features :func:`trajectory_features` returns, in a stable order."""

WINDOW_S = 0.5
"""Length of the observation window, starting at the first movement (seconds)."""

RESAMPLE_HZ = 60
"""Common rate every trajectory is resampled to before computing features."""

PAUSE_EPS = 0.05
"""A resampled step shorter than this (grid units) counts as a pause."""

type Tick = Mapping[str, Any]
type Sample = tuple[float, float, float]  # (t seconds, x, y)


def _distinct_samples(ticks: Sequence[Tick], tick_hz: float) -> list[Sample]:
    """Keep the first tick of each raw sample; a tick without ``sampleIndex`` is its own sample."""
    out: list[Sample] = []
    last_index: object = object()
    for i, tick in enumerate(ticks):
        index = tick.get("sampleIndex", i)
        if index == last_index:
            continue
        last_index = index
        out.append((i / tick_hz, float(tick["x"]), float(tick["y"])))
    return out


def _first_movement(samples: Sequence[Sample]) -> int | None:
    """Index of the first sample with a non-zero position (the pointer entered the game)."""
    return next((i for i, (_, x, y) in enumerate(samples) if x or y), None)


def _resample(
    samples: Sequence[Sample], start: float, hz: float, n: int
) -> list[tuple[float, float]]:
    """Linear interpolation of the trajectory at ``n`` points spaced ``1/hz`` apart."""
    out: list[tuple[float, float]] = []
    j = 0
    for k in range(n):
        t = start + k / hz
        while j + 1 < len(samples) and samples[j + 1][0] <= t:
            j += 1
        t0, x0, y0 = samples[j]
        if j + 1 < len(samples):
            t1, x1, y1 = samples[j + 1]
            w = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
            out.append((x0 + (x1 - x0) * w, y0 + (y1 - y0) * w))
        else:
            out.append((x0, y0))
    return out


def trajectory_features(
    ticks: Sequence[Tick],
    *,
    tick_hz: float,
    window_s: float = WINDOW_S,
    resample_hz: float = RESAMPLE_HZ,
) -> FeatureVector | None:
    """Features over a fixed window that starts at the first movement.

    Returns ``None`` when the pointer never moves or the session is shorter than the window
    (DR-6: the caller counts these exclusions). The result is deterministic (NFR-6).
    """
    if tick_hz <= 0 or window_s <= 0 or resample_hz <= 0:
        raise ValueError("tick_hz, window_s and resample_hz must be positive")
    samples = _distinct_samples(ticks, tick_hz)
    first = _first_movement(samples)
    if first is None:
        return None
    samples = samples[first:]
    start = samples[0][0]
    session_end = (len(ticks) - 1) / tick_hz
    if session_end - start < window_s:
        return None

    n = round(window_s * resample_hz) + 1
    points = _resample(samples, start, resample_hz, n)
    dt = 1.0 / resample_hz
    dist = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in itertools.pairwise(points)]
    speed = [d / dt for d in dist]
    accel = [abs(b - a) / dt for a, b in itertools.pairwise(speed)]

    mean = sum(speed) / len(speed)
    std = math.sqrt(sum((s - mean) ** 2 for s in speed) / len(speed))
    return {
        "speed_mean": mean,
        "speed_std": std,
        "speed_max": max(speed),
        "accel_mean": sum(accel) / len(accel),
        "pause_frac": sum(d < PAUSE_EPS for d in dist) / len(dist),
    }
