import marimo

__generated_with = "0.25.2"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo

    return (mo,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    # Random Forest: what it catches and misses

    The release candidate saved by `cursora_ml.evaluation.evaluate`, scored on the held-out
    human **test** split and the evaluation's test bots. The human-only baseline is in
    `baseline.py`.
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 1. Model

    The notebook loads the saved model and does not train one. Create it first, from the repo
    root:

    ```bash
    uv run --package cursora-ml python -m cursora_ml.evaluation.evaluate \
        --humans-dir ml/data/captchasolve30k --seed 42
    ```

    Loading a model file can execute code: only load one that you produced yourself.
    """)
    return


@app.cell
def _(mo):
    from pathlib import Path

    from cursora_ml.evaluation.models import TrajectoryModel

    ml_dir = Path(__file__).resolve().parent.parent
    model_path = ml_dir / "models" / "trajectory_model.joblib"
    mo.stop(
        not model_path.exists(),
        mo.md(f"**No model at `{model_path}`.** Run the evaluation command above first."),
    )
    model = TrajectoryModel.load(model_path)
    mo.md(
        f"Loaded `{model.version}`. A session counts as bot-like when its calibrated bot "
        f"probability is above **{model.threshold:.4f}**."
    )
    return Path, ml_dir, model


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 2. Test data

    Neither set was used to fit the model or to choose its threshold. The bots use the seed
    of the evaluation's test split (`--seed 42`), so the numbers below should match that
    report. Sessions without a full feature window are excluded and counted.
    """)
    return


@app.cell
def _(Path, ml_dir, mo):
    from huggingface_hub import hf_hub_download

    from cursora_features import TRAJECTORY_FEATURES, trajectory_features
    from cursora_ml.evaluation.data import BOT_TICK_HZ, HUMAN_TICK_HZ, generate_bots, read_jsonl
    from cursora_ml.evaluation.evaluate import DATA_REVISION

    EVAL_SEED = 42
    test_path = hf_hub_download(
        repo_id="Capycap-AI/CaptchaSolve30k",
        repo_type="dataset",
        filename="test.jsonl",
        revision=DATA_REVISION,
        local_dir=ml_dir / "data" / "captchasolve30k",
    )
    humans = list(read_jsonl(Path(test_path)))
    bots = generate_bots(1000, seed=EVAL_SEED * 10 + 2)
    mo.md(f"{len(humans)} human sessions and {len(bots)} bot sessions loaded.")
    return BOT_TICK_HZ, HUMAN_TICK_HZ, TRAJECTORY_FEATURES, bots, humans, trajectory_features


