"""Risk rules: pure functions of ``RiskInputs`` that return a ``RuleHit`` or None.

The rule set, weights and stages are decided in docs/mvp-decisions.md, section 5. Rules are
internal: site administrators and visitors never see or edit them (BR-11, BR-28). Every number
the rules use is in this module.
"""

import re
from dataclasses import dataclass

from cursora_api.modules.risk.decision import AssessmentStage, Decision
from cursora_api.modules.risk.evaluator import RiskInputs, Rule, RuleHit

ALL_STAGES = frozenset(AssessmentStage)
CHECKBOX = frozenset({AssessmentStage.CHECKBOX})
AFTER_CHECKBOX = frozenset({AssessmentStage.CHECKBOX, AssessmentStage.CHALLENGE})


@dataclass(frozen=True, slots=True)
class RuleSpec:
    """How much a rule adds to the score, at which stages it applies, and the least strict
    decision it allows."""

    weight: float
    stages: frozenset[AssessmentStage]
    floor: Decision | None = None


RULES: dict[str, RuleSpec] = {
    "webdriver": RuleSpec(0.6, ALL_STAGES),
    "bot_ua": RuleSpec(0.5, ALL_STAGES),
    "no_accept_language": RuleSpec(0.2, ALL_STAGES),
    "rate": RuleSpec(0.3, ALL_STAGES),
    "low_activity": RuleSpec(0.25, ALL_STAGES),
    "no_moves_before_click": RuleSpec(0.4, CHECKBOX),
    "too_straight": RuleSpec(0.3, AFTER_CHECKBOX),
    "constant_speed": RuleSpec(0.2, AFTER_CHECKBOX),
    "too_fast_page": RuleSpec(0.3, CHECKBOX),
    # Not in the MVP table: a session waiting for its check cannot skip it by reloading the
    # page, because a new initial assessment never lets it through (BR-10, BR-13). The checkbox
    # and the CAPTCHA are what move it on.
    "challenge_pending": RuleSpec(0.0, frozenset({AssessmentStage.INITIAL}), Decision.CHALLENGE),
}

BOT_USER_AGENT = re.compile(
    r"headless|bot|crawl|spider|curl|python|selenium|playwright|puppeteer|phantom", re.IGNORECASE
)
# More than this many assessments from one IP hash within RATE_WINDOW_S fire the rate rule.
RATE_MAX_ASSESSMENTS = 20
RATE_WINDOW_S = 60
LOW_ACTIVITY_MOVES = 5
# too_straight and constant_speed need this many moves to mean anything.
STEADY_MIN_MOVES = 10
STRAIGHTNESS_MAX = 0.98
SPEED_CV_MIN = 0.1
FAST_PAGE_MS = 1000


def _hit(rule: str, inputs: RiskInputs) -> RuleHit | None:
    """The hit of a rule whose condition holds, if the rule applies at the inputs' stage."""
    spec = RULES[rule]
    if inputs.stage not in spec.stages:
        return None
    return RuleHit(rule=rule, weight=spec.weight, floor=spec.floor)


def _feature(inputs: RiskInputs, name: str) -> float | None:
    """A behavioural feature, None while features cannot be computed (missing ones are 0)."""
    return None if inputs.features is None else inputs.features.get(name, 0.0)


def webdriver(inputs: RiskInputs) -> RuleHit | None:
    return _hit("webdriver", inputs) if inputs.webdriver else None


def bot_ua(inputs: RiskInputs) -> RuleHit | None:
    user_agent = (inputs.user_agent or "").strip()
    if not user_agent or BOT_USER_AGENT.search(user_agent):
        return _hit("bot_ua", inputs)
    return None


def no_accept_language(inputs: RiskInputs) -> RuleHit | None:
    return _hit("no_accept_language", inputs) if not inputs.accept_language else None


def rate(inputs: RiskInputs) -> RuleHit | None:
    if inputs.assessments_from_ip > RATE_MAX_ASSESSMENTS:
        return _hit("rate", inputs)
    return None


def low_activity(inputs: RiskInputs) -> RuleHit | None:
    moves = _feature(inputs, "n_moves")
    if moves is not None and moves < LOW_ACTIVITY_MOVES:
        return _hit("low_activity", inputs)
    return None


def no_moves_before_click(inputs: RiskInputs) -> RuleHit | None:
    moves, clicks = _feature(inputs, "n_moves"), _feature(inputs, "n_clicks")
    if moves is not None and clicks is not None and moves == 0 and clicks > 0:
        return _hit("no_moves_before_click", inputs)
    return None


def _steady(inputs: RiskInputs) -> bool:
    moves = _feature(inputs, "n_moves")
    return moves is not None and moves >= STEADY_MIN_MOVES


def too_straight(inputs: RiskInputs) -> RuleHit | None:
    straightness = _feature(inputs, "straightness")
    if _steady(inputs) and straightness is not None and straightness > STRAIGHTNESS_MAX:
        return _hit("too_straight", inputs)
    return None


def constant_speed(inputs: RiskInputs) -> RuleHit | None:
    speed_cv = _feature(inputs, "speed_cv")
    if _steady(inputs) and speed_cv is not None and speed_cv < SPEED_CV_MIN:
        return _hit("constant_speed", inputs)
    return None


def too_fast_page(inputs: RiskInputs) -> RuleHit | None:
    duration = _feature(inputs, "duration_ms")
    if duration is not None and duration < FAST_PAGE_MS:
        return _hit("too_fast_page", inputs)
    return None


def challenge_pending(inputs: RiskInputs) -> RuleHit | None:
    return _hit("challenge_pending", inputs) if inputs.challenge_pending else None


def default_rules() -> tuple[Rule, ...]:
    """Every rule of the MVP rule set."""
    return (
        webdriver,
        bot_ua,
        no_accept_language,
        rate,
        low_activity,
        no_moves_before_click,
        too_straight,
        constant_speed,
        too_fast_page,
        challenge_pending,
    )
