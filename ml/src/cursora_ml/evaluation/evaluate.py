"""Train and evaluate the baseline ladder; write a report and append to the experiment log.

Needs the CaptchaSolve30k splits (``train.jsonl``, ``validation.jsonl``, ``test.jsonl``) in
``--humans-dir``; bots come from the generator. From the repo root:

  uv run --package cursora-ml python -m cursora_ml.evaluation.evaluate \\
      --humans-dir ml/data/captchasolve30k --max-humans 5000 --seed 42

Outputs (CAPTHCA-51):
  ml/experiments/log.csv                    one row per run and model
  ml/experiments/reports/<run_id>.md|.json  full report (validation report input)
  ml/models/trajectory_model.joblib         the release candidate (gitignored)
"""

import argparse
import csv
import json
import subprocess
import time
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from cursora_features import TRAJECTORY_FEATURES
from cursora_ml.evaluation.data import Featurized, load_split
from cursora_ml.evaluation.metrics import (
    METRICS,
    Estimate,
    bootstrap,
    ece,
    pr_auc,
    reliability,
    threshold_for_fpr,
)
from cursora_ml.evaluation.models import RForest, TrajectoryModel, calibrate, ladder

DATA_REVISION = "c273c662488def85b4a240e67776a12b4dbc9913"  # pinned in notebooks/playground.py

# Quality thresholds proposed in CAPTHCA-49 (M-1…M-5).
# TODO(team): confirm or change them; they are lab targets, not agreed product requirements.
M1_MIN_RECALL = 0.90
M2_MAX_FPR = 0.05
M3_MAX_SLICE_FPR = 0.08
M4_MAX_ECE = 0.05
NFR1_MAX_P95_MS = 20.0

LOG_FIELDS = [
    "run_id", "date", "git_commit", "data_revision", "seed", "window_s", "n_train", "n_val",
    "n_test", "model", "threshold", "recall", "recall_low", "recall_high", "fpr", "fpr_low",
    "fpr_high", "precision", "pr_auc", "pr_auc_low", "pr_auc_high", "roc_auc", "ece",
]  # fmt: skip


def git_commit() -> str:
    try:
        out = subprocess.run(
            ["git", "describe", "--always", "--dirty"], capture_output=True, text=True, check=True
        )
        return out.stdout.strip()
    except OSError, subprocess.CalledProcessError:
        return "unknown"


def slice_estimates(
    data: Featurized, p: np.ndarray, thr: float, column: list[str], metric: str, seed: int
) -> dict[str, Estimate]:
    out = {}
    values = sorted(set(column))
    for value in values:
        mask = np.asarray([c == value for c in column])
        out[value] = bootstrap(METRICS[metric], data.y[mask], p[mask], thr, seed=seed)
    return out


def evaluate(args: argparse.Namespace) -> dict[str, Any]:
    seed = args.seed
    train, _, _ = load_split("train", args, bot_seed=seed * 10)
    val, _, _ = load_split("validation", args, bot_seed=seed * 10 + 1)
    test, _, _ = load_split("test", args, bot_seed=seed * 10 + 2)

    data_summary = {
        split: {
            "kept": dict(Counter("bot" if v else "human" for v in d.y.tolist())),
            "total": dict(d.total),
            "excluded": dict(d.excluded),
        }
        for split, d in (("train", train), ("validation", val), ("test", test))
    }

    results: dict[str, Any] = {}
    val_pr_auc: dict[str, float] = {}
    served: dict[str, TrajectoryModel] = {}
    for raw in ladder(seed):
        raw.fit(train.X, train.y)
        iso = calibrate(raw, val.X, val.y)
        model = TrajectoryModel(raw=raw, calibrator=iso, threshold=0.5, version="")
        thr = threshold_for_fpr(model.proba(val.X)[val.y == 0], args.target_fpr)
        model.threshold = thr
        p = model.proba(test.X)
        res: dict[str, Any] = {
            "threshold": thr,
            "metrics": {
                name: bootstrap(fn, test.y, p, thr, n=args.bootstrap, seed=seed)
                for name, fn in METRICS.items()
            },
            "fpr_by_input": slice_estimates(test, p, thr, test.input_type, "fpr", seed),
            "fpr_by_game": slice_estimates(
                test,
                p,
                thr,
                [
                    g if i != "bot" else "bot"
                    for g, i in zip(test.game_type, test.input_type, strict=True)
                ],
                "fpr",
                seed,
            ),
            "recall_by_bot_type": slice_estimates(
                test, p, thr, [b or "human" for b in test.bot_type], "recall", seed
            ),
            "reliability": reliability(test.y, p),
        }
        if isinstance(raw, RForest):
            res["ece_uncalibrated"] = ece(test.y, raw.raw_score(test.X))
            res["importances"] = raw.importances()
        results[raw.name] = res
        served[raw.name] = model
        val_pr_auc[raw.name] = pr_auc(val.y, model.proba(val.X), thr)

    learned = ("isolation_forest", "random_forest")
    # Select on validation only: the test split must not influence which model is released.
    best = max(learned, key=lambda n: val_pr_auc[n])
    commit = git_commit()
    model = served[best]
    model.version = f"{best}-{commit}"
    model.metadata = {"data_revision": DATA_REVISION, "seed": seed, "window_s": args.window_s}

    # NFR-1: latency of one MlScorer.score call.
    sample = dict(zip(TRAJECTORY_FEATURES, test.X[0].tolist(), strict=True))
    timings = []
    for _ in range(500):
        t0 = time.perf_counter()
        model.score(sample)
        timings.append((time.perf_counter() - t0) * 1000)
    p95_ms = float(np.percentile(timings, 95))

    p_best = model.proba(test.X)
    errors = error_analysis(test, p_best, model.threshold)

    return {
        "run_id": datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"),
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": commit,
        "data_revision": DATA_REVISION,
        "seed": seed,
        "window_s": args.window_s,
        "target_fpr": args.target_fpr,
        "sizes": {"train": len(train), "validation": len(val), "test": len(test)},
        "data": data_summary,
        "results": results,
        "release_candidate": best,
        "model_version": model.version,
        "latency_p95_ms": p95_ms,
        "errors": errors,
        "checks": checks(results[best], p95_ms, results["rules_only"]["metrics"]["pr_auc"].value),
        "_model": model,
    }


