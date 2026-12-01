#!/usr/bin/env python3
"""Synthetic bot trajectory generator (CaptchaSolve30k-style format).

Bot types (increasing realism):
  linear_bot  - straight line, constant speed, no noise, no pauses
  noisy_bot   - straight scripted path + correlated noise + real pauses
  bezier_bot  - cubic Bezier + minimum-jerk speed profile + correlated jitter
                + optional overshoot-and-correct near the target

A session is a chain of moves (the bot solving the whole game, not one stroke) with the button
lifted between some moves, as often as humans lift it in the same game (CAPTHCA-60). Its length
is drawn from a log-normal fit of the CaptchaSolve30k session lengths, so session length cannot
tell bots and humans apart (CAPTHCA-58).

Pointer positions are produced at ``--sample-hz`` (60 Hz, like the human pointer samples) and
written as physics ticks at ``--tick-hz`` (240 Hz, as in CaptchaSolve30k): each sample is held
for several ticks and numbered by ``sampleIndex``, and the record states its ``tickHz``
(CAPTHCA-56).

Output: JSONL, one session per line:
  {index, gameType, label, botType, duration, tickHz, physicsTickCount,
   tickInputs: [{x, y, isDown, sampleIndex}, ...]}

Example (from the repo root):
  uv run --package cursora-ml python -m cursora_ml.bot_generator.generate_bot_dataset \\
      -n 3000 --seed 42 -o ml/data/bots.jsonl
"""

import argparse
import json
import math
import random
from collections import Counter
from collections.abc import Callable, Sequence
from typing import Any

type Point = tuple[float, float]
type Tick = dict[str, float | bool]
type Session = dict[str, Any]
type BotFn = Callable[[random.Random, Point, Point, int, int, float], list[Tick]]

BOT_TYPES = ["linear_bot", "noisy_bot", "bezier_bot"]
GAME_TYPES = ["sheep-herding", "thread-the-needle", "polygon-stacking"]

# Human releases per session, 2000 CaptchaSolve30k test sessions: sheep-herding 3.77,
# thread-the-needle 0.07, polygon-stacking 2.94; divided by the about 9.5 rests per bot session.
LIFT_PROB = {"sheep-herding": 0.40, "thread-the-needle": 0.008, "polygon-stacking": 0.31}
"""Chance that the button is lifted in the rest between two moves, per game type. Fitted so
bots release the button about as often as CaptchaSolve30k humans of the same game (CAPTHCA-60);
otherwise the number of clicks alone tells bots and humans apart. Unknown games use the mean."""


# ---------------------------------------------------------------- helpers
def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def min_jerk(t: float) -> float:
    """Minimum-jerk position profile: bell-shaped velocity, zero at both ends."""
    return 10 * t**3 - 15 * t**4 + 6 * t**5


def correlated_noise(rng: random.Random, n: int, sigma: float, phi: float = 0.85) -> list[float]:
    """AR(1) noise with stationary std `sigma` (smooth, like hand tremor)."""
    out: list[float] = []
    prev = 0.0
    innov = sigma * math.sqrt(1 - phi * phi)
    for _ in range(n):
        prev = phi * prev + rng.gauss(0, innov)
        out.append(prev)
    return out


def num_steps(duration_ms: int, fps: int) -> int:
    return max(2, int((duration_ms / 1000.0) * fps))


