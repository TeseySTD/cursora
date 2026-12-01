import itertools
import json
import random
from pathlib import Path

import pytest

from cursora_ml.bot_generator.generate_bot_dataset import (
    BOT_TYPES,
    GENERATORS,
    LIFT_PROB,
    Point,
    Tick,
    build_parser,
    generate_dataset,
    generate_session,
    main,
)


def _sessions(*extra: str) -> list[dict]:
    args = build_parser().parse_args(["-n", "60", "--seed", "1", *extra])
    return generate_dataset(args)


def test_sessions_have_dataset_format() -> None:
    for s in _sessions():
        assert s["label"] == "bot"
        assert s["botType"] in BOT_TYPES
        assert s["physicsTickCount"] == len(s["tickInputs"]) >= 2
        for tick in s["tickInputs"]:
            assert set(tick) == {"x", "y", "isDown", "sampleIndex"}
            assert isinstance(tick["isDown"], bool)
            assert 0 <= tick["x"] <= 200
            assert 0 <= tick["y"] <= 200


def test_all_bot_types_are_generated() -> None:
    assert {s["botType"] for s in _sessions()} == set(BOT_TYPES)


def test_same_seed_gives_same_data() -> None:
    assert _sessions() == _sessions()


def test_bot_mix_limits_types() -> None:
    sessions = _sessions("--bot-mix", "linear_bot:1")
    assert {s["botType"] for s in sessions} == {"linear_bot"}


def _releases(session: dict) -> int:
    down = [t["isDown"] for t in session["tickInputs"]]
    return sum(1 for a, b in itertools.pairwise(down) if a and not b)


def test_sessions_chain_several_moves() -> None:
    # One move lasts at most --max-duration (2.5 s); a session is at least 3.5 s.
    assert all(s["duration"] > 2600 for s in _sessions("--bot-mix", "bezier_bot:1"))


def test_button_releases_per_game_are_human_like() -> None:
    args = build_parser().parse_args(["-n", "600", "--seed", "3"])
    releases: dict[str, list[int]] = {}
    for s in generate_dataset(args):
        releases.setdefault(s["gameType"], []).append(_releases(s))
    mean = {game: sum(v) / len(v) for game, v in releases.items()}
    # Humans: sheep-herding 3.77, thread-the-needle 0.07, polygon-stacking 2.94 per session.
    assert 3.0 < mean["sheep-herding"] < 4.5
    assert mean["thread-the-needle"] < 0.3
    assert 2.2 < mean["polygon-stacking"] < 3.7


def _jump(rng: random.Random, a: Point, b: Point, *_: object) -> list[Tick]:
    """A move that jumps straight to its target: every position change starts a new move."""
    return [{"x": a[0], "y": a[1], "isDown": True}, {"x": b[0], "y": b[1], "isDown": True}]


@pytest.mark.parametrize(("lift_prob", "lifted"), [(1.0, True), (0.0, False)])
def test_lift_prob_decides_every_rest(
    monkeypatch: pytest.MonkeyPatch, lift_prob: float, lifted: bool
) -> None:
    monkeypatch.setitem(GENERATORS, "bezier_bot", _jump)
    monkeypatch.setitem(LIFT_PROB, "sheep-herding", lift_prob)
    # Exactly 4 s, far below the cap, so no move is cut off at the end.
    args = build_parser().parse_args(["--session-median-ms", "4000", "--session-sigma", "0"])

    samples = generate_session(random.Random(1), "bezier_bot", args, "sheep-herding")

    moves = sum((a["x"], a["y"]) != (b["x"], b["y"]) for a, b in itertools.pairwise(samples))
    rests = moves - 1  # one rest between two consecutive moves
    releases = sum(a["isDown"] and not b["isDown"] for a, b in itertools.pairwise(samples))
    assert rests >= 5
    assert releases == (rests if lifted else 0)


def test_single_move_keeps_the_legacy_one_stroke_session() -> None:
    for s in _sessions("--single-move", "--bot-mix", "linear_bot:1"):
        assert all(t["isDown"] for t in s["tickInputs"])
        assert s["duration"] <= 2600


def test_tick_rate_is_written_and_configurable() -> None:
    for s in _sessions("--tick-hz", "120"):
        assert s["tickHz"] == 120
        assert abs(s["physicsTickCount"] - s["duration"] / 1000 * 120) <= 2
        # 60 Hz pointer samples at 120 Hz ticks: every sample is held for exactly two ticks
        samples = len({t["sampleIndex"] for t in s["tickInputs"]})
        assert s["physicsTickCount"] == 2 * samples


def test_fixed_endpoints_keep_the_legacy_one_stroke_session() -> None:
    for s in _sessions("--endpoint-mode", "fixed"):
        ticks = s["tickInputs"]
        assert all(t["isDown"] for t in ticks) or s["botType"] == "noisy_bot"
        assert ticks[0]["x"] <= 50 and ticks[0]["y"] <= 50
        assert ticks[-1]["x"] >= 150 and ticks[-1]["y"] >= 150


def test_sessions_never_exceed_the_maximum_length() -> None:
    args = ["--min-session-ms", "4000", "--session-median-ms", "4500", "--max-session-ms", "5000"]
    for s in _sessions(*args):
        assert s["duration"] <= 5000


def test_main_writes_jsonl(tmp_path: Path) -> None:
    out = tmp_path / "bots.jsonl"
    main(["-n", "5", "--seed", "3", "-o", str(out)])
    lines = out.read_text().splitlines()
    assert len(lines) == 5
    assert json.loads(lines[0])["label"] == "bot"
