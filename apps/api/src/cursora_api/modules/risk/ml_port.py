"""Port for optional ML scoring. Implementations live outside the pure evaluator."""

from typing import Protocol

from cursora_features import FeatureVector


class MlScorer(Protocol):
    """Scores a feature vector with a trained model.

    Contract: ``score`` returns the bot probability in [0, 1], or ``None`` for "no opinion" (no
    model, a model that cannot score this vector, any failure). It never raises: the API must
    decide without ML (NFR-2).
    """

    @property
    def model_version(self) -> str | None:
        """Identifies the loaded model; ``None`` when there is none."""
        ...

    def score(self, features: FeatureVector) -> float | None: ...
