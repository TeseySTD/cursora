"""Signal adapter and RF training (CAPTHCA-60).

The fake human splits come from ``conftest.fake_humans_dir``: these tests check the pipeline,
not how good the model is.
"""

from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.ensemble import RandomForestClassifier

from cursora_features import FEATURE_NAMES, extract_features
from cursora_ml.training import train_rf
from cursora_ml.training.signals import MOVE_INTERVAL_MS, record_to_signals


def tick(x: float, y: float, sample: int, *, down: bool = False) -> dict[str, Any]:
    return {"x": x, "y": y, "isDown": down, "sampleIndex": sample}


def pointer_signals(record: dict[str, Any], *, tick_hz: float) -> list[dict[str, Any]]:
    """The adapter's move and click signals, without its page-start marker."""
    return [s for s in record_to_signals(record, tick_hz=tick_hz) if s["type"] != "env"]


def test_the_game_start_stands_in_for_the_page_start() -> None:
    ticks = [tick(0, 0, 0), tick(0, 0, 1), tick(5, 5, 2), tick(9, 5, 3)]

    signals = record_to_signals({"tickInputs": ticks}, tick_hz=10)

    # The widget's env signal marks the page start, so duration_ms runs from it as when serving.
    assert signals[0] == {"type": "env", "t": 0.0, "webdriver": False}
    assert extract_features({"signals": signals, "request": {}})["duration_ms"] == 300.0


def test_repeated_samples_are_one_move_at_the_tick_time() -> None:
    # 240 Hz ticks, a new raw sample every 4 ticks (60 Hz).
    ticks = [tick(10 + s * 10, 20, s) for s in range(4) for _ in range(4)]

    signals = pointer_signals({"tickInputs": ticks}, tick_hz=240)

    # Samples at 0, 16.7, 33.3 and 50 ms; the throttle keeps the first and the last.
    assert [(s["t"], s["x"]) for s in signals] == [(0.0, 10.0), (50.0, 40.0)]
    assert all(s["type"] == "move" and s["pointer"] == "mouse" for s in signals)


def test_moves_are_throttled_like_the_widget() -> None:
    ticks = [tick(float(i), 1.0, i) for i in range(1, 61)]  # 60 Hz, moving every sample

    moves = pointer_signals({"tickInputs": ticks}, tick_hz=60)

    gaps = np.diff([s["t"] for s in moves])
    assert len(moves) == 20
    assert gaps.min() >= MOVE_INTERVAL_MS


def test_samples_before_the_pointer_enters_and_without_movement_are_not_moves() -> None:
    ticks = [tick(0, 0, 0), tick(0, 0, 1), tick(5, 5, 2), tick(5, 5, 3), tick(5, 5, 9)]

    signals = pointer_signals({"tickInputs": ticks}, tick_hz=10)

    assert [(s["type"], s["t"]) for s in signals] == [("move", 200.0)]


def test_release_is_a_click_and_touchscreen_sessions_are_touch() -> None:
    ticks = [tick(5, 5, 0, down=True), tick(6, 5, 1, down=True), tick(6, 5, 2, down=False)]

    signals = pointer_signals({"tickInputs": ticks, "touchscreen": True}, tick_hz=10)

    clicks = [s for s in signals if s["type"] == "click"]
    assert clicks == [
        {"type": "click", "t": 200.0, "x": 6.0, "y": 5.0, "button": 0, "pointer": "touch"}
    ]
    assert {s["pointer"] for s in signals} == {"touch"}


def test_adapted_signals_are_valid_feature_input() -> None:
    bots = train_rf.generate_bots(3, seed=1)

    for bot in bots:
        signals = record_to_signals(bot, tick_hz=bot["tickHz"])
        features = extract_features({"signals": signals, "request": {}})
        assert features["n_moves"] > 5
        assert features["duration_ms"] > 1000
        assert features["webdriver"] == 0.0


@pytest.fixture(scope="module")
def trained(fake_humans_dir: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("models") / "rf.joblib"
    train_rf.main(
        [
            "--humans-dir",
            str(fake_humans_dir),
            "--bots-per-split",
            "60",
            "--seed",
            "1",
            "--model-path",
            str(path),
        ]
    )
    return path


def test_training_saves_a_plain_random_forest_with_the_feature_contract(trained: Path) -> None:
    model = joblib.load(trained)

    assert type(model) is RandomForestClassifier
    assert tuple(model.feature_names_in_) == FEATURE_NAMES
    assert list(model.classes_) == [0, 1]


def test_saved_model_scores_extract_features_output(trained: Path) -> None:
    model = joblib.load(trained)
    bot = train_rf.generate_bots(1, seed=99)[0]
    features = extract_features(
        {"signals": record_to_signals(bot, tick_hz=bot["tickHz"]), "request": {}}
    )

    [p] = model.predict_proba(pd.DataFrame([features], columns=list(FEATURE_NAMES)))[:, 1]

    assert 0.0 <= p <= 1.0


def test_validation_metrics_are_reported(fake_humans_dir: Path, tmp_path: Path) -> None:
    metrics = train_rf.main(
        ["--humans-dir", str(fake_humans_dir), "--bots-per-split", "30", "--seed", "2",
         "--model-path", str(tmp_path / "rf.joblib")]
    )  # fmt: skip

    assert metrics["n_humans"] == 60
    assert metrics["n_bots"] == 30
    assert 0.0 <= metrics["roc_auc"] <= 1.0
    assert set(metrics["importances"]) == set(FEATURE_NAMES)
