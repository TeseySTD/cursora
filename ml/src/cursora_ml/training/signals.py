"""CaptchaSolve30k-style records (humans and generator bots) -> widget ``Signal`` lists.

The model is trained on ``cursora_features.extract_features`` output, so the training sessions
must look like what the widget sends (docs/mvp-decisions.md, section 3): ``move`` signals sampled
no more often than the widget samples them, and a ``click`` where the button is released.
"""

from collections.abc import Mapping
from typing import Any

MOVE_INTERVAL_MS = 50.0
"""The widget's ``DEFAULT_MOVE_INTERVAL_MS`` (``apps/widget/src/lib/signals/collector.ts``): a
move closer than this to the last recorded one is dropped. Keep the two in sync."""

type Signal = dict[str, Any]


def record_to_signals(record: Mapping[str, Any], *, tick_hz: float) -> list[Signal]:
    """The signals the widget would have sent for ``record``'s pointer ticks.

    Ticks repeating the same raw sample (``sampleIndex``) are one sample; a tick without
    ``sampleIndex`` is its own sample. Samples before the pointer first enters the grid
    (position 0, 0) are skipped. ``pointermove`` fires only when the position changes, and the
    widget keeps at most one move per :data:`MOVE_INTERVAL_MS`. ``click`` fires on release.

    No ``env`` signal is produced: the datasets have no browser environment, so ``webdriver``
    is 0 for every training session.
    """
    pointer = "touch" if record.get("touchscreen") else "mouse"
    signals: list[Signal] = []
    last_index: object = object()
    last_position: tuple[float, float] | None = None
    last_move_t = -float("inf")
    was_down = False

    for i, tick in enumerate(record["tickInputs"]):
        index = tick.get("sampleIndex", i)
        if index == last_index:
            continue
        last_index = index
        t = i / tick_hz * 1000.0
        x, y = float(tick["x"]), float(tick["y"])
        if last_position is None and not (x or y):
            continue
        down = bool(tick.get("isDown", False))

        if (x, y) != last_position and t - last_move_t >= MOVE_INTERVAL_MS:
            signals.append({"type": "move", "t": t, "x": x, "y": y, "pointer": pointer})
            last_move_t = t
        if was_down and not down:
            signals.append(
                {"type": "click", "t": t, "x": x, "y": y, "button": 0, "pointer": pointer}
            )
        last_position, was_down = (x, y), down

    return signals
