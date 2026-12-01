"""RiskEvaluator: the core of the Risk Engine."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

# Re-exported: the enums are part of the evaluator's inputs and result.
from cursora_api.modules.risk.decision import AssessmentStage as AssessmentStage
from cursora_api.modules.risk.decision import Decision as Decision
from cursora_api.modules.risk.decision import strictest
from cursora_api.modules.risk.sensitivity import decision_for
from cursora_features import FeatureVector

# Stages at which an ML score counts, and its share of the score (MVP decisions D12, section 5).
# Only the route CAPTCHA: the model is trained on drags in 200x200 grid units, which only the
# route answer is measured in; page-level checkbox signals are CSS pixels.
ML_STAGES = frozenset({AssessmentStage.CHALLENGE})
ML_WEIGHT = 0.4


@dataclass(frozen=True, slots=True)
class RiskInputs:
    """Everything the rules look at for one assessment, gathered by the service beforehand."""

    stage: AssessmentStage
    # Request headers of the call that asks for the assessment; None when absent.
    user_agent: str | None
    accept_language: str | None
    # Assessments from the client's IP hash within the rate window, this one included.
    assessments_from_ip: int
    # The widget's env signal reported navigator.webdriver = true for the session.
    webdriver: bool
    # Behavioural features of the session (``extract_features``); None while they cannot be
    # computed, which leaves the behavioural rules silent.
    features: FeatureVector | None
    # The session is in state ``challenge_required``.
    challenge_pending: bool = False


@dataclass(frozen=True, slots=True)
class RuleHit:
    """A rule that fired: ``weight`` adds to the score; ``floor`` is the least strict decision
    the session may get, whatever the score and the sensitivity."""

    rule: str
    weight: float
    floor: Decision | None = None


type Rule = Callable[[RiskInputs], RuleHit | None]


@dataclass(frozen=True, slots=True)
class RiskResult:
    score: float
    decision: Decision
    # The rules that fired; their ids are stored as the assessment's reasons. Never shown to
    # visitors (BR-11).
    hits: tuple[RuleHit, ...] = ()


def rules_score(hits: Iterable[RuleHit]) -> float:
    """The sum of the fired rules' weights, clamped to [0, 1]."""
    return min(1.0, max(0.0, sum(hit.weight for hit in hits)))


class RiskEvaluator:
    """Pure risk evaluation: rules (+ optional ML score) -> score -> decision.

    PURE: no I/O, no database, no network, no clock, no randomness. The same
    inputs always give the same result, so the evaluator is trivially unit-
    testable and replayable. Anything that needs I/O (loading site settings,
    counting assessments, calling an ML model) happens in the service layer
    *before* calling it.

    ``ml_score`` is optional: the engine must produce a decision without ML (NFR-2).

    The rules are passed in (``rules.default_rules()``), so their numbers stay in one table in
    ``rules/`` and this class only combines them.
    """

    def __init__(self, rules: Iterable[Rule]) -> None:
        self._rules = tuple(rules)

    def evaluate(
        self,
        inputs: RiskInputs,
        *,
        sensitivity: int,
        ml_score: float | None = None,
    ) -> RiskResult:
        """Score the inputs and decide at the site's ``sensitivity`` (0-100).

        The score is the clamped sum of the fired rules' weights; at the challenge
        stage an ML score, when there is one, is mixed in as ``0.6 * rules + 0.4 * ml``. The
        sensitivity's thresholds turn the score into a decision, and the strictest floor among
        the hits raises it.
        """
        if ml_score is not None and not 0.0 <= ml_score <= 1.0:
            raise ValueError(f"ml_score must be in [0, 1], got {ml_score}")
        hits = tuple(hit for rule in self._rules if (hit := rule(inputs)) is not None)
        score = rules_score(hits)
        if ml_score is not None and inputs.stage in ML_STAGES:
            score = (1 - ML_WEIGHT) * score + ML_WEIGHT * ml_score
        floors = [hit.floor for hit in hits if hit.floor is not None]
        decision = strictest(decision_for(score, sensitivity, inputs.stage), *floors)
        return RiskResult(score=score, decision=decision, hits=hits)
