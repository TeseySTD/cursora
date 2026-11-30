"""RiskEvaluator: rules + optional ML score -> score -> decision (pure)."""

import itertools
from dataclasses import replace

import pytest

from cursora_api.modules.risk.decision import Decision, severity
from cursora_api.modules.risk.evaluator import RiskEvaluator, RiskInputs, combine
from cursora_api.modules.risk.rules import RULES, default_rules

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/142.0.0.0 Safari/537.36"
)
CLEAN = RiskInputs(
    challenge_pending=False,
    user_agent=BROWSER_UA,
    missing_browser_headers=frozenset(),
    sessions_from_ip=1,
    sessions_from_network=1,
    webdriver=False,
    rejected_signal_batches=0,
)


@pytest.fixture
def evaluator() -> RiskEvaluator:
    return RiskEvaluator(default_rules())


def test_clean_session_is_allowed_without_ml(evaluator: RiskEvaluator) -> None:
    result = evaluator.evaluate(CLEAN, sensitivity=50)

    assert result.score == 0.0
    assert result.decision is Decision.ALLOW
    assert result.hits == ()


def test_rules_alone_decide_without_an_ml_score(evaluator: RiskEvaluator) -> None:
    # NFR-2: a decision from the rules alone, here a block.
    inputs = replace(CLEAN, user_agent="python-requests/2.32.3", webdriver=True)

    result = evaluator.evaluate(inputs, sensitivity=50)

    assert result.decision is Decision.BLOCK
    assert {hit.rule for hit in result.hits} == {"automation_user_agent", "webdriver"}


def test_ml_score_raises_the_score(evaluator: RiskEvaluator) -> None:
    without = evaluator.evaluate(CLEAN, sensitivity=50)
    with_ml = evaluator.evaluate(CLEAN, sensitivity=50, ml_score=0.6)

    assert with_ml.score == pytest.approx(0.6)
    assert with_ml.score > without.score
    assert with_ml.decision is Decision.CHALLENGE


@pytest.mark.parametrize("ml_score", [-0.1, 1.1])
def test_ml_score_outside_0_to_1_is_rejected(evaluator: RiskEvaluator, ml_score: float) -> None:
    with pytest.raises(ValueError, match="ml_score"):
        evaluator.evaluate(CLEAN, sensitivity=50, ml_score=ml_score)


def test_same_inputs_give_the_same_result(evaluator: RiskEvaluator) -> None:
    inputs = replace(CLEAN, missing_browser_headers=frozenset({"sec-fetch-mode"}), webdriver=True)

    first = evaluator.evaluate(inputs, sensitivity=37, ml_score=0.2)
    second = RiskEvaluator(default_rules()).evaluate(inputs, sensitivity=37, ml_score=0.2)

    assert first == second


def test_scripted_client_scores_higher_than_a_browser(evaluator: RiskEvaluator) -> None:
    scripted = replace(CLEAN, user_agent="python-requests/2.32")

    assert (
        evaluator.evaluate(scripted, sensitivity=50).score
        > evaluator.evaluate(CLEAN, sensitivity=50).score
    )


def test_webdriver_scores_higher(evaluator: RiskEvaluator) -> None:
    assert (
        evaluator.evaluate(replace(CLEAN, webdriver=True), sensitivity=50).score
        > evaluator.evaluate(CLEAN, sensitivity=50).score
    )


def test_weak_signs_add_up(evaluator: RiskEvaluator) -> None:
    one = replace(CLEAN, rejected_signal_batches=1)
    two = replace(one, missing_browser_headers=frozenset({"accept-language"}))

    score_one = evaluator.evaluate(one, sensitivity=50).score
    score_two = evaluator.evaluate(two, sensitivity=50).score

    assert score_one == pytest.approx(RULES["rejected_signal_batches"].score)
    assert score_two > max(score_one, RULES["missing_browser_headers"].score)


def test_combine_is_a_noisy_or() -> None:
    assert combine([]) == 0.0
    assert combine([0.5, 0.5]) == pytest.approx(0.75)
    assert combine([1.0, 0.1]) == 1.0


def test_fifth_session_from_one_ip_is_challenged_even_at_sensitivity_0(
    evaluator: RiskEvaluator,
) -> None:
    result = evaluator.evaluate(replace(CLEAN, sessions_from_ip=5), sensitivity=0)

    assert result.decision is Decision.CHALLENGE


def test_busy_network_is_challenged_even_at_sensitivity_0(evaluator: RiskEvaluator) -> None:
    result = evaluator.evaluate(replace(CLEAN, sessions_from_network=101), sensitivity=0)

    assert result.decision is Decision.CHALLENGE


def test_exhausted_attempts_are_blocked_at_any_sensitivity(evaluator: RiskEvaluator) -> None:
    inputs = replace(CLEAN, failed_challenge_attempts=5)

    for sensitivity in (0, 50, 100):
        assert evaluator.evaluate(inputs, sensitivity=sensitivity).decision is Decision.BLOCK


def test_pending_challenge_is_never_allowed(evaluator: RiskEvaluator) -> None:
    inputs = replace(CLEAN, challenge_pending=True)

    for sensitivity in (0, 50, 100):
        assert evaluator.evaluate(inputs, sensitivity=sensitivity).decision is Decision.CHALLENGE


def test_floor_never_lowers_a_stricter_decision(evaluator: RiskEvaluator) -> None:
    inputs = replace(
        CLEAN, challenge_pending=True, user_agent="curl/8.7.1", webdriver=True, sessions_from_ip=9
    )

    assert evaluator.evaluate(inputs, sensitivity=50).decision is Decision.BLOCK


def _input_grid() -> list[RiskInputs]:
    return [
        RiskInputs(
            challenge_pending=pending,
            user_agent=user_agent,
            missing_browser_headers=missing,
            sessions_from_ip=from_ip,
            sessions_from_network=from_ip,
            webdriver=driver,
            rejected_signal_batches=rejected,
            failed_challenge_attempts=attempts,
        )
        for pending, user_agent, missing, from_ip, driver, rejected, attempts in itertools.product(
            (False, True),
            (BROWSER_UA, None, "okhttp/4.12"),
            (frozenset(), frozenset({"accept-language"})),
            (1, 5),
            (False, True),
            (0, 2),
            (0, 5),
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
