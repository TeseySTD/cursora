"""Pipeline tests for trajectory features. Test-case ids (TC-PIPE-*) are listed in the RTM."""

import math

import pytest

from cursora_features import TRAJECTORY_FEATURES, trajectory_features


def _arc(hz: float, seconds: float, *, with_sample_index: bool = False) -> list[dict[str, float]]:
    """A smooth curved path sampled at ``hz`` (same geometry and timing for any rate)."""
    n = int(seconds * hz) + 1
    ticks = []
    for i in range(n):
        t = i / hz
        tick = {"x": 20 + 120 * t / seconds, "y": 100 + 40 * math.sin(math.pi * t / seconds)}
        if with_sample_index:
            tick["sampleIndex"] = i
        ticks.append(tick)
    return ticks


def test_tc_pipe_01_same_input_gives_same_features() -> None:
    """NFR-6: feature extraction is deterministic."""
    ticks = _arc(240, 2.0)
    assert trajectory_features(ticks, tick_hz=240) == trajectory_features(ticks, tick_hz=240)


def test_tc_pipe_02_feature_names_are_stable() -> None:
    features = trajectory_features(_arc(60, 2.0), tick_hz=60)
    assert features is not None
    assert tuple(features) == TRAJECTORY_FEATURES


def test_tc_pipe_03_sampling_rate_does_not_change_features() -> None:
    """DR-5: the same movement at 60 Hz (bots) and 240 Hz (humans) gives the same features."""
    low = trajectory_features(_arc(60, 2.0), tick_hz=60)
    high = trajectory_features(_arc(240, 2.0, with_sample_index=True), tick_hz=240)
    assert low is not None and high is not None
    for name in ("speed_mean", "speed_max", "pause_frac"):
        assert high[name] == pytest.approx(low[name], rel=0.02, abs=1e-6)


def test_tc_pipe_04_repeated_raw_samples_are_not_pauses() -> None:
    """A 240 Hz tick repeating the previous raw sample is not a stop of the hand."""
    ticks = []
    for i in range(481):  # 2 s; every raw sample is held for 4 ticks (60 Hz input at 240 Hz)
        sample = i // 4
        ticks.append({"x": 20 + sample, "y": 100, "sampleIndex": sample})
    features = trajectory_features(ticks, tick_hz=240)
    assert features is not None
    assert features["pause_frac"] == 0


def test_tc_pipe_05_a_real_hold_is_a_pause() -> None:
    ticks = [{"x": 50 + min(i, 15), "y": 50} for i in range(61)]  # moves 0.25 s, then holds
    features = trajectory_features(ticks, tick_hz=60)
    assert features is not None
    assert features["pause_frac"] == pytest.approx(0.5, abs=0.05)


@pytest.mark.parametrize(
    "ticks",
    [
        pytest.param([], id="empty"),
        pytest.param([{"x": 0, "y": 0}] * 600, id="never-moves"),
        pytest.param(_arc(60, 0.3), id="shorter-than-window"),
    ],
)
def test_tc_pipe_06_unusable_sessions_are_excluded(ticks: list[dict[str, float]]) -> None:
    """DR-6: no features for a session that never moves or is shorter than the window."""
    assert trajectory_features(ticks, tick_hz=60) is None


def test_tc_pipe_07_invalid_rate_is_rejected() -> None:
    with pytest.raises(ValueError):
        trajectory_features(_arc(60, 2.0), tick_hz=0)
