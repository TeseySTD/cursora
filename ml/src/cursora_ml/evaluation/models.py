"""Baseline ladder and the served model wrapper (the model contract, see the model card).

Ladder, from trivial to learned (Heuristic Benchmark pattern):
  always_human      every session is human; the floor any model must beat
  rules_only        two fixed, hand-written rules (no training)
  isolation_forest  anomaly detector trained on humans only (no bot labels needed)
  random_forest     classifier trained on humans + synthetic bots
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import joblib
import numpy as np
import numpy.typing as npt
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.linear_model import LogisticRegression

from cursora_features import TRAJECTORY_FEATURES

type Floats = npt.NDArray[np.float64]
type Ints = npt.NDArray[np.int_]

MODEL_CONTRACT_VERSION = "1.0"


class RawModel(Protocol):
    name: str

    def fit(self, X: Floats, y: Ints) -> RawModel: ...

    def raw_score(self, X: Floats) -> Floats: ...


_COL = {name: i for i, name in enumerate(TRAJECTORY_FEATURES)}


class AlwaysHuman:
    name = "always_human"

    def fit(self, X: Floats, y: Ints) -> AlwaysHuman:
        return self

    def raw_score(self, X: Floats) -> Floats:
        return np.zeros(len(X), dtype=np.float64)


class RulesOnly:
    """Bots move at a near-constant speed and never stop. Thresholds fixed a priori, not tuned."""

    name = "rules_only"
    MAX_SPEED_CV = 0.35
    MAX_PAUSE_FRAC = 0.0

    def fit(self, X: Floats, y: Ints) -> RulesOnly:
        return self

    def raw_score(self, X: Floats) -> Floats:
        mean = X[:, _COL["speed_mean"]]
        cv = np.divide(X[:, _COL["speed_std"]], mean, out=np.zeros_like(mean), where=mean > 0)
        constant_speed = cv < self.MAX_SPEED_CV
        never_stops = X[:, _COL["pause_frac"]] <= self.MAX_PAUSE_FRAC
        return (constant_speed.astype(np.float64) + never_stops.astype(np.float64)) / 2


class IForest:
    name = "isolation_forest"

    def __init__(self, seed: int) -> None:
        self.model = IsolationForest(n_estimators=300, random_state=seed)

    def fit(self, X: Floats, y: Ints) -> IForest:
        self.model.fit(X[y == 0])  # humans only: no bot labels are used
        return self

    def raw_score(self, X: Floats) -> Floats:
        return np.asarray(-self.model.score_samples(X), dtype=np.float64)  # higher = more anomalous


class RForest:
    name = "random_forest"

    def __init__(self, seed: int) -> None:
        self.model = RandomForestClassifier(
            n_estimators=300, min_samples_leaf=5, class_weight="balanced", random_state=seed
        )

    def fit(self, X: Floats, y: Ints) -> RForest:
        self.model.fit(X, y)
        return self

    def raw_score(self, X: Floats) -> Floats:
        return np.asarray(self.model.predict_proba(X)[:, 1], dtype=np.float64)

    def importances(self) -> dict[str, float]:
        return dict(
            zip(TRAJECTORY_FEATURES, map(float, self.model.feature_importances_), strict=True)
        )


def ladder(seed: int) -> list[RawModel]:
    return [AlwaysHuman(), RulesOnly(), IForest(seed), RForest(seed)]


@dataclass
class TrajectoryModel:
    """The served model. Contract (model card, CAPTHCA-55):

    input   a feature vector with exactly the names in ``features`` (``trajectory_features``)
    output  bot probability in [0, 1], calibrated on the validation split
    decide  ``probability > threshold`` means bot-like at the default sensitivity (50)
    """

    raw: RawModel
    calibrator: LogisticRegression
    threshold: float
    version: str
    metadata: dict[str, Any] = field(default_factory=dict)
    features: tuple[str, ...] = TRAJECTORY_FEATURES
    contract_version: str = MODEL_CONTRACT_VERSION

    def proba(self, X: Floats) -> Floats:
        raw = self.raw.raw_score(X).reshape(-1, 1)
        p = self.calibrator.predict_proba(raw)[:, 1]
        return np.clip(np.asarray(p, dtype=np.float64), 0.0, 1.0)

    def score(self, features: Mapping[str, float]) -> float:
        """``MlScorer`` port: one feature vector -> bot probability."""
        missing = [name for name in self.features if name not in features]
        if missing:
            raise ValueError(f"missing features: {missing}")
        row = np.asarray([[float(features[name]) for name in self.features]], dtype=np.float64)
        if not np.isfinite(row).all():
            raise ValueError("features must be finite")
        return float(self.proba(row)[0])

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path)

    @staticmethod
    def load(path: Path) -> TrajectoryModel:
        model = joblib.load(path)
        if not isinstance(model, TrajectoryModel):
            raise TypeError(f"{path} is not a TrajectoryModel")
        return model


def calibrate(raw: RawModel, X_val: Floats, y_val: Ints) -> LogisticRegression:
    """Platt scaling on the validation split (strictly monotone: no ties at the threshold)."""
    platt = LogisticRegression()
    platt.fit(raw.raw_score(X_val).reshape(-1, 1), y_val)
    return platt
