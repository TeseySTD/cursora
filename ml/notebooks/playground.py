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
    # Pointer behaviour playground

    An exploration of human sessions from
    [CaptchaSolve30k](https://huggingface.co/datasets/Capycap-AI/CaptchaSolve30k) and a first
    anomaly-detection baseline, scored against synthetic bots.

    This notebook is for looking around. The model ladder and the official metrics live in
    `cursora_ml.evaluation.evaluate`.
    """)
    return


@app.cell
def _():
    import polars as pl

    return (pl,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 1. Data

    The human training split, pinned to one dataset commit. The first run downloads it into
    `ml/data/` (git-ignored).
    """)
    return


@app.cell
def _(pl):
    from pathlib import Path

    from huggingface_hub import hf_hub_download

    # Downloads on first run, reuses the local copy afterwards.
    # Relative to this file, not the cwd, so it always lands in ml/data/ (gitignored).
    path = hf_hub_download(
        repo_id="Capycap-AI/CaptchaSolve30k",
        repo_type="dataset",
        filename="train.jsonl",
        revision="c273c662488def85b4a240e67776a12b4dbc9913",  # a dataset update must be explicit
        local_dir=Path(__file__).resolve().parent.parent / "data" / "captchasolve30k",
    )
    df = pl.read_ndjson(path)
    df
    return (df,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 2. Raw input stream

    The dataset card describes `inputStream` as 9 bytes per sample. The check below counts what is
    actually stored. The features in this notebook use `tickInputs`, not this stream.
    """)
    return


@app.cell
def _():
    import base64

    import numpy as np

    def decode_input_stream(b64_stream: str, sample_count: int) -> np.ndarray:
        """Decode `inputStream` as documented in the dataset README.

        README layout: 9 bytes per sample = float32 x, float32 y, uint8 button.
        NOTE: the data does not follow it, see the bytes-per-sample cell below.
        """
        data = base64.b64decode(b64_stream)
        if len(data) != sample_count * 9:
            raise ValueError(
                f"{len(data)} bytes for {sample_count} samples is "
                f"{len(data) / sample_count:.1f} bytes/sample, README says 9"
            )
        dtype = np.dtype([("x", "<f4"), ("y", "<f4"), ("is_down", "u1")])
        return np.frombuffer(data, dtype=dtype)

    return base64, np


@app.cell
def _(base64, df, pl):
    # Observation: bytes per raw sample actually stored vs. README's 9.
    df.select(
        bytes_per_sample=pl.struct("inputStream", "inputSampleCount").map_elements(
            lambda r: len(base64.b64decode(r["inputStream"])) / r["inputSampleCount"],
            return_dtype=pl.Float64,
        )
    ).to_series().value_counts()
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 3. Features

    `cursora_features.trajectory_features` is the same function the evaluation script uses. It
    resamples each trajectory to a common rate, so the 240 Hz human recordings and the 60 Hz bots
    are comparable. The window starts at the first pointer movement. Sessions that never move or
    end before the window does are excluded and counted.

    | Feature | Meaning |
    | --- | --- |
    | `speed_mean`, `speed_std`, `speed_max` | pointer speed, in grid units per second |
    | `accel_mean` | mean absolute change of speed per second |
    | `pause_frac` | share of resampled steps with almost no movement |
    """)
    return


@app.cell
def _(pl):
    from cursora_features import TRAJECTORY_FEATURES, trajectory_features
    from cursora_features.trajectory import WINDOW_S
    from cursora_ml.evaluation.data import BOT_TICK_HZ, HUMAN_TICK_HZ

    # TODO(team): choose the observation window the widget will collect.
    WINDOW_TICKS = round(WINDOW_S * HUMAN_TICK_HZ)  # the shared window, in human ticks

    def first_movement(ticks: list[dict]) -> int | None:
        """Index of the first tick with a non-zero pointer position, if there is one."""
        return next((i for i, t in enumerate(ticks) if t["x"] or t["y"]), None)

    def featurize(frame: pl.DataFrame) -> pl.DataFrame:
        """Shared features per human session; sessions without a full window are dropped."""
        rows = [
            trajectory_features(t, tick_hz=HUMAN_TICK_HZ) for t in frame["tickInputs"].to_list()
        ]
        keep = [r is not None for r in rows]
        return pl.DataFrame([r for r in rows if r is not None]).with_columns(
            frame.filter(pl.Series(keep)).select("index", "gameType", "touchscreen")
        )

    return (
        BOT_TICK_HZ,
        TRAJECTORY_FEATURES,
        WINDOW_TICKS,
        featurize,
        first_movement,
        trajectory_features,
    )


