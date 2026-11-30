"""Each risk rule on its own (MVP decisions, section 5): fires, at which stages, or not."""

from dataclasses import replace

import pytest

from cursora_api.modules.risk.decision import AssessmentStage, Decision
from cursora_api.modules.risk.evaluator import RiskInputs, Rule
from cursora_api.modules.risk.rules import (
    RULES,
    bot_ua,
    challenge_pending,
    constant_speed,
    default_rules,
    low_activity,
    no_accept_language,
    no_moves_before_click,
    rate,
    too_fast_page,
    too_straight,
    webdriver,
)

INITIAL, CHECKBOX, CHALLENGE = AssessmentStage
BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/142.0.0.0 Safari/537.36"
)
# A visitor who moved around the page like a person.
HUMAN_FEATURES = {
    "duration_ms": 8000.0,
    "n_moves": 60.0,
    "n_clicks": 1.0,
    "straightness": 0.7,
    "speed_cv": 0.8,
}
CLEAN = RiskInputs(
    stage=CHECKBOX,
    user_agent=BROWSER_UA,
    accept_language="uk-UA,uk;q=0.9",
    assessments_from_ip=1,
    webdriver=False,
    features=HUMAN_FEATURES,
)


def _fires(rule: Rule, inputs: RiskInputs, name: str) -> None:
    hit = rule(inputs)
    assert hit is not None
    assert (hit.rule, hit.weight, hit.floor) == (name, RULES[name].weight, RULES[name].floor)


def _with_features(**features: float) -> RiskInputs:
    return replace(CLEAN, features={**HUMAN_FEATURES, **features})


@pytest.mark.parametrize("rule", default_rules())
@pytest.mark.parametrize("stage", list(AssessmentStage))
def test_no_rule_fires_for_a_human_visitor(rule: Rule, stage: AssessmentStage) -> None:
    assert rule(replace(CLEAN, stage=stage)) is None


def test_decided_weights() -> None:
    weights = {name: spec.weight for name, spec in RULES.items()}
    assert weights == {
        "webdriver": 0.6,
        "bot_ua": 0.5,
        "no_accept_language": 0.2,
        "rate": 0.3,
        "low_activity": 0.25,
        "no_moves_before_click": 0.4,
        "too_straight": 0.3,
        "constant_speed": 0.2,
        "too_fast_page": 0.3,
        "challenge_pending": 0.0,
    }


def test_webdriver() -> None:
    _fires(webdriver, replace(CLEAN, webdriver=True), "webdriver")


@pytest.mark.parametrize(
    "user_agent",
    [
        None,
        "",
        "  ",
        "python-requests/2.32.3",
        "curl/8.7.1",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 HeadlessChrome/142.0.0.0",
        "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
        "Mozilla/5.0 Playwright",
    ],
)
def test_bot_ua(user_agent: str | None) -> None:
    _fires(bot_ua, replace(CLEAN, user_agent=user_agent), "bot_ua")


@pytest.mark.parametrize("accept_language", [None, ""])
def test_no_accept_language(accept_language: str | None) -> None:
    _fires(
        no_accept_language, replace(CLEAN, accept_language=accept_language), "no_accept_language"
    )


@pytest.mark.parametrize(("assessments", "fires"), [(20, False), (21, True)])
def test_rate(assessments: int, fires: bool) -> None:
    inputs = replace(CLEAN, assessments_from_ip=assessments)

    if fires:
        _fires(rate, inputs, "rate")
    else:
        assert rate(inputs) is None


@pytest.mark.parametrize(("moves", "fires"), [(4, True), (5, False)])
def test_low_activity(moves: float, fires: bool) -> None:
    inputs = _with_features(n_moves=moves)

    if fires:
        _fires(low_activity, inputs, "low_activity")
    else:
        assert low_activity(inputs) is None


def test_no_moves_before_click_only_at_the_checkbox() -> None:
    inputs = _with_features(n_moves=0, n_clicks=1)

    _fires(no_moves_before_click, inputs, "no_moves_before_click")
    assert no_moves_before_click(replace(inputs, stage=INITIAL)) is None
    assert no_moves_before_click(_with_features(n_moves=0, n_clicks=0)) is None


@pytest.mark.parametrize("stage", [CHECKBOX, CHALLENGE])
def test_too_straight_after_the_checkbox(stage: AssessmentStage) -> None:
    inputs = replace(_with_features(n_moves=10, straightness=0.99), stage=stage)

    _fires(too_straight, inputs, "too_straight")
    assert too_straight(replace(inputs, stage=INITIAL)) is None
    # Too few moves to tell.
    assert too_straight(replace(_with_features(n_moves=9, straightness=0.99), stage=stage)) is None


@pytest.mark.parametrize("stage", [CHECKBOX, CHALLENGE])
def test_constant_speed_after_the_checkbox(stage: AssessmentStage) -> None:
    inputs = replace(_with_features(n_moves=10, speed_cv=0.05), stage=stage)

    _fires(constant_speed, inputs, "constant_speed")
    assert constant_speed(replace(inputs, stage=INITIAL)) is None
    assert constant_speed(replace(_with_features(n_moves=9, speed_cv=0.05), stage=stage)) is None


def test_too_fast_page_only_at_the_checkbox() -> None:
    inputs = _with_features(duration_ms=999)

    _fires(too_fast_page, inputs, "too_fast_page")
    assert too_fast_page(replace(inputs, stage=CHALLENGE)) is None
    assert too_fast_page(_with_features(duration_ms=1000)) is None


def test_behavioural_rules_stay_silent_without_features() -> None:
    inputs = replace(CLEAN, features=None)

    for rule in (low_activity, no_moves_before_click, too_straight, constant_speed, too_fast_page):
        assert rule(inputs) is None


def test_missing_feature_counts_as_zero() -> None:
    inputs = replace(CLEAN, features={})

    _fires(low_activity, inputs, "low_activity")
    _fires(too_fast_page, inputs, "too_fast_page")


def test_challenge_pending_floors_only_the_initial_stage() -> None:
    inputs = replace(CLEAN, stage=INITIAL, challenge_pending=True)

    _fires(challenge_pending, inputs, "challenge_pending")
    assert RULES["challenge_pending"].floor is Decision.CHALLENGE
    # The checkbox is how a pending session moves on.
    assert challenge_pending(replace(inputs, stage=CHECKBOX)) is None
