"""Risk rules v0: pure functions of ``RiskInputs`` that return a ``RuleHit`` or None.

Rules are internal: site administrators and visitors never see or edit them (BR-11, BR-28).
Every number the rules use is in the tables below, so the team can change weights and limits
without touching the logic. Values marked (P) are placeholders.

TODO(team): weight of each sign and how they combine (OQ-16); the automation User-Agent list
and the browser header list (OQ-15, OQ-16); the network size for IPv6 in the rate rule (OQ-21,
placeholder /48, the stored prefix of BR-44).
"""

from collections.abc import Iterable
from dataclasses import dataclass

from cursora_api.modules.risk.decision import Decision
from cursora_api.modules.risk.evaluator import RiskInputs, Rule, RuleHit


@dataclass(frozen=True, slots=True)
class RuleSpec:
    """How much a rule raises the score, and the least strict decision it allows."""

    score: float
    floor: Decision | None = None


RULES: dict[str, RuleSpec] = {
    # Decided: too many new sessions from one IP or network lead at least to a challenge
    # (BR-19); score (P).
    "ip_session_rate": RuleSpec(score=0.5, floor=Decision.CHALLENGE),
    # Signs of automated traffic (BR-12, Proposed): scores (P).
    "missing_user_agent": RuleSpec(score=0.9),
    "automation_user_agent": RuleSpec(score=0.9),
    "missing_browser_headers": RuleSpec(score=0.4),
    "webdriver": RuleSpec(score=0.9),
    "rejected_signal_batches": RuleSpec(score=0.3),
    # Decided outcomes, no score: a pending check is never skipped (BR-10, BR-13), and used-up
    # attempts block the session (BR-18).
    "challenge_pending": RuleSpec(score=0.0, floor=Decision.CHALLENGE),
    "challenge_attempts_exhausted": RuleSpec(score=0.0, floor=Decision.BLOCK),
}


@dataclass(frozen=True, slots=True)
class RateLimits:
    """New sessions allowed before the rate rule fires (BR-19, decided values as defaults).

    The windows they are counted in belong to the service, which does the counting. Both come
    from settings (``CURSORA_RISK_*``) because they are tuned on real traffic.
    """

    ip_sessions_max: int = 4
    network_sessions_max: int = 100


# A session has 5 CAPTCHA attempts (BR-18, decided). A constant, not an admin setting (BR-28).
MAX_CHALLENGE_ATTEMPTS = 5

# Case-insensitive substrings of the User-Agent of HTTP libraries, headless browsers and
# scrapers (P).
AUTOMATION_USER_AGENT_MARKERS = (
    "headlesschrome",
    "phantomjs",
    "python-requests",
    "python-httpx",
    "aiohttp",
    "curl/",
    "wget",
    "go-http-client",
    "node-fetch",
    "axios",
    "okhttp",
    "scrapy",
)

# Headers every mainstream browser sends with a fetch request, lower-case (P).
BROWSER_HEADERS = frozenset({"accept-language", "sec-fetch-mode"})


def missing_browser_headers(header_names: Iterable[str]) -> frozenset[str]:
    """The ``BROWSER_HEADERS`` that are not among ``header_names`` (any case)."""
    return BROWSER_HEADERS - {name.lower() for name in header_names}


def _hit(rule: str) -> RuleHit:
    spec = RULES[rule]
    return RuleHit(rule=rule, score=spec.score, floor=spec.floor)


def ip_session_rate(limits: RateLimits) -> Rule:
    """More new sessions from the client IP or its network than ``limits`` allow."""

    def rule(inputs: RiskInputs) -> RuleHit | None:
        if (
            inputs.sessions_from_ip > limits.ip_sessions_max
            or inputs.sessions_from_network > limits.network_sessions_max
        ):
            return _hit("ip_session_rate")
        return None

    return rule


def missing_user_agent(inputs: RiskInputs) -> RuleHit | None:
    if inputs.user_agent is None or not inputs.user_agent.strip():
        return _hit("missing_user_agent")
    return None


def automation_user_agent(inputs: RiskInputs) -> RuleHit | None:
    user_agent = (inputs.user_agent or "").lower()
    if any(marker in user_agent for marker in AUTOMATION_USER_AGENT_MARKERS):
        return _hit("automation_user_agent")
    return None


def browser_headers_missing(inputs: RiskInputs) -> RuleHit | None:
    if inputs.missing_browser_headers:
        return _hit("missing_browser_headers")
    return None


def webdriver(inputs: RiskInputs) -> RuleHit | None:
    if inputs.webdriver:
        return _hit("webdriver")
    return None


def rejected_signal_batches(inputs: RiskInputs) -> RuleHit | None:
    if inputs.rejected_signal_batches >= 1:
        return _hit("rejected_signal_batches")
    return None


def challenge_pending(inputs: RiskInputs) -> RuleHit | None:
    if inputs.challenge_pending:
        return _hit("challenge_pending")
    return None


def challenge_attempts_exhausted(inputs: RiskInputs) -> RuleHit | None:
    if inputs.failed_challenge_attempts >= MAX_CHALLENGE_ATTEMPTS:
        return _hit("challenge_attempts_exhausted")
    return None


def default_rules(limits: RateLimits | None = None) -> tuple[Rule, ...]:
    """Every v0 rule, the rate rule with ``limits`` (the decided values by default)."""
    return (
        ip_session_rate(limits or RateLimits()),
        missing_user_agent,
        automation_user_agent,
        browser_headers_missing,
        webdriver,
        rejected_signal_batches,
        challenge_pending,
        challenge_attempts_exhausted,
    )