@app.cell
def _(
    BOT_TICK_HZ,
    HUMAN_TICK_HZ,
    bots,
    humans,
    model,
    np,
    pl,
    trajectory_features,
):
    def score_sessions(records: list[dict], tick_hz: float) -> pl.DataFrame:
        """One row per session that has features; `position` points back into `records`."""
        features = [trajectory_features(r["tickInputs"], tick_hz=tick_hz) for r in records]
        kept = [i for i, f in enumerate(features) if f is not None]
        matrix = np.array([[features[i][name] for name in model.features] for i in kept])
        probability = model.proba(matrix)
        return pl.DataFrame(
            {
                "position": kept,
                "index": [records[i]["index"] for i in kept],
                "gameType": [records[i]["gameType"] for i in kept],
                "probability": probability,
                "flagged": probability > model.threshold,
            }
        )

    def groups(records: list[dict], scores: pl.DataFrame, name) -> pl.DataFrame:
        """Total, kept, excluded and flagged sessions per group `name(record)`."""
        totals = pl.DataFrame({"group": [name(r) for r in records]}).group_by("group").len("total")
        kept = (
            scores.with_columns(
                group=pl.Series([name(records[i]) for i in scores["position"].to_list()])
            )
            .group_by("group")
            .agg(
                kept=pl.len(),
                flagged=pl.col("flagged").sum(),
                flagged_rate=pl.col("flagged").mean(),
            )
        )
        return (
            totals.join(kept, on="group", how="left")
            .with_columns(excluded=pl.col("total") - pl.col("kept").fill_null(0))
            .sort("group")
        )

    def input_type(record: dict) -> str:
        return "touch" if record["touchscreen"] else "mouse"

    bot_scores = score_sessions(bots, BOT_TICK_HZ)
    human_scores = score_sessions(humans, HUMAN_TICK_HZ)
    return bot_scores, groups, human_scores, input_type


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 3. Results

    *Recall* is the share of bots flagged. *False positive rate* (FPR) is the share of humans
    flagged. These bots come from the same generator as the training bots, so recall says
    nothing about other kinds of bot.
    """)
    return


@app.cell
def _(bot_scores, human_scores, mo):
    recall = bot_scores["flagged"].mean()
    fpr = human_scores["flagged"].mean()
    mo.hstack(
        [
            mo.stat(f"{recall:.3f}", label="Bot recall", caption=f"of {bot_scores.height} bots"),
            mo.stat(f"{fpr:.3f}", label="Human FPR", caption=f"of {human_scores.height} humans"),
        ],
        justify="start",
    )
    return


@app.cell
def _(bot_scores, bots, groups, mo):
    mo.vstack([mo.md("### Bots by type"), groups(bots, bot_scores, lambda r: r["botType"])])
    return


@app.cell
def _(groups, human_scores, humans, input_type, mo):
    mo.vstack(
        [
            mo.md("### Humans by input type\n\nTarget M-3: FPR of at most 0.08 for each."),
            groups(humans, human_scores, input_type),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 4. Bot and human trajectories

    Only the pointer is drawn, from the first movement on: generated bots play no puzzle (they
    have no `puzzleSeed`), so they cannot be replayed in the game.

    - One dot per 1/60 s: wide spacing is fast movement, clustered dots are pauses.
    - **Orange** dots are the window the features come from; grey dots come after it.
    - The blue pointer moves in real time. At most the first 2.5 s are shown.

    Pick an outcome to look at mistakes: missed bots or flagged humans. Each list shows up to
    50 sessions, in dataset order.
    """)
    return


@app.cell
def _(TRAJECTORY_FEATURES, np, trajectory_features):
    from cursora_features.trajectory import RESAMPLE_HZ, WINDOW_S

    VIEW_S = 2.5  # about the longest generated bot

    def display_points(ticks: list[dict], tick_hz: float) -> np.ndarray:
        """Pointer positions every 1/60 s from the first movement, for drawing only.

        Follows `trajectory_features`: one point per distinct raw sample, then linear
        interpolation in time.
        """
        samples, last = [], object()
        for i, tick in enumerate(ticks):
            index = tick.get("sampleIndex", i)
            if index != last:
                samples.append((i / tick_hz, tick["x"], tick["y"]))
                last = index
        first = next(k for k, (_, x, y) in enumerate(samples) if x or y)
        t, x, y = np.array(samples[first:], dtype=float).T
        end = min((len(ticks) - 1) / tick_hz, t[0] + VIEW_S)
        grid = t[0] + np.arange(int((end - t[0]) * RESAMPLE_HZ + 1e-9) + 1) / RESAMPLE_HZ
        return np.column_stack([np.interp(grid, t, x), np.interp(grid, t, y)])

    def trajectory_html(ticks: list[dict], tick_hz: float, title: str) -> str:
        """Self-contained SVG page: path, resampled dots, moving pointer and features."""
        points = display_points(ticks, tick_hz)
        in_window = round(WINDOW_S * RESAMPLE_HZ) + 1
        path = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        dots = "".join(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="1.1" '
            f'fill="{"#e8710a" if k < in_window else "#9aa0a6"}"/>'
            for k, (x, y) in enumerate(points)
        )
        seconds = (len(points) - 1) / RESAMPLE_HZ
        moves = "".join(
            f'<animate attributeName="{name}" dur="{seconds:.3f}s" repeatCount="indefinite" '
            f'values="{";".join(f"{v:.1f}" for v in points[:, axis])}"/>'
            for axis, name in enumerate(("cx", "cy"))
        )
        features = trajectory_features(ticks, tick_hz=tick_hz)
        rows = "".join(
            f"<tr><td>{name}</td><td align='right'>{features[name]:.3g}</td></tr>"
            for name in TRAJECTORY_FEATURES
        )
        return (
            "<body style='font-family:sans-serif;background:#fff;color:#202124;margin:8px'>"
            f"<div style='font-size:14px'>{title}</div>"
            "<svg viewBox='0 0 200 200' width='100%' style='max-width:380px;"
            "border:1px solid #dadce0'>"
            f'<polyline points="{path}" fill="none" stroke="#dadce0" stroke-width="0.6"/>'
            f'{dots}<circle r="3" fill="#1a73e8">{moves}</circle></svg>'
            f"<table style='font-size:13px;min-width:220px'>{rows}</table></body>"
        )

    return (trajectory_html,)