@app.cell
def _(df, featurize):
    X = featurize(df)
    X
    return (X,)


@app.cell
def _(X, df, mo):
    # Excluded sessions never move, or end before the window does (DR-6).
    mo.md(f"Human sessions: {X.height} kept, {df.height - X.height} excluded of {df.height}.")
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 4. Baseline: Isolation Forest

    Fitted on human sessions only, with no labels. A lower score means a more unusual session. The
    flagged share of humans below is measured on the same sessions the forest was fitted on.
    """)
    return


@app.cell
def _(TRAJECTORY_FEATURES, X, pl):
    from sklearn.ensemble import IsolationForest

    FEATURES = list(TRAJECTORY_FEATURES)

    forest = IsolationForest(n_estimators=300, random_state=0).fit(X[FEATURES])
    # score_samples: lower = more anomalous. decision_function < 0 means "outlier"
    # under contamination="auto" (offset fitted so ~ -0.5 is the cutoff).
    scored = X.with_columns(
        score=pl.Series(forest.score_samples(X[FEATURES])),
        flagged=pl.Series(forest.predict(X[FEATURES]) == -1),
    )
    scored.select("score").describe()
    return FEATURES, IsolationForest, forest, scored


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ### Where the flagged human sessions come from

    Flag rates by game and input type, then the 20 most isolated sessions.
    """)
    return


@app.cell
def _(pl, scored):
    # Where do flagged sessions come from? If they are all just long/odd-but-human
    # sessions, the tail is natural variation rather than a hidden bot population.
    scored.group_by("gameType", "touchscreen").agg(
        n=pl.len(),
        flagged_rate=pl.col("flagged").mean(),
        score_p01=pl.col("score").quantile(0.01),
        score_median=pl.col("score").median(),
    ).sort("gameType", "touchscreen")
    return


@app.cell
def _(scored):
    # The 20 most isolated sessions, to eyeball.
    scored.sort("score").head(20)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 5. The same baseline on bots

    300 generated bots (seed 1), scored by the forest fitted above. `flagged_rate` is the share of
    *kept* bots that are caught; `excluded` bots are too short to get features at all. Compare the
    rates with the flagged share of humans.
    """)
    return


@app.cell
def _(BOT_TICK_HZ, FEATURES, forest, pl, trajectory_features):
    from cursora_ml.evaluation.data import generate_bots

    # The same forest, scored on synthetic bots: how many does the baseline flag?
    bots = generate_bots(300, seed=1)
    bot_features = [trajectory_features(b["tickInputs"], tick_hz=BOT_TICK_HZ) for b in bots]
    kept_bots = [(b, f) for b, f in zip(bots, bot_features, strict=True) if f is not None]
    bot_X = pl.DataFrame([f for _, f in kept_bots])
    bot_scored = pl.DataFrame(
        {
            "botType": [b["botType"] for b, _ in kept_bots],
            "flagged": forest.predict(bot_X[FEATURES]) == -1,
        }
    )
    bot_summary = (
        pl.DataFrame({"botType": [b["botType"] for b in bots]})
        .group_by("botType")
        .agg(total=pl.len())
        .join(
            bot_scored.group_by("botType").agg(
                kept=pl.len(),
                flagged=pl.col("flagged").sum(),
                flagged_rate=pl.col("flagged").mean(),
            ),
            on="botType",
            how="left",
        )
        .with_columns(excluded=pl.col("total") - pl.col("kept").fill_null(0))
        .sort("botType")
    )
    bot_summary
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 6. Mouse sessions only

    Touchscreen sessions form their own human population, so the forest is refitted on mouse
    sessions alone. The replays below use these scores.
    """)
    return


@app.cell
def _(FEATURES, IsolationForest, X, pl):
    # Same forest, refit on mouse sessions only: touchscreen sessions form their own
    # human population and dominated the first fit's tail.
    mouse = X.filter(~pl.col("touchscreen"))
    mouse_forest = IsolationForest(n_estimators=300, random_state=0).fit(mouse[FEATURES])
    mouse_scored = mouse.with_columns(
        score=pl.Series(mouse_forest.score_samples(mouse[FEATURES])),
        flagged=pl.Series(mouse_forest.predict(mouse[FEATURES]) == -1),
    )
    mouse_scored.group_by("gameType").agg(
        n=pl.len(),
        flagged_rate=pl.col("flagged").mean(),
        score_p01=pl.col("score").quantile(0.01),
        score_median=pl.col("score").median(),
        score_min=pl.col("score").min(),
    ).sort("gameType")
    return (mouse_scored,)


