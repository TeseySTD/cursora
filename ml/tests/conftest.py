"""Shared fixtures.

``fake_humans_dir`` writes tiny CaptchaSolve30k-shaped splits so the evaluation pipeline can be
tested without the real dataset. They are NOT human data: never use them for reported metrics.
"""

import json
import math
import random
from pathlib import Path
from typing import Any

import pytest

GAMES = ["sheep-herding", "thread-the-needle", "polygon-stacking"]


def fake_human(rng: random.Random, index: int) -> dict[str, Any]:
    """Wandering 240 Hz path with bursts, stops and a raw sample every 4 ticks."""
    ticks: list[dict[str, Any]] = []
    x, y, heading = rng.uniform(40, 160), rng.uniform(40, 160), rng.uniform(0, 2 * math.pi)
    sample = 0
    speed = 0.0
    for i in range(240 * 3):
        if i % 4 == 0:
            sample += 1
            stop = rng.random() < 0.02
            speed = 0.0 if stop else max(0.0, speed + rng.gauss(0, 0.6))
            heading += rng.gauss(0, 0.35)
            x = min(200, max(0, x + math.cos(heading) * speed))
            y = min(200, max(0, y + math.sin(heading) * speed))
        ticks.append({"x": round(x, 2), "y": round(y, 2), "isDown": True, "sampleIndex": sample})
    return {
        "index": index,
        "gameType": rng.choice(GAMES),
        "puzzleSeed": index,
        "duration": int(len(ticks) / 240 * 1000),
        "physicsTickCount": len(ticks),
        "tickInputs": ticks,
        "touchscreen": rng.random() < 0.3,
    }


@pytest.fixture(scope="module")
def fake_humans_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp_path = tmp_path_factory.mktemp("humans")
    rng = random.Random(0)
    offset = 0
    for split, n in (("train", 120), ("validation", 60), ("test", 60)):
        with (tmp_path / f"{split}.jsonl").open("w") as f:
            for i in range(n):
                f.write(json.dumps(fake_human(rng, offset + i)) + "\n")
        offset += n
    return tmp_path
