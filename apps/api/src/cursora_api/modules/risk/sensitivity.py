"""Per-site sensitivity (0-100) and the decision thresholds it sets (MVP decisions, section 5).

A higher sensitivity needs fewer suspicious signs for a challenge or a block (BR-27): both
thresholds fall as it rises, so it is never more lenient, and the challenge threshold stays below
the block threshold everywhere.
"""

from typing import NamedTuple

from cursora_api.modules.risk.decision import Decision

SENSITIVITY_MIN = 0
SENSITIVITY_MAX = 100
SENSITIVITY_DEFAULT = 50


class Thresholds(NamedTuple):
    """Score at which a session is challenged, and at which it is blocked."""

    challenge: float
    block: float


def thresholds(sensitivity: int) -> Thresholds:
    """``challenge_at = 0.60 - 0.40 * s/100`` and ``block_at = 0.95 - 0.25 * s/100``.

    Raises ``ValueError`` outside 0-100; the ``sites`` table enforces the same range.
    """
    if not SENSITIVITY_MIN <= sensitivity <= SENSITIVITY_MAX:
        raise ValueError(
            f"sensitivity must be {SENSITIVITY_MIN}-{SENSITIVITY_MAX}, got {sensitivity}"
        )
    fraction = sensitivity / 100
    return Thresholds(challenge=0.60 - 0.40 * fraction, block=0.95 - 0.25 * fraction)


def decision_for(score: float, sensitivity: int) -> Decision:
    """``block`` from the block threshold, ``challenge`` from the challenge threshold, else
    ``allow``."""
    limits = thresholds(sensitivity)
    if score >= limits.block:
        return Decision.BLOCK
    if score >= limits.challenge:
        return Decision.CHALLENGE
    return Decision.ALLOW
