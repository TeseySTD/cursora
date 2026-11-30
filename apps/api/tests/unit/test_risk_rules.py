"""Each v0 risk rule on its own: fires, or does not."""

from dataclasses import replace

import pytest

from cursora_api.modules.risk.decision import Decision
from cursora_api.modules.risk.evaluator import RiskInputs, Rule
from cursora_api.modules.risk.rules import (
    MAX_CHALLENGE_ATTEMPTS,
    RULES,
    RateLimits,
    automation_user_agent,
    browser_headers_missing,
    challenge_attempts_exhausted,
    challenge_pending,
    ip_session_rate,
    missing_browser_headers,
    missing_user_agent,
    rejected_signal_batches,
    webdriver,
)

BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/142.0.0.0 Safari/537.36"
)
# A first session from a normal browser: no rule fires.
CLEAN = RiskInputs(
    challenge_pending=False,
    user_agent=BROWSER_UA,
    missing_browser_headers=frozenset(),
    sessions_from_ip=1,
    sessions_from_network=1,
    webdriver=False,
    rejected_signal_batches=0,
)
RATE = ip_session_rate(RateLimits(ip_sessions_max=4, network_sessions_max=100))


def _fires(rule: Rule, inputs: RiskInputs, name: str) -> None:
    hit = rule(inputs)
    assert hit is not None
    assert hit.rule == name
    assert (hit.score, hit.floor) == (RULES[name].score, RULES[name].floor)


@pytest.mark.parametrize(
    "rule",
    [
        RATE,
        missing_user_agent,
        automation_user_agent,
        browser_headers_missing,
        webdriver,
        rejected_signal_batches,
        challenge_pending,
        challenge_attempts_exhausted,
    ],
)
def test_no_rule_fires_for_a_clean_session(rule: Rule) -> None:
    assert rule(CLEAN) is None


def test_every_rule_score_is_a_probability() -> None:
    assert all(0.0 <= spec.score <= 1.0 for spec in RULES.values())


@pytest.mark.parametrize(
    ("from_ip", "from_network", "fires"),
    [(4, 100, False), (5, 1, True), (1, 101, True), (5, 101, True)],
    ids=["at-limits", "fifth-from-ip", "101st-from-network", "both"],
)
def test_ip_session_rate(from_ip: int, from_network: int, fires: bool) -> None:
    inputs = replace(CLEAN, sessions_from_ip=from_ip, sessions_from_network=from_network)

    if fires:
        _fires(RATE, inputs, "ip_session_rate")
        assert RULES["ip_session_rate"].floor is Decision.CHALLENGE
    else:
        assert RATE(inputs) is None


def test_ip_session_rate_uses_the_configured_limits() -> None:
    strict = ip_session_rate(RateLimits(ip_sessions_max=1, network_sessions_max=100))

    _fires(strict, replace(CLEAN, sessions_from_ip=2), "ip_session_rate")


@pytest.mark.parametrize("user_agent", [None, "", "   "], ids=["absent", "empty", "blank"])
def test_missing_user_agent(user_agent: str | None) -> None:
    _fires(missing_user_agent, replace(CLEAN, user_agent=user_agent), "missing_user_agent")


@pytest.mark.parametrize(
    "user_agent",
    [
        "python-requests/2.32.3",
        "Python-Requests/2.32.3",
        "curl/8.7.1",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 HeadlessChrome/142.0.0.0",
        "Scrapy/2.13 (+https://scrapy.org)",
    ],
)
def test_automation_user_agent(user_agent: str) -> None:
    _fires(automation_user_agent, replace(CLEAN, user_agent=user_agent), "automation_user_agent")


def test_automation_user_agent_ignores_a_missing_user_agent() -> None:
    # That case is missing_user_agent's.
    assert automation_user_agent(replace(CLEAN, user_agent=None)) is None


def test_missing_browser_headers_helper_ignores_case() -> None:
    assert missing_browser_headers(["Accept-Language", "SEC-FETCH-MODE", "Accept"]) == frozenset()
    assert missing_browser_headers(["accept-language"]) == {"sec-fetch-mode"}
    assert missing_browser_headers([]) == {"accept-language", "sec-fetch-mode"}


def test_browser_headers_missing() -> None:
    inputs = replace(CLEAN, missing_browser_headers=frozenset({"accept-language"}))

    _fires(browser_headers_missing, inputs, "missing_browser_headers")


def test_webdriver() -> None:
    _fires(webdriver, replace(CLEAN, webdriver=True), "webdriver")


@pytest.mark.parametrize("rejected", [1, 7])
def test_rejected_signal_batches(rejected: int) -> None:
    inputs = replace(CLEAN, rejected_signal_batches=rejected)

    _fires(rejected_signal_batches, inputs, "rejected_signal_batches")


def test_challenge_pending() -> None:
    _fires(challenge_pending, replace(CLEAN, challenge_pending=True), "challenge_pending")


def test_challenge_attempts_exhausted() -> None:
    assert MAX_CHALLENGE_ATTEMPTS == 5
    below = replace(CLEAN, failed_challenge_attempts=MAX_CHALLENGE_ATTEMPTS - 1)
    at = replace(CLEAN, failed_challenge_attempts=MAX_CHALLENGE_ATTEMPTS)

    assert challenge_attempts_exhausted(below) is None
    _fires(challenge_attempts_exhausted, at, "challenge_attempts_exhausted")
