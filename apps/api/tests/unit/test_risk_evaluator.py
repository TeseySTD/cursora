"""RiskEvaluator: rules + optional ML score -> score -> decision (pure)."""

import itertools
from dataclasses import replace

import pytest

from cursora_api.modules.risk.decision import AssessmentStage, Decision, severity
from cursora_api.modules.risk.evaluator import RiskEvaluator, RiskInputs, RuleHit, rules_score
from cursora_api.modules.risk.rules import default_rules

INITIAL, CHECKBOX, CHALLENGE = AssessmentStage
BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0"
HUMAN = {
    "duration_ms": 8000.0,
    "n_moves": 60.0,
    "n_clicks": 1.0,
    "straightness": 0.7,
    "speed_cv": 0.8,
}
CLEAN = RiskInputs(
    stage=INITIAL,
    user_agent=BROWSER_UA,
    accept_language="en",
    assessments_from_ip=1,
    webdriver=False,
    features=HUMAN,
)


@pytest.fixture
def evaluator() -> RiskEvaluator:
    return RiskEvaluator(default_rules())


def test_human_visitor_is_allowed_without_ml(evaluator: RiskEvaluator) -> None:
    result = evaluator.evaluate(CLEAN, sensitivity=50)

    assert result.score == 0.0
    assert result.decision is Decision.ALLOW
    assert result.hits == ()


def test_rules_alone_decide_without_an_ml_score(evaluator: RiskEvaluator) -> None:
    # NFR-2. webdriver 0.6 + bot_ua 0.5 -> clamped to 1.0 -> block.
    inputs = replace(CLEAN, user_agent="python-requests/2.32.3", webdriver=True)

    result = evaluator.evaluate(inputs, sensitivity=50)

    assert result.score == 1.0
    assert result.decision is Decision.BLOCK
    assert [hit.rule for hit in result.hits] == ["webdriver", "bot_ua"]


def test_score_is_the_clamped_sum_of_weights() -> None:
    hits = [RuleHit("a", 0.6), RuleHit("b", 0.5), RuleHit("c", 0.2)]

    assert rules_score([]) == 0.0
    assert rules_score(hits[1:]) == pytest.approx(0.7)
    assert rules_score(hits) == 1.0


def test_webdriver_alone_is_a_challenge_at_50(evaluator: RiskEvaluator) -> None:
    result = evaluator.evaluate(replace(CLEAN, webdriver=True), sensitivity=50)

    assert result.score == pytest.approx(0.6)
    assert result.decision is Decision.CHALLENGE


def test_ml_score_is_mixed_in_at_the_route_captcha(evaluator: RiskEvaluator) -> None:
    inputs = replace(CLEAN, stage=CHALLENGE, webdriver=True)

    result = evaluator.evaluate(inputs, sensitivity=50, ml_score=0.9)

    assert result.score == pytest.approx(0.6 * 0.6 + 0.4 * 0.9)


def test_ml_score_is_ignored_at_the_checkbox_stage(evaluator: RiskEvaluator) -> None:
    inputs = replace(CLEAN, stage=CHECKBOX, webdriver=True)

    result = evaluator.evaluate(inputs, sensitivity=50, ml_score=0.9)

    assert result.score == pytest.approx(0.6)


def test_ml_score_is_ignored_at_the_initial_stage(evaluator: RiskEvaluator) -> None:
    result = evaluator.evaluate(CLEAN, sensitivity=50, ml_score=0.9)

    assert result.score == 0.0


@pytest.mark.parametrize("ml_score", [-0.1, 1.1])
def test_ml_score_outside_0_to_1_is_rejected(evaluator: RiskEvaluator, ml_score: float) -> None:
    with pytest.raises(ValueError, match="ml_score"):
        evaluator.evaluate(CLEAN, sensitivity=50, ml_score=ml_score)


def test_same_inputs_give_the_same_result(evaluator: RiskEvaluator) -> None:
    inputs = replace(CLEAN, stage=CHECKBOX, accept_language=None, features={"n_moves": 2.0})

    first = evaluator.evaluate(inputs, sensitivity=37, ml_score=0.2)
    second = RiskEvaluator(default_rules()).evaluate(inputs, sensitivity=37, ml_score=0.2)

    assert first == second


def test_pending_challenge_is_never_allowed_on_reload(evaluator: RiskEvaluator) -> None:
    inputs = replace(CLEAN, challenge_pending=True)

    for sensitivity in (0, 50, 100):
        assert evaluator.evaluate(inputs, sensitivity=sensitivity).decision is Decision.CHALLENGE


def test_pending_challenge_can_pass_at_the_checkbox(evaluator: RiskEvaluator) -> None:
    inputs = replace(CLEAN, stage=CHECKBOX, challenge_pending=True)

    assert evaluator.evaluate(inputs, sensitivity=50).decision is Decision.ALLOW


def test_floor_never_lowers_a_stricter_decision(evaluator: RiskEvaluator) -> None:
    inputs = replace(CLEAN, challenge_pending=True, user_agent="curl/8.7.1", webdriver=True)

    assert evaluator.evaluate(inputs, sensitivity=50).decision is Decision.BLOCK


def _input_grid() -> list[RiskInputs]:
    return [
        RiskInputs(
            stage=stage,
            user_agent=user_agent,
            accept_language=language,
            assessments_from_ip=count,
            webdriver=driver,
            features=features,
            challenge_pending=pending,
        )
        for stage, user_agent, language, count, driver, features, pending in itertools.product(
            AssessmentStage,
            (BROWSER_UA, None),
            ("en", None),
            (1, 21),
            (False, True),
            (None, HUMAN, {"n_moves": 0.0, "n_clicks": 1.0, "duration_ms": 500.0}),
            (False, True),
        )
    ]


@pytest.mark.parametrize("ml_score", [None, 0.3])
def test_higher_sensitivity_is_never_more_lenient(
    evaluator: RiskEvaluator, ml_score: float | None
) -> None:
    for inputs in _input_grid():
        decisions = [
            severity(evaluator.evaluate(inputs, sensitivity=s, ml_score=ml_score).decision)
            for s in range(101)
        ]
        assert decisions == sorted(decisions), inputs