def error_analysis(test: Featurized, p: np.ndarray, thr: float) -> dict[str, Any]:
    flagged = p > thr
    humans, bots = test.y == 0, test.y == 1
    fp, tn, fn = humans & flagged, humans & ~flagged, bots & ~flagged

    def mean_features(mask: np.ndarray) -> dict[str, float]:
        if not mask.any():
            return {}
        return dict(zip(TRAJECTORY_FEATURES, map(float, test.X[mask].mean(axis=0)), strict=True))

    return {
        "false_positives": int(fp.sum()),
        "false_negatives": int(fn.sum()),
        "fp_by_input": dict(Counter(np.asarray(test.input_type)[fp].tolist())),
        "fp_by_game": dict(Counter(np.asarray(test.game_type)[fp].tolist())),
        "fn_by_bot_type": dict(Counter(np.asarray(test.bot_type)[fn].tolist())),
        "mean_features_fp": mean_features(fp),
        "mean_features_tn": mean_features(tn),
        "mean_features_fn": mean_features(fn),
    }


def checks(res: dict[str, Any], p95_ms: float, rules_pr_auc: float) -> dict[str, dict[str, Any]]:
    m = res["metrics"]
    slice_fpr = {k: v for k, v in res["fpr_by_input"].items() if k != "bot"}
    worst_slice = max((v.value for v in slice_fpr.values()), default=float("nan"))
    return {
        "M-1 bot recall ≥ 0.90": {
            "value": m["recall"].value,
            "pass": m["recall"].value >= M1_MIN_RECALL,
        },
        "M-2 human FPR ≤ 0.05": {"value": m["fpr"].value, "pass": m["fpr"].value <= M2_MAX_FPR},
        "M-3 FPR per input ≤ 0.08": {"value": worst_slice, "pass": worst_slice <= M3_MAX_SLICE_FPR},
        "M-4 ECE ≤ 0.05": {"value": m["ece"].value, "pass": m["ece"].value <= M4_MAX_ECE},
        "M-5 PR-AUC > rules_only": {
            "value": m["pr_auc"].value,
            "pass": m["pr_auc"].value > rules_pr_auc,
        },
        "NFR-1 p95 latency ≤ 20 ms": {"value": p95_ms, "pass": p95_ms <= NFR1_MAX_P95_MS},
    }


def to_jsonable(obj: Any) -> Any:
    if isinstance(obj, Estimate):
        return {"value": obj.value, "low": obj.low, "high": obj.high}
    if isinstance(obj, dict):
        return {k: to_jsonable(v) for k, v in obj.items() if not str(k).startswith("_")}
    if isinstance(obj, list | tuple):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, float | int | str | bool) or obj is None:
        return obj
    return str(obj)


