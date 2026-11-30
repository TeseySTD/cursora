"""Binary metrics with stratified bootstrap 95% intervals, threshold choice and calibration."""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from sklearn.metrics import average_precision_score, roc_auc_score

type Floats = npt.NDArray[np.float64]
type Ints = npt.NDArray[np.int_]
type Metric = Callable[[Ints, Floats, float], float]


@dataclass(frozen=True)
class Estimate:
    value: float
    low: float
    high: float

    def fmt(self, digits: int = 3) -> str:
        if np.isnan(self.value):
            return "n/a"
        return f"{self.value:.{digits}f} [{self.low:.{digits}f}, {self.high:.{digits}f}]"


def recall(y: Ints, p: Floats, thr: float) -> float:
    bots = y == 1
    return float((p[bots] > thr).mean()) if bots.any() else float("nan")


def fpr(y: Ints, p: Floats, thr: float) -> float:
    humans = y == 0
    return float((p[humans] > thr).mean()) if humans.any() else float("nan")


def precision(y: Ints, p: Floats, thr: float) -> float:
    flagged = p > thr
    return float((y[flagged] == 1).mean()) if flagged.any() else float("nan")


def pr_auc(y: Ints, p: Floats, _thr: float) -> float:
    return float(average_precision_score(y, p)) if len(set(y.tolist())) == 2 else float("nan")


def roc_auc(y: Ints, p: Floats, _thr: float) -> float:
    return float(roc_auc_score(y, p)) if len(set(y.tolist())) == 2 else float("nan")


def ece(y: Ints, p: Floats, _thr: float = 0.5, bins: int = 10) -> float:
    """Expected calibration error over equal-width probability bins."""
    if len(y) == 0:
        return float("nan")
    edges = np.linspace(0.0, 1.0, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    total = 0.0
    for b in range(bins):
        in_bin = idx == b
        if in_bin.any():
            total += in_bin.mean() * abs(float(p[in_bin].mean()) - float(y[in_bin].mean()))
    return total


METRICS: dict[str, Metric] = {
    "recall": recall,
    "precision": precision,
    "fpr": fpr,
    "pr_auc": pr_auc,
    "roc_auc": roc_auc,
    "ece": ece,
}


def bootstrap(
    metric: Metric, y: Ints, p: Floats, thr: float, *, n: int = 1000, seed: int = 0
) -> Estimate:
    """Point estimate plus a percentile 95% interval, resampling within each class."""
    value = metric(y, p, thr)
    if len(y) == 0:
        return Estimate(float("nan"), float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    groups = [np.flatnonzero(y == c) for c in (0, 1)]
    samples = []
    for _ in range(n):
        idx = np.concatenate([rng.choice(g, size=len(g), replace=True) for g in groups if len(g)])
        samples.append(metric(y[idx], p[idx], thr))
    arr = np.asarray(samples, dtype=np.float64)
    arr = arr[~np.isnan(arr)]
    if len(arr) == 0:
        return Estimate(value, float("nan"), float("nan"))
    return Estimate(value, float(np.percentile(arr, 2.5)), float(np.percentile(arr, 97.5)))


def threshold_for_fpr(p_humans: Floats, target_fpr: float) -> float:
    """Smallest threshold whose human false-positive rate (``p > thr``) is at most the target."""
    if len(p_humans) == 0:
        return 0.5
    return float(np.quantile(p_humans, 1.0 - target_fpr, method="higher"))


def reliability(y: Ints, p: Floats, bins: int = 10) -> list[tuple[float, float, int]]:
    """(mean predicted, observed bot rate, count) per non-empty bin."""
    edges = np.linspace(0.0, 1.0, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    out = []
    for b in range(bins):
        in_bin = idx == b
        if in_bin.any():
            out.append((float(p[in_bin].mean()), float(y[in_bin].mean()), int(in_bin.sum())))
    return out
