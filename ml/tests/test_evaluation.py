"""Evaluation and model-contract tests (TC-MOD-*, TC-CON-*).

The fake human splits come from ``conftest.fake_humans_dir``: these tests check that the
evaluation machinery is correct, not how good the model is.
"""

import csv
import time
from pathlib import Path

import numpy as np
import pytest

from cursora_features import TRAJECTORY_FEATURES
from cursora_ml.evaluation import evaluate
from cursora_ml.evaluation.metrics import bootstrap, ece, fpr, recall, threshold_for_fpr
from cursora_ml.evaluation.models import TrajectoryModel


def test_tc_mod_01_bootstrap_interval_contains_the_estimate() -> None:
    rng = np.random.default_rng(0)
    y = np.array([0] * 200 + [1] * 100)
    p = np.clip(y * 0.6 + rng.normal(0.2, 0.2, len(y)), 0, 1)
    est = bootstrap(recall, y, p, 0.5, n=300)
    assert est.low <= est.value <= est.high
    assert est.high - est.low > 0


def test_tc_mod_02_threshold_respects_the_target_fpr() -> None:
    p_humans = np.linspace(0, 1, 1001)
    thr = threshold_for_fpr(p_humans, 0.05)
    assert fpr(np.zeros(1001, dtype=np.int_), p_humans, thr) <= 0.05


def test_tc_mod_03_ece_is_zero_for_perfect_calibration() -> None:
    y = np.array([0, 0, 1, 1])
    assert ece(y, y.astype(np.float64)) == pytest.approx(0.0)


@pytest.fixture(scope="module")
def run(fake_humans_dir: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[dict, Path]:
    root = tmp_path_factory.mktemp("eval")
    args = [
        "--humans-dir", str(fake_humans_dir), "--bots-per-split", "120", "--bootstrap", "50",
        "--out-dir", str(root / "exp"), "--model-path", str(root / "model.joblib"),
    ]  # fmt: skip
    return evaluate.main(args), root


def test_tc_mod_04_ladder_has_all_baselines(run: tuple[dict, Path]) -> None:
    result, _ = run
    assert list(result["results"]) == [
        "always_human", "rules_only", "isolation_forest", "random_forest",
    ]  # fmt: skip


def test_tc_mod_05_experiment_log_gets_one_row_per_model(run: tuple[dict, Path]) -> None:
    _, root = run
    with (root / "exp" / "log.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert [r["model"] for r in rows][-4:] == [
        "always_human", "rules_only", "isolation_forest", "random_forest",
    ]  # fmt: skip
    assert all(r["git_commit"] and r["seed"] == "42" for r in rows)


def test_tc_mod_06_same_seed_same_metrics(
    run: tuple[dict, Path], fake_humans_dir: Path, tmp_path: Path
) -> None:
    """NFR-5: rerunning with the same data, code and seed gives identical metrics."""
    result, _ = run
    again = evaluate.main([
        "--humans-dir", str(fake_humans_dir), "--bots-per-split", "120", "--bootstrap", "50",
        "--out-dir", str(tmp_path), "--model-path", str(tmp_path / "m.joblib"),
    ])  # fmt: skip
    for name, res in result["results"].items():
        for metric, est in res["metrics"].items():
            other = again["results"][name]["metrics"][metric]
            assert est.value == pytest.approx(other.value, nan_ok=True), (name, metric)


def test_tc_con_01_score_is_a_probability(run: tuple[dict, Path]) -> None:
    """Model contract: output in [0, 1] for any valid feature vector."""
    _, root = run
    model = TrajectoryModel.load(root / "model.joblib")
    rng = np.random.default_rng(1)
    for _ in range(50):
        features = dict(zip(TRAJECTORY_FEATURES, rng.uniform(0, 500, 5).tolist(), strict=True))
        features["pause_frac"] = float(rng.uniform(0, 1))
        assert 0.0 <= model.score(features) <= 1.0


def test_tc_con_02_missing_or_invalid_features_are_rejected(run: tuple[dict, Path]) -> None:
    _, root = run
    model = TrajectoryModel.load(root / "model.joblib")
    with pytest.raises(ValueError):
        model.score({"speed_mean": 1.0})
    with pytest.raises(ValueError):
        model.score(dict.fromkeys(TRAJECTORY_FEATURES, float("nan")))


def test_tc_con_03_model_carries_version_and_contract(run: tuple[dict, Path]) -> None:
    _, root = run
    model = TrajectoryModel.load(root / "model.joblib")
    assert model.version and model.contract_version == "1.0"
    assert model.features == TRAJECTORY_FEATURES
    assert 0.0 <= model.threshold <= 1.0
    assert model.metadata["data_revision"]


def test_tc_con_04_score_latency_p95(run: tuple[dict, Path]) -> None:
    """NFR-1: p95 of one score call ≤ 20 ms."""
    _, root = run
    model = TrajectoryModel.load(root / "model.joblib")
    features = dict.fromkeys(TRAJECTORY_FEATURES, 0.5)
    # Best of three rounds: a shared CI runner can stall one round, not all of them.
    p95s = []
    for _ in range(3):
        timings = []
        for _ in range(200):
            t0 = time.perf_counter()
            model.score(features)
            timings.append((time.perf_counter() - t0) * 1000)
        p95s.append(float(np.percentile(timings, 95)))
    assert min(p95s) <= 20.0