def render_markdown(r: dict[str, Any]) -> str:
    lines = [
        f"# Evaluation run {r['run_id']}",
        "",
        f"- commit `{r['git_commit']}`, data revision `{r['data_revision'][:12]}`, "
        f"seed {r['seed']}",
        f"- window {r['window_s']} s, threshold chosen on validation for human FPR "
        f"≤ {r['target_fpr']}",
        f"- sizes (kept sessions): {r['sizes']}",
        "",
        "## Data",
        "",
        "| split | kept | total | excluded (DR-6) |",
        "| --- | --- | --- | --- |",
    ]
    for split, d in r["data"].items():
        lines.append(f"| {split} | {d['kept']} | {d['total']} | {d['excluded']} |")
    lines += [
        "",
        "## Baseline ladder (test split, 95% bootstrap intervals)",
        "",
        "| model | recall | FPR | precision | PR-AUC | ROC-AUC | ECE |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, res in r["results"].items():
        m = res["metrics"]
        lines.append(
            f"| {name} | {m['recall'].fmt()} | {m['fpr'].fmt()} | {m['precision'].fmt()} | "
            f"{m['pr_auc'].fmt()} | {m['roc_auc'].fmt()} | {m['ece'].fmt()} |"
        )
    best = r["release_candidate"]
    res = r["results"][best]
    lines += [
        "",
        f"## Slices — {best}",
        "",
        "| slice | metric | value [95% CI] |",
        "| --- | --- | --- |",
    ]
    for k, v in res["fpr_by_input"].items():
        if k != "bot":
            lines.append(f"| input = {k} | FPR | {v.fmt()} |")
    for k, v in res["fpr_by_game"].items():
        if k != "bot":
            lines.append(f"| game = {k} | FPR | {v.fmt()} |")
    for k, v in res["recall_by_bot_type"].items():
        if k != "human":
            lines.append(f"| bot = {k} | recall | {v.fmt()} |")
    lines += ["", "## Calibration", ""]
    if "ece_uncalibrated" in res:
        lines.append(f"- ECE before calibration: {res['ece_uncalibrated']:.3f}")
    lines.append(f"- ECE after Platt calibration: {res['metrics']['ece'].fmt()}")
    lines += ["", "| mean predicted | observed bot rate | n |", "| --- | --- | --- |"]
    lines += [f"| {a:.3f} | {b:.3f} | {n} |" for a, b, n in res["reliability"]]
    e = r["errors"]
    lines += [
        "",
        "## Error analysis",
        "",
        f"- false positives (humans flagged): {e['false_positives']}, by input {e['fp_by_input']}, "
        f"by game {e['fp_by_game']}",
        f"- false negatives (bots missed): {e['false_negatives']}, "
        f"by bot type {e['fn_by_bot_type']}",
        f"- mean features, flagged humans: {_fmt_feats(e['mean_features_fp'])}",
        f"- mean features, passed humans: {_fmt_feats(e['mean_features_tn'])}",
        f"- mean features, missed bots: {_fmt_feats(e['mean_features_fn'])}",
    ]
    if "importances" in r["results"].get("random_forest", {}):
        imp = r["results"]["random_forest"]["importances"]
        lines.append(f"- random forest importances: {_fmt_feats(imp)}")
    lines += [
        "",
        "## Checks (release candidate)",
        "",
        "| check | value | pass |",
        "| --- | --- | --- |",
    ]
    for name, c in r["checks"].items():
        lines.append(f"| {name} | {c['value']:.3f} | {c['pass']} |")
    lines.append(
        f"\nModel version: `{r['model_version']}`, p95 latency {r['latency_p95_ms']:.3f} ms"
    )
    return "\n".join(lines) + "\n"


def _fmt_feats(feats: dict[str, float]) -> str:
    return ", ".join(f"{k} {v:.3g}" for k, v in feats.items()) or "—"


def append_log(path: Path, r: dict[str, Any]) -> None:
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new:
            w.writeheader()
        for name, res in r["results"].items():
            m = res["metrics"]
            w.writerow({
                "run_id": r["run_id"], "date": r["date"], "git_commit": r["git_commit"],
                "data_revision": r["data_revision"][:12], "seed": r["seed"],
                "window_s": r["window_s"], "n_train": r["sizes"]["train"],
                "n_val": r["sizes"]["validation"], "n_test": r["sizes"]["test"], "model": name,
                "threshold": f"{res['threshold']:.4f}",
                "recall": f"{m['recall'].value:.4f}", "recall_low": f"{m['recall'].low:.4f}",
                "recall_high": f"{m['recall'].high:.4f}", "fpr": f"{m['fpr'].value:.4f}",
                "fpr_low": f"{m['fpr'].low:.4f}", "fpr_high": f"{m['fpr'].high:.4f}",
                "precision": f"{m['precision'].value:.4f}", "pr_auc": f"{m['pr_auc'].value:.4f}",
                "pr_auc_low": f"{m['pr_auc'].low:.4f}", "pr_auc_high": f"{m['pr_auc'].high:.4f}",
                "roc_auc": f"{m['roc_auc'].value:.4f}", "ece": f"{m['ece'].value:.4f}",
            })  # fmt: skip


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--humans-dir", default="ml/data/captchasolve30k")
    p.add_argument("--max-humans", type=int, default=None, help="per split, for quick runs")
    p.add_argument("--bots-per-split", type=int, default=1000)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--window-s", type=float, default=0.5)
    p.add_argument("--target-fpr", type=float, default=M2_MAX_FPR)
    p.add_argument("--bootstrap", type=int, default=1000)
    p.add_argument("--out-dir", default="ml/experiments")
    p.add_argument("--model-path", default="ml/models/trajectory_model.joblib")
    return p


def main(argv: Sequence[str] | None = None) -> dict[str, Any]:
    args = build_parser().parse_args(argv)
    r = evaluate(args)
    out = Path(args.out_dir)
    (out / "reports").mkdir(parents=True, exist_ok=True)
    (out / "reports" / f"{r['run_id']}.md").write_text(render_markdown(r))
    (out / "reports" / f"{r['run_id']}.json").write_text(json.dumps(to_jsonable(r), indent=2))
    append_log(out / "log.csv", r)
    r["_model"].save(Path(args.model_path))
    print(render_markdown(r))
    return r


if __name__ == "__main__":
    main()
