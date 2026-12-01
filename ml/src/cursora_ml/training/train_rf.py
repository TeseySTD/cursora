"""Train the random forest the API scores sessions with and save it to ``ml/models/rf.joblib``.

Humans are CaptchaSolve30k sessions, bots come from the generator. Both are converted to widget
signals (:mod:`cursora_ml.training.signals`) and featurised with
``cursora_features.extract_features``, the function the API calls, so training and serving
compute the same features (docs/mvp-decisions.md, D12 and T12).

The saved object is a plain ``sklearn.ensemble.RandomForestClassifier`` fitted on a DataFrame
with the columns of ``FEATURE_NAMES``, so its ``feature_names_in_`` states the input contract and
loading it needs only scikit-learn. ``predict_proba(X)[:, 1]`` is the bot probability.

From the repo root:

  uv run --package cursora-ml python -m cursora_ml.training.train_rf \\
      --humans-dir ml/data/captchasolve30k --max-humans 5000 --seed 42
"""

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import numpy.typing as npt
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import average_precision_score, roc_auc_score

from cursora_features import FEATURE_NAMES, extract_features
from cursora_ml.evaluation.data import (
    HUMAN_TICK_HZ,
    LEGACY_BOT_TICK_HZ,
    Record,
    generate_bots,
    read_jsonl,
)
from cursora_ml.training.signals import record_to_signals


@dataclass
class Dataset:
    X: pd.DataFrame
    y: npt.NDArray[np.int_]  # 1 = bot, 0 = human


def featurize(humans: Sequence[Record], bots: Sequence[Record]) -> Dataset:
    rows: list[dict[str, float]] = []
    labels: list[int] = []
    for records, label, default_hz in ((humans, 0, HUMAN_TICK_HZ), (bots, 1, LEGACY_BOT_TICK_HZ)):
        for record in records:
            signals = record_to_signals(record, tick_hz=record.get("tickHz", default_hz))
            rows.append(extract_features({"signals": signals, "request": {}}))
            labels.append(label)
    X = pd.DataFrame(rows, columns=list(FEATURE_NAMES), dtype=np.float64)
    return Dataset(X=X, y=np.asarray(labels, dtype=np.int_))


def load_split(split: str, args: argparse.Namespace, *, bot_seed: int) -> Dataset:
    humans = list(
        read_jsonl(Path(args.humans_dir) / f"{split}.jsonl", args.max_humans, seed=bot_seed)
    )
    return featurize(humans, generate_bots(args.bots_per_split, bot_seed))


def train(data: Dataset, seed: int) -> RandomForestClassifier:
    # The same hyperparameters as the evaluation suite's RForest.
    model = RandomForestClassifier(
        n_estimators=300,
        min_samples_leaf=5,
        class_weight="balanced",
        random_state=seed,
        n_jobs=-1,
    )
    model.fit(data.X, data.y)
    return model


def report(model: RandomForestClassifier, data: Dataset) -> dict[str, Any]:
    """Validation metrics: a sanity check, not the release evaluation (that is ``evaluate``)."""
    p = model.predict_proba(data.X)[:, 1]
    humans, bots = p[data.y == 0], p[data.y == 1]
    return {
        "n_humans": len(humans),
        "n_bots": len(bots),
        "roc_auc": float(roc_auc_score(data.y, p)),
        "pr_auc": float(average_precision_score(data.y, p)),
        # Strict, like the model contract (probability > threshold means bot-like).
        "recall@0.5": float(np.mean(bots > 0.5)),
        "fpr@0.5": float(np.mean(humans > 0.5)),
        "importances": dict(
            zip(FEATURE_NAMES, map(float, model.feature_importances_), strict=True)
        ),
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--humans-dir", default="ml/data/captchasolve30k")
    p.add_argument("--max-humans", type=int, default=None, help="per split, for quick runs")
    p.add_argument("--bots-per-split", type=int, default=1000)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--model-path", default="ml/models/rf.joblib")
    return p


def main(argv: Sequence[str] | None = None) -> dict[str, Any]:
    args = build_parser().parse_args(argv)
    # The evaluation suite's seeds per split, so the bots never overlap between splits (DR-4).
    model = train(load_split("train", args, bot_seed=args.seed * 10), args.seed)
    metrics = report(model, load_split("validation", args, bot_seed=args.seed * 10 + 1))

    path = Path(args.model_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, path)

    print(f"saved {path}")
    for name, value in metrics.items():
        if name != "importances":
            print(
                f"  {name:<12} {value:.4f}" if isinstance(value, float) else f"  {name:<12} {value}"
            )
    print("  importances:")
    for name, value in sorted(metrics["importances"].items(), key=lambda kv: -kv[1]):
        print(f"    {name:<18} {value:.4f}")
    return metrics


if __name__ == "__main__":
    main()
