"""Sensitivity 0-100 -> decision thresholds (BR-27, MVP decisions section 5)."""

from itertools import pairwise

import pytest

from cursora_api.modules.risk.decision import AssessmentStage, Decision, severity
from cursora_api.modules.risk.sensitivity import (
    SENSITIVITY_DEFAULT,
    SENSITIVITY_MAX,
    SENSITIVITY_MIN,
    decision_for,
    thresholds,
)

EVERY_SENSITIVITY = range(SENSITIVITY_MIN, SENSITIVITY_MAX + 1)


@pytest.mark.parametrize(
    ("sensitivity", "challenge", "block"), [(0, 0.60, 0.95), (50, 0.30, 0.825), (100, 0.0, 0.70)]
)
def test_decided_thresholds(sensitivity: int, challenge: float, block: float) -> None:
    assert thresholds(sensitivity) == pytest.approx((challenge, block))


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


def test_still_visitor_is_challenged_only_at_high_sensitivity() -> None:
    # low_activity alone (0.25) is allowed at 50 (challenge_at 0.30), challenged from 59.
    assert decision_for(0.25, 50) is Decision.ALLOW
    assert decision_for(0.25, 58) is Decision.ALLOW
    assert decision_for(0.25, 59) is Decision.CHALLENGE


def test_sensitivity_100_challenges_everyone_below_the_block_threshold() -> None:
    assert decision_for(0.0, 100) is Decision.CHALLENGE
    assert decision_for(0.0, 100, AssessmentStage.CHECKBOX) is Decision.CHALLENGE
    assert decision_for(0.70, 100) is Decision.BLOCK


def test_challenge_stage_uses_the_block_threshold_only() -> None:
    assert decision_for(0.0, 100, AssessmentStage.CHALLENGE) is Decision.ALLOW
    assert decision_for(0.69, 100, AssessmentStage.CHALLENGE) is Decision.ALLOW
    assert decision_for(0.70, 100, AssessmentStage.CHALLENGE) is Decision.BLOCK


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


def test_default_sensitivity_is_50() -> None:
    assert SENSITIVITY_DEFAULT == 50
