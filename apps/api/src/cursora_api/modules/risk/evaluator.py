"""RiskEvaluator: the core of the Risk Engine."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

# Re-exported: the enum is part of the evaluator's result.
from cursora_api.modules.risk.decision import Decision as Decision
from cursora_api.modules.risk.decision import strictest
from cursora_api.modules.risk.sensitivity import decision_for
from cursora_features import FeatureVector


@dataclass(frozen=True, slots=True)
class RiskInputs:
    """Everything the rules look at for one assessment, gathered by the service beforehand.

    Request and session signals rather than only the feature vector: the vector is the ML
    contract (``packages/features``) and holds behavioural features only.
    """

    # The session is in state ``challenge_required``: a new assessment must not skip the check.
    challenge_pending: bool
    # The User-Agent of the request that asks for the decision; None when absent.
    user_agent: str | None
    # Lower-case names of the headers every mainstream browser sends that the request lacks.
    missing_browser_headers: frozenset[str]
    # Sessions of any site created from the client IP in the IP window, and from its network in
    # the network window, this one included. 0 when the client IP is unknown.
    sessions_from_ip: int
    sessions_from_network: int
    # The widget's env signal reported navigator.webdriver = true for the session.
    webdriver: bool
    # Signal batches of the session rejected as too large or too frequent.
    rejected_signal_batches: int
    # Failed CAPTCHA attempts of the session. TODO(team): 0 until CAPTHCA-19/20 record them.
    failed_challenge_attempts: int = 0
    # Behavioural features for the ML score. No v0 rule reads them; None until CAPTHCA-50.
    features: FeatureVector | None = None


@dataclass(frozen=True, slots=True)
class RuleHit:
    """A rule that fired.

    ``score`` in [0, 1] raises the risk score. ``floor`` is the least strict decision the
    session may get, whatever the score and the sensitivity; only rules whose outcome the team
    decided have one.
    """

    rule: str
    score: float
    floor: Decision | None = None


type Rule = Callable[[RiskInputs], RuleHit | None]


@dataclass(frozen=True, slots=True)
class RiskResult:
    score: float
    decision: Decision
    # The rules that fired, for tests and debug logs. Never shown to visitors or site
    # administrators (BR-11).
    hits: tuple[RuleHit, ...] = ()


def combine(scores: Iterable[float]) -> float:
    """Noisy-OR of scores in [0, 1]: ``1 - prod(1 - s)``.

    Stays in [0, 1], is 0 without scores, never falls when a score is added, and lets several
    weak signs add up to more than any one of them (BR-27).
    TODO(team): how rules and the ML score combine, and the range of the result (OQ-16).
    """
    remaining = 1.0
    for score in scores:
        remaining *= 1.0 - score
    return 1.0 - remaining


class RiskEvaluator:
    """Pure risk evaluation: rules (+ optional ML score) -> score -> decision.

    PURE: no I/O, no database, no network, no clock, no randomness. The same
    inputs always give the same result, so the evaluator is trivially unit-
    testable and replayable. Anything that needs I/O (loading site settings,
    counting sessions, calling an ML model) happens in the service layer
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

        The score is the noisy-OR of every rule hit and the ML score; the sensitivity's
        thresholds turn it into a decision, and the strictest floor among the hits raises it.
        """
        if ml_score is not None and not 0.0 <= ml_score <= 1.0:
            raise ValueError(f"ml_score must be in [0, 1], got {ml_score}")
        hits = tuple(hit for rule in self._rules if (hit := rule(inputs)) is not None)
        scores = [hit.score for hit in hits]
        if ml_score is not None:
            scores.append(ml_score)
        score = combine(scores)
        floors = [hit.floor for hit in hits if hit.floor is not None]
        decision = strictest(decision_for(score, sensitivity), *floors)
        return RiskResult(score=score, decision=decision, hits=hits)
