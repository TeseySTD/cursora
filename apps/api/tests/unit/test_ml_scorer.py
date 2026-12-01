"""SklearnScorer and load_scorer: the committed model, a tiny one, and every way to degrade."""

import json
import logging
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pytest
from sklearn.ensemble import RandomForestClassifier

from cursora_api.core.config import Settings
from cursora_api.main import create_app
from cursora_api.modules.risk.ml_sklearn import NullScorer, SklearnScorer, load_scorer
from cursora_features import FEATURE_NAMES, FeatureVector

REPO = Path(__file__).resolve().parents[4]
COMMITTED = REPO / "ml" / "models" / "rf.joblib"
TRAINED_AT = "2026-12-01T10:00:00Z"
# A drag a person might make: 3 s, moderate uneven speed, some pauses.
SAMPLE: FeatureVector = {
    "duration_ms": 3000.0,
    "n_moves": 180.0,
    "n_clicks": 1.0,
    "mean_speed": 0.05,
    "max_speed": 0.2,
    "speed_cv": 0.9,
    "straightness": 0.8,
    "direction_changes": 12.0,
    "pause_count": 5.0,
    "mean_pause_ms": 260.0,
    "webdriver": 0.0,
}


def _fit(names: tuple[str, ...] = FEATURE_NAMES) -> RandomForestClassifier:
    rng = np.random.default_rng(0)
    X = rng.random((60, len(FEATURE_NAMES)))
    y = np.arange(60) % 2
    model = RandomForestClassifier(n_estimators=5, random_state=0).fit(X, y)
    # Fitted on an array; name the columns as a DataFrame fit would.
    model.feature_names_in_ = np.array(names, dtype=object)
    return model


def _save(directory: Path, model: RandomForestClassifier, **meta_overrides: Any) -> Path:
    import sklearn

    path = directory / "rf.joblib"
    joblib.dump(model, path)
    meta = {
        "sklearn_version": sklearn.__version__,
        "trained_at": TRAINED_AT,
        "feature_names": list(FEATURE_NAMES),
        "validation": {"roc_auc": 0.99},
        **meta_overrides,
    }
    path.with_suffix(".json").write_text(json.dumps(meta), encoding="utf-8")
    return path


def test_a_loaded_model_scores_in_0_to_1(tmp_path: Path) -> None:
    scorer = load_scorer(_save(tmp_path, _fit()))

    assert isinstance(scorer, SklearnScorer)
    score = scorer.score(SAMPLE)
    assert score is not None
    assert 0.0 <= score <= 1.0
    assert scorer.model_version == f"rf@{TRAINED_AT}"


def test_loading_logs_the_version_and_metrics(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        load_scorer(_save(tmp_path, _fit()))

    assert f"rf@{TRAINED_AT}" in caplog.text
    assert "roc_auc" in caplog.text


def test_a_missing_file_is_no_opinion(tmp_path: Path) -> None:
    scorer = load_scorer(tmp_path / "rf.joblib")

    assert isinstance(scorer, NullScorer)
    assert scorer.score(SAMPLE) is None
    assert scorer.model_version is None


def test_a_missing_sidecar_is_no_opinion(tmp_path: Path) -> None:
    path = _save(tmp_path, _fit())
    path.with_suffix(".json").unlink()

    assert isinstance(load_scorer(path), NullScorer)


def test_a_corrupt_model_is_no_opinion(tmp_path: Path) -> None:
    path = _save(tmp_path, _fit())
    path.write_bytes(b"not a pickle")

    assert isinstance(load_scorer(path), NullScorer)


def test_other_feature_names_are_refused(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    renamed = (*FEATURE_NAMES[:-1], "something_else")

    with caplog.at_level(logging.ERROR):
        scorer = load_scorer(_save(tmp_path, _fit(renamed)))

    assert isinstance(scorer, NullScorer)
    assert "feature names" in caplog.text


def test_other_feature_order_is_refused(tmp_path: Path) -> None:
    assert isinstance(load_scorer(_save(tmp_path, _fit(FEATURE_NAMES[::-1]))), NullScorer)


def test_another_sklearn_version_is_refused(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR):
        scorer = load_scorer(_save(tmp_path, _fit(), sklearn_version="0.0.1"))

    assert isinstance(scorer, NullScorer)
    assert "0.0.1" in caplog.text


def test_a_failing_model_gives_no_opinion_and_one_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    scorer = load_scorer(_save(tmp_path, _fit()))
    assert isinstance(scorer, SklearnScorer)
    incomplete = {name: 0.0 for name in FEATURE_NAMES[1:]}

    with caplog.at_level(logging.WARNING):
        assert scorer.score(incomplete) is None
        assert scorer.score(incomplete) is None

    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


def test_a_score_outside_0_to_1_is_no_opinion() -> None:
    class Broken:
        def predict_proba(self, X: Any) -> list[list[float]]:
            return [[0.0, float("nan")]]

    scorer = SklearnScorer(Broken(), feature_names=FEATURE_NAMES, version="x")

    assert scorer.score(SAMPLE) is None


async def test_the_app_loads_the_model_at_startup_and_survives_a_missing_one(
    tmp_path: Path,
) -> None:
    good = create_app(Settings(env="test", ml_model_path=str(_save(tmp_path, _fit()))))
    missing = create_app(Settings(env="test", ml_model_path=str(tmp_path / "none.joblib")))

    async with good.router.lifespan_context(good):
        assert good.state.ml_scorer.model_version == f"rf@{TRAINED_AT}"
    async with missing.router.lifespan_context(missing):
        assert isinstance(missing.state.ml_scorer, NullScorer)
    await good.state.engine.dispose()
    await missing.state.engine.dispose()


def test_the_committed_model_loads_and_scores_a_sample() -> None:
    scorer = load_scorer(COMMITTED)

    assert isinstance(scorer, SklearnScorer), "ml/models/rf.joblib + rf.json must load"
    score = scorer.score(SAMPLE)
    assert score is not None
    assert 0.0 <= score <= 1.0
    assert scorer.model_version is not None
    assert scorer.model_version.startswith("rf@")
