# Synthetic bot trajectory generator

CaptchaSolve30k contains only human sessions, so `generate_bot_dataset.py`
creates labelled bot sessions for training a human-vs-bot model.

## Output format

JSONL, one session per line (same fields as the dataset):

```json
{"index": 0, "gameType": "sheep-herding", "label": "bot", "botType": "bezier_bot",
 "duration": 9150, "tickHz": 240, "physicsTickCount": 2196,
 "tickInputs": [{"x": 43.5, "y": 25.89, "isDown": true, "sampleIndex": 0}, ...]}
```

- Grid is 200x200; coordinates are clamped to it and rounded to 2 decimals.
- `tickInputs` are physics ticks at `tickHz` (`--tick-hz`, default 240, as in CaptchaSolve30k):
  tick `i` happens at `i / tickHz` s, and `physicsTickCount = len(tickInputs) ≈ duration / 1000 * tickHz`.
- The generator samples the pointer at `--sample-hz` (default 60). Each sample is held over the
  following ticks and numbered by `sampleIndex`, as in the dataset. In CaptchaSolve30k the raw
  `inputStream` is 1000 Hz, but its `tickInputs` show a new sample about 60 times a second, so
  the 60 Hz default matches what `tickInputs` look like. It does not match the raw stream.
  Feature extraction (`cursora_features.trajectory_features`) resamples both to one common rate.
- `label` is always `"bot"`; `botType` holds the bot type.

## Bot types (increasing realism)

| botType      | Behaviour                                                                                                                                                                                                              |
| ------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `linear_bot` | Straight line from start to end at constant speed. No noise, no pauses, button always down.                                                                                                                            |
| `noisy_bot`  | Straight scripted path + correlated (AR(1)) noise, 0-3 random pauses where the cursor holds still, occasional short button lift during a pause (one-stroke sessions only: `--single-move` or `--endpoint-mode fixed`). |
| `bezier_bot` | Cubic Bezier path with random curvature, minimum-jerk (bell-shaped) speed profile, correlated jitter that fades near the target, and a 30% chance of overshoot-and-correct.                                            |

A session chains several moves, as when a bot solves the whole game: after each move the pointer
rests (`--min-gap` to `--max-gap` ms; a fixed rest for `linear_bot`), then the next move goes to
a new random target. The button is held through each move and lifted in a rest with a per-game
chance (`LIFT_PROB`: sheep-herding 0.40, thread-the-needle 0.008, polygon-stacking 0.31), fitted
so bots release the button as often as humans of the same game (2000 CaptchaSolve30k test
sessions: 3.77, 0.07 and 2.94 releases per session). Lifting after every move gave bots about
9.5 clicks per session against 2.2 for humans, so the click count alone separated them
(CAPTHCA-60). Moves are added until the session reaches a
target length drawn from a log-normal fit of the human sessions (380 CaptchaSolve30k test
sessions: median 9.1 s, 5th-95th percentile 5.0-21.6 s, range 3.5-48.9 s), so session length
does not tell bots from humans. With the default chained sessions, the feature window drops
no bots (CAPTHCA-58). Sessions are capped at `--max-session-ms`, so the last move may be cut
short.

Within a move, start/end points are random by default; the move's duration is derived from
distance and a random speed (so speed is consistent with distance). `--single-move` (and
`--endpoint-mode fixed`, which implies it) keeps the old one-stroke sessions of 0.5-2.5 s. The
feature window can exclude many of those, so do not use that mode for training.

## Run

From the repo root (works in cmd, PowerShell and bash):

```sh
uv run --package cursora-ml python -m cursora_ml.bot_generator.generate_bot_dataset -n 3000 --seed 42 -o ml/data/bots.jsonl
uv run --package cursora-ml python -m cursora_ml.bot_generator.generate_bot_dataset -n 9000 --bot-mix linear_bot:1,noisy_bot:1,bezier_bot:1 -o ml/data/bots.jsonl
uv run --package cursora-ml python -m cursora_ml.bot_generator.generate_bot_dataset -n 100 --endpoint-mode fixed -o ml/data/bots_fixed.jsonl
```

`ml/data/` is gitignored, so generated datasets are never committed; use the
same `--seed` to reproduce a file. The last command is the legacy mode
(every bot goes top-left to bottom-right).

Tests: `uv run --package cursora-ml pytest ml`

Options: `-n/--num-samples`, `-o/--output`, `--seed`, `--bot-mix`, `--game-types`,
`--sample-hz` (alias `--fps`), `--tick-hz`, `--grid`, `--margin`, `--min-distance`,
`--endpoint-mode {random,fixed}`, `--min-speed`, `--max-speed`, `--min-duration`,
`--max-duration` (one move), `--session-median-ms`, `--session-sigma`, `--min-session-ms`,
`--max-session-ms`, `--min-gap`, `--max-gap`, `--single-move`.
Uses only the Python standard library.

## Notes for training

- Session length and tick rate are calibrated against the human sessions; start/end points
  are not yet, so check them before relying on position features.
- Evaluate per bot type, and hold out one type to test generalisation.
