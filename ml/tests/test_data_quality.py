"""Data-layer tests (TC-DATA-*), tied to the data requirements DR-1…DR-7 (CAPTHCA-48).

Bot data is generated here. Human checks run on the real CaptchaSolve30k files when they are in
``ml/data/captchasolve30k`` and are skipped otherwise (the dataset is not committed).
"""

import itertools
import math
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from cursora_ml.evaluation.data import (
    BOT_TICK_HZ,
    HUMAN_TICK_HZ,
    featurize,
    generate_bots,
    read_jsonl,
)

GRID = 200
GAMES = {"sheep-herding", "thread-the-needle", "polygon-stacking"}
BOT_TYPES = {"linear_bot", "noisy_bot", "bezier_bot"}
HUMANS_DIR = Path(__file__).resolve().parents[1] / "data" / "captchasolve30k"


@pytest.fixture(scope="module")
def bots() -> list[dict[str, Any]]:
    return generate_bots(600, seed=7)


def _check_schema_and_ranges(rec: dict[str, Any]) -> None:
    assert isinstance(rec["index"], int)
    assert rec["gameType"] in GAMES
    ticks = rec["tickInputs"]
    assert ticks, "empty tickInputs"
    for t in ticks:
        assert {"x", "y", "isDown"} <= t.keys()
        assert math.isfinite(t["x"]) and math.isfinite(t["y"])
        assert 0 <= t["x"] <= GRID and 0 <= t["y"] <= GRID


def test_tc_data_01_bot_schema_and_ranges(bots: list[dict[str, Any]]) -> None:
    """DR-1, DR-2."""
    for rec in bots:
        _check_schema_and_ranges(rec)


def test_tc_data_02_bot_labels_and_type_mix(bots: list[dict[str, Any]]) -> None:
    """DR-3: every bot is labelled, each bot type is at least 20% of the set."""
    assert {r["label"] for r in bots} == {"bot"}
    counts = Counter(r["botType"] for r in bots)
    assert set(counts) == BOT_TYPES
    assert min(counts.values()) / len(bots) >= 0.20


def test_tc_data_03_same_seed_same_bots() -> None:
    """DR-4, NFR-5: generation is reproducible from the seed."""
    assert generate_bots(50, seed=3) == generate_bots(50, seed=3)


def test_tc_data_04_split_seeds_give_disjoint_bots() -> None:
    """DR-4: the per-split seeds never produce the same trajectory twice."""
    splits = [generate_bots(200, seed=s) for s in (420, 421, 422)]
    keys = [{tuple((t["x"], t["y"]) for t in r["tickInputs"]) for r in s} for s in splits]
    assert not (keys[0] & keys[1]) and not (keys[0] & keys[2]) and not (keys[1] & keys[2])


def test_tc_data_05_tick_count_matches_duration_at_the_dataset_rate(
    bots: list[dict[str, Any]],
) -> None:
    """DR-1 (Bridged Schema): ``physicsTickCount`` is 240 Hz ticks, as in CaptchaSolve30k."""
    for rec in bots[:20]:
        assert rec["tickHz"] == HUMAN_TICK_HZ
        assert rec["physicsTickCount"] == len(rec["tickInputs"])
        expected = rec["duration"] / 1000 * HUMAN_TICK_HZ
        assert abs(rec["physicsTickCount"] - expected) <= 0.05 * expected + 2


def test_tc_data_05b_ticks_repeat_raw_samples_like_the_dataset(
    bots: list[dict[str, Any]],
) -> None:
    """DR-5: 60 Hz pointer samples held over 240 Hz ticks, numbered by ``sampleIndex``."""
    for rec in bots[:20]:
        ticks = rec["tickInputs"]
        indices = [t["sampleIndex"] for t in ticks]
        assert indices == sorted(indices)
        assert sorted(set(indices)) == list(range(indices[-1] + 1)), "a sample was skipped"
        for prev, tick in itertools.pairwise(ticks):
            if tick["sampleIndex"] == prev["sampleIndex"]:
                assert tick == prev, "a repeated tick must show the same sample"
        samples_per_s = len(set(indices)) / (len(indices) / rec["tickHz"])
        assert samples_per_s == pytest.approx(60, rel=0.05)


