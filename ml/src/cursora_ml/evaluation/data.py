"""Load labelled sessions and turn them into feature matrices.

Humans: CaptchaSolve30k JSONL splits (240 Hz ticks). Bots: the synthetic generator
(CAPTHCA-46), one seed per split so the splits never share a session (DR-4).
"""

import argparse
import json
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

from cursora_features import TRAJECTORY_FEATURES, trajectory_features
from cursora_ml.bot_generator.generate_bot_dataset import build_parser, generate_dataset

HUMAN_TICK_HZ = 240
"""CaptchaSolve30k physics ticks."""

BOT_TICK_HZ = 240
"""The generator's default ``--tick-hz``; every bot record also states it as ``tickHz``."""

LEGACY_BOT_TICK_HZ = 60
"""Rate of bot files generated before CAPTHCA-56, which have no ``tickHz`` field."""

SPLITS = ("train", "validation", "test")

type Record = dict[str, Any]


@dataclass
class Featurized:
    """Feature matrix plus the label and the slice columns of each kept session."""

    X: npt.NDArray[np.float64]
    y: npt.NDArray[np.int_]  # 1 = bot, 0 = human
    input_type: list[str]  # "mouse", "touch" or "bot"
    game_type: list[str]
    bot_type: list[str]  # "" for humans
    excluded: Counter[str] = field(default_factory=Counter)  # DR-6, per class
    total: Counter[str] = field(default_factory=Counter)

    def __len__(self) -> int:
        return len(self.y)


def read_jsonl(path: Path, limit: int | None = None, *, seed: int = 0) -> Iterator[Record]:
    """Yield records; with ``limit`` a seeded random sample, since the files may be ordered."""
    with path.open() as f:
        lines = f.readlines()
    if limit is not None and limit < len(lines):
        keep = np.sort(np.random.default_rng(seed).choice(len(lines), size=limit, replace=False))
        lines = [lines[i] for i in keep]
    for line in lines:
        yield json.loads(line)


def generate_bots(n: int, seed: int) -> list[Record]:
    args = build_parser().parse_args(
        ["-n", str(n), "--seed", str(seed), "--tick-hz", str(BOT_TICK_HZ)]
    )
    return generate_dataset(args)


def featurize(humans: Sequence[Record], bots: Sequence[Record], *, window_s: float) -> Featurized:
    rows: list[list[float]] = []
    labels: list[int] = []
    inputs: list[str] = []
    games: list[str] = []
    bot_types: list[str] = []
    excluded: Counter[str] = Counter()
    total: Counter[str] = Counter()

    for records, label, hz in ((humans, 0, HUMAN_TICK_HZ), (bots, 1, BOT_TICK_HZ)):
        cls = "bot" if label else "human"
        for rec in records:
            total[cls] += 1
            # A record's own rate wins. Bot files written before CAPTHCA-56 have no tickHz
            # and are 60 Hz.
            tick_hz = rec.get("tickHz", LEGACY_BOT_TICK_HZ if label else hz)
            feats = trajectory_features(rec["tickInputs"], tick_hz=tick_hz, window_s=window_s)
            if feats is None:
                excluded[cls] += 1
                continue
            rows.append([feats[name] for name in TRAJECTORY_FEATURES])
            labels.append(label)
            if label:
                inputs.append("bot")
            else:
                inputs.append("touch" if rec.get("touchscreen") else "mouse")
            games.append(str(rec.get("gameType", "")))
            bot_types.append(str(rec.get("botType", "")) if label else "")

    return Featurized(
        X=np.asarray(rows, dtype=np.float64).reshape(-1, len(TRAJECTORY_FEATURES)),
        y=np.asarray(labels, dtype=np.int_),
        input_type=inputs,
        game_type=games,
        bot_type=bot_types,
        excluded=excluded,
        total=total,
    )


def load_split(
    split: str, args: argparse.Namespace, *, bot_seed: int
) -> tuple[Featurized, list[Record], list[Record]]:
    humans = list(
        read_jsonl(Path(args.humans_dir) / f"{split}.jsonl", args.max_humans, seed=bot_seed)
    )
    bots = generate_bots(args.bots_per_split, bot_seed)
    return featurize(humans, bots, window_s=args.window_s), humans, bots