@app.cell
def _(bots, mo):
    bot_type_pick = mo.ui.dropdown(
        sorted({b["botType"] for b in bots}), value="noisy_bot", label="Bot type"
    )
    bot_outcome_pick = mo.ui.dropdown(
        {"missed": False, "caught": True}, value="missed", label="Outcome"
    )
    input_pick = mo.ui.dropdown(["mouse", "touch"], value="touch", label="Input")
    human_outcome_pick = mo.ui.dropdown(
        {"flagged": True, "passed": False}, value="flagged", label="Outcome"
    )
    return bot_outcome_pick, bot_type_pick, human_outcome_pick, input_pick


@app.cell
def _(bot_outcome_pick, bot_scores, bot_type_pick, bots, mo, pl):
    bot_choices = {
        f"#{row['index']} · p(bot) {row['probability']:.3f}": row["position"]
        for row in [
            r
            for r in bot_scores.filter(pl.col("flagged") == bot_outcome_pick.value).iter_rows(
                named=True
            )
            if bots[r["position"]]["botType"] == bot_type_pick.value
        ][:50]
    }
    bot_pick = mo.ui.dropdown(bot_choices, value=next(iter(bot_choices), None), label="Bot")
    return (bot_pick,)


@app.cell
def _(human_outcome_pick, human_scores, humans, input_pick, input_type, mo, pl):
    human_choices = {
        f"#{row['index']} · {row['gameType']} · p(bot) {row['probability']:.3f}": row["position"]
        for row in [
            r
            for r in human_scores.filter(pl.col("flagged") == human_outcome_pick.value).iter_rows(
                named=True
            )
            if input_type(humans[r["position"]]) == input_pick.value
        ][:50]
    }
    human_pick = mo.ui.dropdown(
        human_choices, value=next(iter(human_choices), None), label="Session"
    )
    return (human_pick,)


@app.cell
def _(
    BOT_TICK_HZ,
    HUMAN_TICK_HZ,
    bot_outcome_pick,
    bot_pick,
    bot_type_pick,
    bots,
    human_outcome_pick,
    human_pick,
    humans,
    input_pick,
    mo,
    trajectory_html,
):
    def panel(records: list[dict], position: int | None, tick_hz: float, kind: str):
        if position is None:
            return mo.md("No session matches this choice.")
        record = records[position]
        title = f"{record.get('botType', kind)} #{record['index']} · {record['gameType']}"
        return mo.iframe(trajectory_html(record["tickInputs"], tick_hz, title), height="540px")

    mo.hstack(
        [
            mo.vstack(
                [
                    mo.md("### Bot"),
                    mo.hstack([bot_type_pick, bot_outcome_pick], justify="start"),
                    bot_pick,
                    panel(bots, bot_pick.value, BOT_TICK_HZ, "bot"),
                ]
            ),
            mo.vstack(
                [
                    mo.md("### Human"),
                    mo.hstack([input_pick, human_outcome_pick], justify="start"),
                    human_pick,
                    panel(humans, human_pick.value, HUMAN_TICK_HZ, "human"),
                ]
            ),
        ],
        widths="equal",
        align="start",
    )
    return


@app.cell
def _():
    import numpy as np
    import polars as pl

    return np, pl


if __name__ == "__main__":
    app.run()
