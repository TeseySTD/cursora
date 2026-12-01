"""The committed model stays small and describes itself (docs/mvp-decisions.md, D12)."""

import json
from pathlib import Path

from cursora_features import FEATURE_NAMES

MODELS = Path(__file__).resolve().parents[1] / "models"
MAX_BYTES = 10 * 1024 * 1024


def test_the_committed_model_is_under_10_mb() -> None:
    size = (MODELS / "rf.joblib").stat().st_size

    assert size < MAX_BYTES, f"rf.joblib is {size / 1e6:.1f} MB: shrink it, it lives in git"


def test_the_sidecar_matches_the_feature_contract() -> None:
    meta = json.loads((MODELS / "rf.json").read_text(encoding="utf-8"))

    assert meta["feature_names"] == list(FEATURE_NAMES)
    assert set(meta["validation"]) == {"roc_auc", "pr_auc", "recall_at_0_5", "fpr_at_0_5"}