def to_physics_ticks(samples: Sequence[Tick], sample_hz: int, tick_hz: int) -> list[Tick]:
    """One entry per physics tick, each showing the latest pointer sample taken by then.

    Tick ``i`` happens at ``i / tick_hz`` seconds, like the ``tickInputs`` of CaptchaSolve30k,
    where consecutive ticks repeat the same ``sampleIndex`` until a new sample arrives.
    """
    n_ticks = max(2, len(samples) * tick_hz // sample_hz)
    ticks: list[Tick] = []
    for i in range(n_ticks):
        k = min(len(samples) - 1, i * sample_hz // tick_hz)
        ticks.append({**samples[k], "sampleIndex": k})
    return ticks


def to_ticks(
    points: Sequence[Point], grid: float, down: Sequence[bool] | None = None
) -> list[Tick]:
    ticks: list[Tick] = []
    for i, (x, y) in enumerate(points):
        ticks.append(
            {
                "x": round(clamp(x, 0, grid), 2),
                "y": round(clamp(y, 0, grid), 2),
                "isDown": True if down is None else down[i],
            }
        )
    return ticks


# ----------------------------------------------------------- bot generators
def gen_linear(
    rng: random.Random, start: Point, end: Point, duration_ms: int, fps: int, grid: float
) -> list[Tick]:
    n = num_steps(duration_ms, fps)
    pts: list[Point] = []
    for i in range(n):
        t = i / (n - 1)
        pts.append((start[0] + (end[0] - start[0]) * t, start[1] + (end[1] - start[1]) * t))
    return to_ticks(pts, grid)


def gen_noisy(
    rng: random.Random, start: Point, end: Point, duration_ms: int, fps: int, grid: float
) -> list[Tick]:
    n = num_steps(duration_ms, fps)

    # Pauses: hold position (progress increment = 0), random place/length.
    weights = [1.0] * n
    for _ in range(rng.choice([0, 1, 1, 2, 3])):
        length = rng.randint(2, max(3, int(0.12 * n)))
        pos = rng.randint(1, max(1, n - length - 2))
        for k in range(pos, min(n - 1, pos + length)):
            weights[k] = 0.0
    weights[0] = 0.0
    total = sum(weights) or 1.0
    progress: list[float] = []
    acc = 0.0
    for w in weights:
        acc += w
        progress.append(acc / total)

    sigma = rng.uniform(0.6, 2.0)
    nx = correlated_noise(rng, n, sigma)
    ny = correlated_noise(rng, n, sigma)

    pts: list[Point] = []
    for i in range(n):
        t = progress[i]
        pts.append(
            (start[0] + (end[0] - start[0]) * t + nx[i], start[1] + (end[1] - start[1]) * t + ny[i])
        )
    # keep exact endpoints so the session starts/ends where intended
    pts[0], pts[-1] = start, end
    # a pause is a real hold: freeze the cursor (noise included)
    for k in range(1, n - 1):
        if weights[k] == 0.0:
            pts[k] = pts[k - 1]
    # occasional short button lift in the middle of a pause (scripted "re-click")
    down = [True] * n
    if rng.random() < 0.3:
        for k in range(n):
            if weights[k] == 0.0 and 0 < k < n - 1 and rng.random() < 0.5:
                down[k] = False
    return to_ticks(pts, grid, down)


def _cubic(p0: Point, p1: Point, p2: Point, p3: Point, t: float) -> Point:
    u = 1 - t
    return (
        u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
        u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1],
    )


def _bezier_controls(rng: random.Random, a: Point, b: Point) -> tuple[Point, Point]:
    dx, dy = b[0] - a[0], b[1] - a[1]
    dist = math.hypot(dx, dy) or 1.0
    ux, uy = dx / dist, dy / dist
    nx, ny = -uy, ux
    c: list[Point] = []
    for frac in (rng.uniform(0.15, 0.4), rng.uniform(0.6, 0.85)):
        off = rng.uniform(-0.25, 0.25) * dist
        c.append((a[0] + dx * frac + nx * off, a[1] + dy * frac + ny * off))
    return c[0], c[1]


def _segment(rng: random.Random, a: Point, b: Point, n: int) -> list[Point]:
    c1, c2 = _bezier_controls(rng, a, b)
    return [_cubic(a, c1, c2, b, min_jerk(i / max(1, n - 1))) for i in range(n)]


def gen_bezier(
    rng: random.Random, start: Point, end: Point, duration_ms: int, fps: int, grid: float
) -> list[Tick]:
    n = num_steps(duration_ms, fps)
    overshoot = rng.random() < 0.3 and n >= 20
    if overshoot:
        dx, dy = end[0] - start[0], end[1] - start[1]
        dist = math.hypot(dx, dy) or 1.0
        d = rng.uniform(2, 8)
        peak = (
            end[0] + dx / dist * d + rng.uniform(-2, 2),
            end[1] + dy / dist * d + rng.uniform(-2, 2),
        )
        n1 = int(n * rng.uniform(0.82, 0.92))
        seg1 = _segment(rng, start, peak, n1)
        seg2 = _segment(rng, peak, end, n - n1)
        pts = seg1 + seg2[1:] + [end] * (n - len(seg1) - len(seg2) + 1)
    else:
        pts = _segment(rng, start, end, n)

    sigma = rng.uniform(0.2, 0.8)
    nx = correlated_noise(rng, n, sigma, phi=0.9)
    ny = correlated_noise(rng, n, sigma, phi=0.9)
    # fade the jitter out near the target (people steady the hand when aiming)
    out: list[Point] = []
    for i, (x, y) in enumerate(pts[:n]):
        fade = min(1.0, (n - 1 - i) / (0.1 * n))
        out.append((x + nx[i] * fade, y + ny[i] * fade))
    out[0], out[-1] = start, end
    return to_ticks(out, grid)


GENERATORS: dict[str, BotFn] = {
    "linear_bot": gen_linear,
    "noisy_bot": gen_noisy,
    "bezier_bot": gen_bezier,
}


# -------------------------------------------------------------- sampling
def sample_endpoints(rng: random.Random, args: argparse.Namespace) -> tuple[Point, Point]:
    g, m = args.grid, args.margin
    if args.endpoint_mode == "fixed":  # legacy: top-left -> bottom-right
        return (
            (rng.uniform(10, 50), rng.uniform(10, 50)),
            (rng.uniform(150, 190), rng.uniform(150, 190)),
        )
    while True:
        a = (rng.uniform(m, g - m), rng.uniform(m, g - m))
        b = (rng.uniform(m, g - m), rng.uniform(m, g - m))
        if math.hypot(b[0] - a[0], b[1] - a[1]) >= args.min_distance:
            return a, b


def sample_next_point(rng: random.Random, a: Point, args: argparse.Namespace) -> Point:
    """Target of the next move: anywhere on the grid, at least ``min_distance`` away."""
    g, m = args.grid, args.margin
    while True:
        b = (rng.uniform(m, g - m), rng.uniform(m, g - m))
        if math.hypot(b[0] - a[0], b[1] - a[1]) >= args.min_distance:
            return b


def sample_duration(rng: random.Random, a: Point, b: Point, args: argparse.Namespace) -> int:
    """Duration of one move follows distance / speed so speed is physically consistent."""
    dist = math.hypot(b[0] - a[0], b[1] - a[1])
    speed = rng.uniform(args.min_speed, args.max_speed)  # grid units / second
    ms = dist / speed * 1000.0
    return int(clamp(ms, args.min_duration, args.max_duration))


def sample_session_ms(rng: random.Random, args: argparse.Namespace) -> float:
    """Target session length, log-normal like the human sessions of CaptchaSolve30k."""
    ms = rng.lognormvariate(math.log(args.session_median_ms), args.session_sigma)
    return clamp(ms, args.min_session_ms, args.max_session_ms)


def generate_session(
    rng: random.Random, bot: str, args: argparse.Namespace, game: str = ""
) -> list[Tick]:
    """Pointer samples at ``sample_hz``: moves chained until the session reaches its length.

    Between moves the pointer rests, as when a person picks the next target, and the button is
    lifted with the game's :data:`LIFT_PROB`; a scripted ``linear_bot`` always rests for the
    same time.
    """
    lift_prob = LIFT_PROB.get(game, sum(LIFT_PROB.values()) / len(LIFT_PROB))
    gen = GENERATORS[bot]
    a, b = sample_endpoints(rng, args)
    # Fixed endpoints only make sense for one stroke, so that mode keeps the legacy session.
    if args.single_move or args.endpoint_mode == "fixed":
        return gen(rng, a, b, sample_duration(rng, a, b, args), args.sample_hz, args.grid)

    target_ms = sample_session_ms(rng, args)
    max_samples = int(args.max_session_ms / 1000.0 * args.sample_hz)
    samples: list[Tick] = []
    while True:
        move = gen(rng, a, b, sample_duration(rng, a, b, args), args.sample_hz, args.grid)
        # The button is held through a move: the lifts come from the rests alone, so the
        # number of clicks follows LIFT_PROB (noisy_bot's re-clicks stay in --single-move).
        move = [{**sample, "isDown": True} for sample in move]
        samples.extend(move[1:] if samples else move)  # a move starts where the last one ended
        if len(samples) / args.sample_hz * 1000.0 >= target_ms:
            # the last move may overrun the target; it never overruns the hard maximum
            return samples[:max_samples]
        if bot == "linear_bot":
            gap_ms = (args.min_gap + args.max_gap) / 2
        else:
            gap_ms = rng.uniform(args.min_gap, args.max_gap)
        rest = {**samples[-1], "isDown": rng.random() >= lift_prob}
        samples.extend(dict(rest) for _ in range(round(gap_ms / 1000.0 * args.sample_hz)))
        a, b = b, sample_next_point(rng, b, args)


def parse_mix(text: str) -> dict[str, float]:
    mix: dict[str, float] = {}
    for part in text.split(","):
        name, _, w = part.partition(":")
        name = name.strip()
        if name not in GENERATORS:
            raise argparse.ArgumentTypeError(f"unknown bot type '{name}'")
        mix[name] = float(w or 1)
    return mix


def generate_dataset(args: argparse.Namespace) -> list[Session]:
    if args.sample_hz <= 0 or args.tick_hz < args.sample_hz:
        raise ValueError("tick_hz must be at least sample_hz, and both must be positive")
    rng = random.Random(args.seed)
    names = list(args.bot_mix)
    weights = [args.bot_mix[k] for k in names]
    games = args.game_types.split(",")
    data: list[Session] = []
    for idx in range(args.num_samples):
        bot = rng.choices(names, weights)[0]
        game = rng.choice(games)
        samples = generate_session(rng, bot, args, game)
        ticks = to_physics_ticks(samples, args.sample_hz, args.tick_hz)
        data.append(
            {
                "index": idx,
                "gameType": game,
                "label": "bot",
                "botType": bot,
                "duration": round(len(ticks) / args.tick_hz * 1000),
                "tickHz": args.tick_hz,
                "physicsTickCount": len(ticks),
                "tickInputs": ticks,
            }
        )
    return data


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("-n", "--num-samples", type=int, default=100)
    p.add_argument("-o", "--output", default="synthetic_bot_dataset.jsonl")
    p.add_argument("--seed", type=int, default=None)
    p.add_argument(
        "--bot-mix",
        type=parse_mix,
        default={k: 1.0 for k in BOT_TYPES},
        help="e.g. linear_bot:1,noisy_bot:2,bezier_bot:3",
    )
    p.add_argument("--game-types", default=",".join(GAME_TYPES))
    p.add_argument(
        "--sample-hz",
        "--fps",
        dest="sample_hz",
        type=int,
        default=60,
        help="pointer sample rate (human pointer samples arrive at about 60 Hz)",
    )
    p.add_argument(
        "--tick-hz",
        type=int,
        default=240,
        help="physics tick rate of tickInputs, written to every record (CaptchaSolve30k: 240)",
    )
    p.add_argument("--grid", type=float, default=200)
    p.add_argument("--margin", type=float, default=5)
    p.add_argument("--min-distance", type=float, default=60)
    p.add_argument("--endpoint-mode", choices=["random", "fixed"], default="random")
    p.add_argument("--min-speed", type=float, default=80, help="grid units/s")
    p.add_argument("--max-speed", type=float, default=300, help="grid units/s")
    p.add_argument("--min-duration", type=int, default=500, help="ms, one move")
    p.add_argument("--max-duration", type=int, default=2500, help="ms, one move")
    # Session length: log-normal fit of 380 CaptchaSolve30k test sessions (median 9.1 s,
    # 5th-95th percentile 5.0-21.6 s, range 3.5-48.9 s).
    p.add_argument("--session-median-ms", type=float, default=9000)
    p.add_argument("--session-sigma", type=float, default=0.53, help="log-normal sigma")
    p.add_argument("--min-session-ms", type=float, default=3500)
    p.add_argument("--max-session-ms", type=float, default=50000)
    p.add_argument("--min-gap", type=int, default=100, help="ms, rest between moves")
    p.add_argument("--max-gap", type=int, default=600, help="ms, rest between moves")
    p.add_argument(
        "--single-move", action="store_true", help="legacy: one stroke per session, no chaining"
    )
    return p


def main(argv: Sequence[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    data = generate_dataset(args)
    with open(args.output, "w") as f:
        for rec in data:
            f.write(json.dumps(rec) + "\n")
    counts = Counter(r["botType"] for r in data)
    print(f"Wrote {len(data)} sessions to {args.output}: {dict(counts)}")


if __name__ == "__main__":
    main()
