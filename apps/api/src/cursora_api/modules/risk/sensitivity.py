"""Per-site sensitivity (0-100) and the decision thresholds it sets.

A higher sensitivity needs fewer suspicious signs for a challenge or a block (BR-27): both
thresholds fall as it rises, so it is never more lenient, and the challenge threshold stays below
the block threshold everywhere.

TODO(team): the thresholds per sensitivity and the default sensitivity (OQ-17). The values below
are placeholders: a linear mapping whose zones at sensitivity 50 contain the CAPTHCA-18 examples
(0.10 allow, 0.55 challenge, 0.95 block).
"""

from typing import NamedTuple

from cursora_api.modules.risk.decision import Decision

SENSITIVITY_MIN = 0
SENSITIVITY_MAX = 100

# Used for a site whose administrator has not set a sensitivity. Placeholder: the reference
# point of the team's requirements page. TODO(team): default sensitivity (OQ-17).
DEFAULT_SENSITIVITY = 50

# Thresholds at sensitivity 0 and at 100, interpolated linearly in between (placeholders, OQ-17).
CHALLENGE_THRESHOLD_RANGE = (0.80, 0.20)
BLOCK_THRESHOLD_RANGE = (0.98, 0.80)


class Thresholds(NamedTuple):
    """Score at which a session is challenged, and at which it is blocked."""

    challenge: float
    block: float


def _interpolate(ends: tuple[float, float], fraction: float) -> float:
    at_min, at_max = ends
    return at_min + (at_max - at_min) * fraction


def thresholds(sensitivity: int) -> Thresholds:
    """The challenge and block thresholds at ``sensitivity``.

    Raises ``ValueError`` outside 0-100; the ``sites`` table enforces the same range.
    """
    if not SENSITIVITY_MIN <= sensitivity <= SENSITIVITY_MAX:
        raise ValueError(
            f"sensitivity must be {SENSITIVITY_MIN}-{SENSITIVITY_MAX}, got {sensitivity}"
        )
    fraction = (sensitivity - SENSITIVITY_MIN) / (SENSITIVITY_MAX - SENSITIVITY_MIN)
    return Thresholds(
        challenge=_interpolate(CHALLENGE_THRESHOLD_RANGE, fraction),
        block=_interpolate(BLOCK_THRESHOLD_RANGE, fraction),
    )


def decision_for(score: float, sensitivity: int) -> Decision:
    """The decision for a risk score at ``sensitivity``: below the challenge threshold
    ``allow``, from it up to the block threshold ``challenge``, from the block threshold
    ``block``."""
    limits = thresholds(sensitivity)
    if score >= limits.block:
        return Decision.BLOCK
    if score >= limits.challenge:
        return Decision.CHALLENGE
    return Decision.ALLOW
