import math
from typing import Any

import pytest

import cursora_features
from cursora_features import FEATURE_NAMES, extract_features


def move(t: float, x: float, y: float) -> dict[str, Any]:
    return {"type": "move", "t": t, "x": x, "y": y, "pointer": "mouse"}


def click(t: float, x: float = 0.0, y: float = 0.0) -> dict[str, Any]:
    return {"type": "click", "t": t, "x": x, "y": y, "button": 0, "pointer": "mouse"}


def env(t: float, *, webdriver: bool) -> dict[str, Any]:
    return {
        "type": "env",
        "t": t,
        "viewport": {"width": 1280, "height": 720},
        "devicePixelRatio": 1.0,
        "maxTouchPoints": 0,
        "webdriver": webdriver,
        "cookieEnabled": True,
    }


def features(*signals: dict[str, Any]) -> dict[str, float]:
    return extract_features({"signals": list(signals), "request": {}})


def test_public_api_is_exported() -> None:
    assert cursora_features.__all__ == [
        "FEATURE_NAMES",
        "TRAJECTORY_FEATURES",
        "FeatureVector",
        "extract_features",
        "trajectory_features",
    ]


def test_feature_names_follow_the_mvp_column_order() -> None:
    assert FEATURE_NAMES == (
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


@pytest.mark.parametrize("payload", [{}, {"signals": []}, {"signals": None, "request": {}}])
def test_no_signals_give_all_zero_features(payload: dict[str, Any]) -> None:
    result = extract_features(payload)
    assert list(result) == list(FEATURE_NAMES)
    assert all(value == 0.0 for value in result.values())


def test_counts_and_duration_span_all_signals() -> None:
    result = features(env(5, webdriver=False), move(10, 0, 0), click(30), move(1205, 1, 0))
    assert result["n_moves"] == 2
    assert result["n_clicks"] == 1
    assert result["duration_ms"] == 1200


def test_signals_are_ordered_by_time() -> None:
    assert features(move(20, 10, 0), move(0, 0, 0), move(10, 5, 0)) == features(
        move(0, 0, 0), move(10, 5, 0), move(20, 10, 0)
    )


def test_constant_speed_straight_line() -> None:
    result = features(*(move(10 * i, 5 * i, 0) for i in range(11)))
    assert result["mean_speed"] == pytest.approx(0.5)
    assert result["max_speed"] == pytest.approx(0.5)
    assert result["speed_cv"] == pytest.approx(0.0)
    assert result["straightness"] == pytest.approx(1.0)
    assert result["direction_changes"] == 0


def test_speed_cv_is_std_over_mean() -> None:
    # Speeds 0.1 and 0.3 px/ms: mean 0.2, population std 0.1.
    result = features(move(0, 0, 0), move(100, 10, 0), move(200, 40, 0))
    assert result["mean_speed"] == pytest.approx(0.2)
    assert result["max_speed"] == pytest.approx(0.3)
    assert result["speed_cv"] == pytest.approx(0.5)


def test_moves_closer_than_the_widget_interval_are_dropped() -> None:
    # A drag sampled on every pointermove is measured like the page collector's 50 ms samples.
    result = features(move(0, 0, 0), move(0, 5, 0), move(20, 7, 0), move(50, 10, 0))
    assert result["n_moves"] == 2
    assert result["mean_speed"] == pytest.approx(0.2)
    assert all(math.isfinite(value) for value in result.values())


def test_straightness_of_a_detour() -> None:
    # 3-4-5 triangle: path 3 + 4 = 7, straight distance 5.
    result = features(move(0, 0, 0), move(100, 3, 0), move(200, 3, 4))
    assert result["straightness"] == pytest.approx(5 / 7)


def test_no_movement_has_zero_straightness() -> None:
    assert features(move(0, 5, 5), move(10, 5, 5))["straightness"] == 0.0


def test_direction_changes_per_100_moves() -> None:
    # A zigzag: every segment turns 90 degrees from the previous one, 3 turns over 5 moves.
    result = features(
        move(0, 0, 0), move(100, 1, 0), move(200, 1, 1), move(300, 2, 1), move(400, 2, 2)
    )
    assert result["direction_changes"] == pytest.approx(100 * 3 / 5)


def test_turns_of_45_degrees_or_less_do_not_count() -> None:
    result = features(move(0, 0, 0), move(100, 1, 0), move(200, 2, 1), move(300, 3, 1))
    assert result["direction_changes"] == 0


def test_pauses_are_gaps_over_200_ms_between_pointer_events() -> None:
    result = features(
        move(0, 0, 0),
        move(200, 1, 0),  # 200 ms: not a pause
        env(350, webdriver=False),  # not a pointer event, so it does not split the gap
        move(500, 2, 0),  # 300 ms
        click(1000),  # 500 ms
    )
    assert result["pause_count"] == 2
    assert result["mean_pause_ms"] == pytest.approx(400.0)


@pytest.mark.parametrize(("flags", "expected"), [((), 0.0), ((False,), 0.0), ((False, True), 1.0)])
def test_webdriver_is_set_by_any_env_signal(flags: tuple[bool, ...], expected: float) -> None:
    result = features(*(env(i, webdriver=flag) for i, flag in enumerate(flags)))
    assert result["webdriver"] == expected


def test_a_frame_measures_speed_in_grid_units() -> None:
    drag = [move(0, 0, 0), move(100, 32, 0), move(200, 32, 16)]
    plain = extract_features({"signals": drag})
    # A 320x160 canvas: its longer side is 200 grid units, so one pixel is 0.625 units.
    framed = extract_features({"signals": drag, "frame": {"width": 320, "height": 160}})

    assert framed["mean_speed"] == pytest.approx(plain["mean_speed"] * 0.625)
    assert framed["max_speed"] == pytest.approx(plain["max_speed"] * 0.625)
    unchanged = set(FEATURE_NAMES) - {"mean_speed", "max_speed"}
    assert {name: framed[name] for name in unchanged} == pytest.approx(
        {name: plain[name] for name in unchanged}
    )


@pytest.mark.parametrize("frame", [None, {}, {"width": 0, "height": 0}])
def test_without_a_usable_frame_speed_stays_in_pixels(frame: dict[str, float] | None) -> None:
    drag = [move(0, 0, 0), move(100, 10, 0)]
    assert extract_features({"signals": drag, "frame": frame})["mean_speed"] == pytest.approx(0.1)
