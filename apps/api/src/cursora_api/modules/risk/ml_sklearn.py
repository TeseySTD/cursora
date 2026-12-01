"""The random forest of ``ml/models/rf.joblib`` behind the ``MlScorer`` port (D12, T12).

The model is loaded once at startup. Whatever is wrong with it (no file, unreadable, a different
scikit-learn, other feature names) the API goes on with rules only: ``NullScorer``.
"""

import json
import logging
import math
import warnings
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import sklearn

from cursora_features import FEATURE_NAMES, FeatureVector

logger = logging.getLogger(__name__)


class NullScorer:
    """No model: no opinion, the rules decide alone."""

    model_version: str | None = None

    def score(self, features: FeatureVector) -> float | None:
        return None


class SklearnScorer:
    def __init__(self, model: Any, *, feature_names: tuple[str, ...], version: str) -> None:
        self._model = model
        self._feature_names = feature_names
        self._version = version
        self._failure_logged = False

    @property
    def model_version(self) -> str | None:
        return self._version

    def score(self, features: FeatureVector) -> float | None:
        try:
            row = np.array([[features[name] for name in self._feature_names]], dtype=np.float64)
            with warnings.catch_warnings():
                # The model was fitted on named columns; the order is already FEATURE_NAMES.
                warnings.filterwarnings("ignore", message="X does not have valid feature names")
                probability = float(self._model.predict_proba(row)[0][1])
        except Exception:
            # Once: a model that fails on every request must not flood the log.
            if not self._failure_logged:
                self._failure_logged = True
                logger.warning("ML scoring failed, using rules only", exc_info=True)
            return None
        return probability if math.isfinite(probability) and 0.0 <= probability <= 1.0 else None


def load_scorer(model_path: str | Path) -> SklearnScorer | NullScorer:
    """Load ``rf.joblib`` and the ``rf.json`` next to it; a ``NullScorer`` if either is unusable.

    ``joblib.load`` unpickles, so the file must be one the team trained and committed, never
    user input.
    """
    path = Path(model_path)
    meta_path = path.with_suffix(".json")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        trained_with = meta["sklearn_version"]
        if trained_with != sklearn.__version__:
            raise ValueError(
                f"trained with scikit-learn {trained_with}, installed {sklearn.__version__}"
            )
        model = joblib.load(path)
        # n_jobs=-1 from training would start a thread pool for every single-row prediction.
        model.n_jobs = 1
        names = tuple(getattr(model, "feature_names_in_", ()))
        if names != FEATURE_NAMES or tuple(meta["feature_names"]) != FEATURE_NAMES:
            raise ValueError("the model's feature names differ from cursora_features.FEATURE_NAMES")
        version = f"rf@{meta['trained_at']}"
    except FileNotFoundError:
        logger.warning("ML model %s (or its rf.json) not found, using rules only", path)
        return NullScorer()
    except Exception:
        logger.error("ML model %s cannot be used, using rules only", path, exc_info=True)
        return NullScorer()
    logger.info("ML model %s loaded, validation: %s", version, meta.get("validation"))
    return SklearnScorer(model, feature_names=FEATURE_NAMES, version=version)