@app.cell
def _(mouse_scored):
    mouse_scored.sort("score").head(20)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 7. Replays

    The most isolated mouse sessions next to typical ones, replayed in the game engine. The blue
    bar marks the window the features come from. Replays need the CapyCap submodule.
    """)
    return


@app.cell
def _(mo, mouse_scored, pl):
    # Two groups of mouse sessions (ids are the dataset's `index`, for reproducing):
    #   most isolated  - the 10 lowest isolation-forest scores
    #   typical        - the 10 scores closest to the median
    top10 = mouse_scored.sort("score").head(10)
    median_score = mouse_scored["score"].median()
    avg10 = (
        mouse_scored.with_columns((pl.col("score") - median_score).abs().alias("dist"))
        .sort("dist")
        .head(10)
    )
    mo.md(
        f"Most isolated ids: `{top10['index'].to_list()}`  \n"
        f"Typical ids (median score {median_score:.3f}): `{avg10['index'].to_list()}`"
    )
    return avg10, top10


@app.cell
def _():
    import random

    from cursora_ml.replay import render_replay, simulate

    return random, render_replay, simulate


@app.cell
def _(WINDOW_TICKS, df, first_movement, mouse_scored, render_replay, simulate):
    from functools import lru_cache

    @lru_cache(maxsize=32)
    def replay_html(session_id: int) -> str:
        """Self-contained replay page for one dataset session (`index`)."""
        row = df.filter(df["index"] == session_id).row(0, named=True)
        score = mouse_scored.filter(mouse_scored["index"] == session_id)["score"][0]
        ticks = row["tickInputs"]
        first = first_movement(ticks)  # never None: only featurized sessions are scored
        data = simulate(row["gameType"], row["puzzleSeed"], ticks)
        title = (
            f"session #{session_id} · {row['gameType']}<br>"
            f"<small>puzzleSeed {row['puzzleSeed']} · score {score:.3f} · "
            f"blue bar = {WINDOW_TICKS}-tick feature window</small>"
        )
        return render_replay(data, title=title, window=(first, first + WINDOW_TICKS))

    return (replay_html,)


@app.cell
def _(avg10, mo, top10):
    def session_label(row: dict) -> str:
        return f"#{row['index']} · {row['gameType']} · score {row['score']:.3f}"

    out_labels = {session_label(r): r["index"] for r in top10.iter_rows(named=True)}
    avg_labels = {session_label(r): r["index"] for r in avg10.iter_rows(named=True)}
    get_out, set_out = mo.state(top10["index"][0])
    get_avg, set_avg = mo.state(avg10["index"][0])
    return avg_labels, get_avg, get_out, out_labels, set_avg, set_out


@app.cell
def _(get_out, mo, out_labels, random, set_out):
    out_by_id = {v: k for k, v in out_labels.items()}
    out_pick = mo.ui.dropdown(
        out_labels, value=out_by_id[get_out()], on_change=set_out, label="Most isolated"
    )
    out_random = mo.ui.button(
        label="Pick random",
        on_click=lambda _: set_out(random.choice(list(out_labels.values()))),
    )
    return out_pick, out_random


@app.cell
def _(avg_labels, get_avg, mo, random, set_avg):
    avg_by_id = {v: k for k, v in avg_labels.items()}
    avg_pick = mo.ui.dropdown(
        avg_labels, value=avg_by_id[get_avg()], on_change=set_avg, label="Typical"
    )
    avg_random = mo.ui.button(
        label="Pick random",
        on_click=lambda _: set_avg(random.choice(list(avg_labels.values()))),
    )
    return avg_pick, avg_random


@app.cell
def _(
    avg_pick,
    avg_random,
    get_avg,
    get_out,
    mo,
    out_pick,
    out_random,
    replay_html,
):
    mo.hstack(
        [
            mo.vstack(
                [
                    mo.md("### Most isolated"),
                    mo.hstack([out_pick, out_random]),
                    mo.iframe(replay_html(get_out()), height="560px"),
                ]
            ),
            mo.vstack(
                [
                    mo.md("### Typical (closest to median score)"),
                    mo.hstack([avg_pick, avg_random]),
                    mo.iframe(replay_html(get_avg()), height="560px"),
                ]
            ),
        ],
        widths="equal",
        align="start",
    )
    return


if __name__ == "__main__":
    app.run()