def test_tc_data_06_exclusions_are_counted_per_class(bots: list[dict[str, Any]]) -> None:
    """DR-6: short sessions are excluded and the exclusion is reported, not silent."""
    data = featurize([], bots, window_s=0.5)
    assert data.total["bot"] == len(bots)
    assert data.total["bot"] == len(data) + data.excluded["bot"]
    assert len(data) > 0


@pytest.mark.parametrize("window_s", [0.5, 1.0, 2.0])
def test_tc_data_06b_bot_sessions_outlast_the_feature_window(
    bots: list[dict[str, Any]], window_s: float
) -> None:
    """DR-6 (CAPTHCA-58): the window does not drop bots, so it cannot bias the bot set."""
    assert featurize([], bots, window_s=window_s).excluded["bot"] == 0


def test_tc_data_06c_bot_session_lengths_follow_the_human_ones(
    bots: list[dict[str, Any]],
) -> None:
    """CAPTHCA-58: bot lengths sit in the human range.

    The bounds are the generator defaults, fitted to 380 CaptchaSolve30k test sessions
    (3.5-48.9 s, median 9.1 s); they are measured data, not a product requirement.
    """
    seconds = sorted(r["duration"] / 1000 for r in bots)
    assert seconds[0] >= 3.5 and seconds[-1] <= 50
    assert 7 <= seconds[len(seconds) // 2] <= 11


def test_tc_data_06d_legacy_bot_files_without_tick_hz_are_read_at_60_hz(
    bots: list[dict[str, Any]],
) -> None:
    """A bot file written before CAPTHCA-56 (60 Hz ticks, no ``tickHz``) keeps its timing."""
    legacy = generate_bots(30, seed=11)
    for rec in legacy:
        rec.pop("tickHz")
        rec["tickInputs"] = rec["tickInputs"][::4]  # one tick per 60 Hz sample, as before
    stated = generate_bots(30, seed=11)
    a = featurize([], legacy, window_s=0.5)
    b = featurize([], stated, window_s=0.5)
    assert a.excluded == b.excluded
    np.testing.assert_allclose(a.X, b.X, rtol=0.05, atol=1e-6)


def test_tc_data_07_no_identifiers_in_training_records(bots: list[dict[str, Any]]) -> None:
    """DR-7: no IP, fingerprint or user identifiers in the records the model is trained on."""
    forbidden = {"ip", "fingerprint", "user", "userId", "email", "session_id", "userAgent"}
    for rec in bots[:50]:
        assert not (forbidden & rec.keys())


@pytest.mark.skipif(
    not (HUMANS_DIR / "test.jsonl").exists(), reason="CaptchaSolve30k not downloaded"
)
def test_tc_data_08_human_schema_and_ranges() -> None:
    """DR-1, DR-2 on the real human data (first 2000 sessions of each split)."""
    for split in ("train", "validation", "test"):
        for rec in read_jsonl(HUMANS_DIR / f"{split}.jsonl", limit=2000):
            _check_schema_and_ranges(rec)
            assert isinstance(rec["touchscreen"], bool)


@pytest.mark.skipif(
    not (HUMANS_DIR / "test.jsonl").exists(), reason="CaptchaSolve30k not downloaded"
)
def test_tc_data_09_human_splits_are_disjoint() -> None:
    """DR-4: no session id appears in two splits."""
    ids = [
        {r["index"] for r in read_jsonl(HUMANS_DIR / f"{s}.jsonl")}
        for s in ("train", "validation", "test")
    ]
    assert not (ids[0] & ids[1]) and not (ids[0] & ids[2]) and not (ids[1] & ids[2])


def test_tc_data_10_bot_rate_constant_matches_the_generator() -> None:
    from cursora_ml.bot_generator.generate_bot_dataset import build_parser

    assert build_parser().parse_args([]).tick_hz == BOT_TICK_HZ
