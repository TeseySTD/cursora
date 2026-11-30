"""Sensitivity 0-100 -> decision thresholds (BR-27; values are OQ-17 placeholders)."""

from itertools import pairwise

import pytest

from cursora_api.modules.risk.decision import Decision, severity
from cursora_api.modules.risk.sensitivity import (
    DEFAULT_SENSITIVITY,
    SENSITIVITY_MAX,
    SENSITIVITY_MIN,
    decision_for,
    thresholds,
)

EVERY_SENSITIVITY = range(SENSITIVITY_MIN, SENSITIVITY_MAX + 1)


@pytest.mark.parametrize(
    ("score", "decision"),
    [(0.10, Decision.ALLOW), (0.55, Decision.CHALLENGE), (0.95, Decision.BLOCK)],
)
def test_capthca_18_examples_at_sensitivity_50(score: float, decision: Decision) -> None:
    assert decision_for(score, 50) is decision


def test_zone_edges_belong_to_the_stricter_decision() -> None:
    limits = thresholds(50)

    assert decision_for(limits.challenge, 50) is Decision.CHALLENGE
    assert decision_for(limits.block, 50) is Decision.BLOCK


def test_challenge_threshold_is_below_block_threshold_everywhere() -> None:
    for sensitivity in EVERY_SENSITIVITY:
        limits = thresholds(sensitivity)
        assert 0.0 <= limits.challenge < limits.block <= 1.0, sensitivity


def test_higher_sensitivity_never_raises_a_threshold() -> None:
    for lower, higher in pairwise(EVERY_SENSITIVITY):
        assert thresholds(higher).challenge <= thresholds(lower).challenge
        assert thresholds(higher).block <= thresholds(lower).block


def test_higher_sensitivity_is_never_more_lenient() -> None:
    for score in [step / 100 for step in range(101)]:
        decisions = [severity(decision_for(score, s)) for s in EVERY_SENSITIVITY]
        assert decisions == sorted(decisions), score


@pytest.mark.parametrize("sensitivity", [-1, 101])
def test_sensitivity_outside_the_range_is_rejected(sensitivity: int) -> None:
    with pytest.raises(ValueError, match="sensitivity must be 0-100"):
        thresholds(sensitivity)


def test_default_sensitivity_is_in_range() -> None:
    assert SENSITIVITY_MIN <= DEFAULT_SENSITIVITY <= SENSITIVITY_MAX
