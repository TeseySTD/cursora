"""CaptchaSolve30k-style records (humans and generator bots) -> widget ``Signal`` lists.

The model is trained on ``cursora_features.extract_features`` output, so the training sessions
must look like what the widget sends (docs/mvp-decisions.md, section 3): ``move`` signals sampled
no more often than the widget samples them, and a ``click`` where the button is released.
"""

from collections.abc import Mapping
from typing import Any

from cursora_features.extract import MOVE_INTERVAL_MS

type Signal = dict[str, Any]


def record_to_signals(record: Mapping[str, Any], *, tick_hz: float) -> list[Signal]:
    """The signals the widget would have sent for ``record``'s pointer ticks.

    Ticks repeating the same raw sample (``sampleIndex``) are one sample; a tick without
    ``sampleIndex`` is its own sample. Samples before the pointer first enters the grid
    (position 0, 0) are skipped. ``pointermove`` fires only when the position changes, and the
    widget keeps at most one move per :data:`MOVE_INTERVAL_MS`. ``click`` fires on release.

    The widget sends an ``env`` signal when collection starts, so ``duration_ms`` at serving
    time runs from the page start. The record's first tick (the start of the game) stands in for
    it: a minimal ``env`` signal at ``t = 0``. The datasets have no browser environment, so its
    ``webdriver`` is false and no other environment field is invented.
    """
    pointer = "touch" if record.get("touchscreen") else "mouse"
    signals: list[Signal] = [{"type": "env", "t": 0.0, "webdriver": False}]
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
