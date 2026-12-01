"""Per-site sensitivity (0-100) and the decision thresholds it sets (MVP decisions, section 5).

A higher sensitivity needs fewer suspicious signs for a challenge or a block (BR-27): both
thresholds fall as it rises, so it is never more lenient. At 100 the challenge threshold is 0, so
every visitor is challenged. The challenge threshold stays below the block threshold everywhere.
"""

from typing import NamedTuple

from cursora_api.modules.risk.decision import AssessmentStage, Decision

SENSITIVITY_MIN = 0
SENSITIVITY_MAX = 100
SENSITIVITY_DEFAULT = 50


class Thresholds(NamedTuple):
    """Score at which a session is challenged, and at which it is blocked."""

    challenge: float
    block: float


def thresholds(sensitivity: int) -> Thresholds:
    """``challenge_at = 0.60 * (1 - s/100)`` and ``block_at = 0.95 - 0.25 * s/100``.

    Raises ``ValueError`` outside 0-100; the ``sites`` table enforces the same range.
    """
    if not SENSITIVITY_MIN <= sensitivity <= SENSITIVITY_MAX:
        raise ValueError(
            f"sensitivity must be {SENSITIVITY_MIN}-{SENSITIVITY_MAX}, got {sensitivity}"
        )
    fraction = sensitivity / 100
    return Thresholds(challenge=0.60 * (1 - fraction), block=0.95 - 0.25 * fraction)


def decision_for(score: float, sensitivity: int, stage: AssessmentStage | None = None) -> Decision:
    """``block`` from the block threshold, ``challenge`` from the challenge threshold, else
    ``allow``.

    At the ``challenge`` stage the visitor has just passed the route, so only the block threshold
    applies: otherwise sensitivity 100 would challenge again forever.
    """
    limits = thresholds(sensitivity)
    if score >= limits.block:
        return Decision.BLOCK
    if stage is AssessmentStage.CHALLENGE:
        return Decision.ALLOW
    if score >= limits.challenge:
        return Decision.CHALLENGE
    return Decision.ALLOW
