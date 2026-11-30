"""Service layer of the risk module: use cases and business logic."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, IPv6Address

from cursora_api.core.client_ip import network_prefix
from cursora_api.modules.risk.decision import Decision
from cursora_api.modules.risk.evaluator import RiskEvaluator, RiskInputs, RiskResult
from cursora_api.modules.risk.models import RiskDecision
from cursora_api.modules.risk.repository import DecisionRepository
from cursora_api.modules.risk.rules import RateLimits, default_rules, missing_browser_headers
from cursora_api.modules.risk.sensitivity import DEFAULT_SENSITIVITY
from cursora_api.modules.sessions.service import SessionService, SessionState, WidgetSession
from cursora_api.modules.tenant.service import TenantService

logger = logging.getLogger(__name__)

# Every temporary block lasts 15 minutes and applies to the session only, never to the IP
# (BR-19, decided). A constant, not an admin setting (BR-28).
BLOCK_DURATION = timedelta(minutes=15)

# The session state each decision leads to (DA-2, as the CAPTHCA-18 acceptance criteria use it).
# TODO(team): confirm the mapping (OQ-18).
STATE_AFTER: dict[Decision, SessionState] = {
    Decision.ALLOW: SessionState.VERIFIED,
    Decision.CHALLENGE: SessionState.CHALLENGE_REQUIRED,
    Decision.BLOCK: SessionState.BLOCKED,
}
# The decision a session's state stands for, to answer a settled session without assessing it.
DECISION_FOR: dict[SessionState, Decision] = {
    state: decision for decision, state in STATE_AFTER.items()
}


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class RequestSignals:
    """What the router takes from the request that asks for a decision.

    The service never sees the ``Request`` itself; header values other than the User-Agent are
    not kept.
    """

    client_ip: IPv4Address | IPv6Address | None
    user_agent: str | None
    header_names: frozenset[str]


@dataclass(frozen=True, slots=True)
class DecisionOutcome:
    """The answer to a decision request: the decision and the session as it now is."""

    decision: Decision
    session: WidgetSession
    # The session's expiry moved (a block), so its cookie must move with it.
    expiry_changed: bool


@dataclass(frozen=True, slots=True)
class RateWindows:
    """How far back new sessions are counted for the rate rule (BR-19, from settings)."""

    ip: timedelta
    network: timedelta


class RiskService:
    def __init__(
        self,
        decisions: DecisionRepository,
        sessions: SessionService,
        tenant: TenantService,
        *,
        limits: RateLimits,
        windows: RateWindows,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._decisions = decisions
        self._sessions = sessions
        self._tenant = tenant
        self._evaluator = RiskEvaluator(default_rules(limits))
        self._windows = windows
        self._clock = clock

    async def decide(self, session_id: str | None, request: RequestSignals) -> DecisionOutcome:
        """The decision on the live session ``session_id``, with the session state following it.

        A ``new`` or ``challenge_required`` session is assessed (and the assessment recorded),
        then moves to the state of the decision: ``allow`` -> ``verified``, ``challenge`` ->
        ``challenge_required``, ``block`` -> ``blocked`` with its expiry moved to the end of the
        15-minute block, after which the next visit gets a new session (BR-19). A ``verified``
        or ``blocked`` session is answered from its state, without an assessment or a record.

        Raises ``SessionInvalidError`` without a live session; nothing is assessed then.
        """
        session = await self._sessions.require_live_session(session_id)
        # TODO(team): whether a verified session is ever re-assessed or downgraded before it
        # expires (OQ-10); for now it is settled until then, like a block.
        if session.state in (SessionState.VERIFIED, SessionState.BLOCKED):
            return DecisionOutcome(DECISION_FOR[session.state], session, expiry_changed=False)

        # One clock reading: the block runs 15 minutes from the recorded assessment.
        now = self._clock()
        result = await self._assess(session, request, now)
        expires_at = session.expires_at
        if result.decision is Decision.BLOCK:
            expires_at = now + BLOCK_DURATION
        before = session.expires_at
        session = await self._sessions.transition(
            session, to=STATE_AFTER[result.decision], expires_at=expires_at
        )
        # A parallel request may have settled the session first: answer from what it left.
        decision = DECISION_FOR.get(session.state, result.decision)
        return DecisionOutcome(decision, session, expiry_changed=session.expires_at != before)

    async def assess(self, session: WidgetSession, request: RequestSignals) -> RiskResult:
        """Assess ``session`` for the request that asks for a decision, and record it.

        Runs the rules without an ML score: no model is served yet (CAPTHCA-41, CAPTHCA-50).
        Every assessment is stored with the sensitivity in force and only the /24 or /48 prefix
        of the client IP (BR-6, BR-44).
        """
        return await self._assess(session, request, self._clock())

    async def _assess(
        self, session: WidgetSession, request: RequestSignals, now: datetime
    ) -> RiskResult:
        site = await self._tenant.get_site(session.site_id)
        if site is None:
            # widget_sessions.site_id cascades on delete: a session never outlives its site.
            raise LookupError(f"site {session.site_id} of a session not found")
        sensitivity = DEFAULT_SENSITIVITY if site.sensitivity is None else site.sensitivity

        from_ip = from_network = 0
        if request.client_ip is not None:
            from_ip = await self._sessions.count_sessions_since(
                request.client_ip, now - self._windows.ip
            )
            # TODO(team): network size for IPv6 (OQ-21); /48, the stored prefix, for now.
            from_network = await self._sessions.count_sessions_since(
                network_prefix(request.client_ip), now - self._windows.network
            )

        inputs = RiskInputs(
            challenge_pending=session.state is SessionState.CHALLENGE_REQUIRED,
            user_agent=request.user_agent,
            missing_browser_headers=missing_browser_headers(request.header_names),
            sessions_from_ip=from_ip,
            sessions_from_network=from_network,
            webdriver=await self._sessions.reported_webdriver(session.id),
            rejected_signal_batches=session.rejected_signal_batches,
        )
        result = self._evaluator.evaluate(inputs, sensitivity=sensitivity)

        await self._decisions.add(
            RiskDecision(
                session_id=session.id,
                site_id=session.site_id,
                decision=result.decision,
                score=result.score,
                ml_score=None,
                sensitivity=sensitivity,
                ip_prefix=None if request.client_ip is None else network_prefix(request.client_ip),
                created_at=now,
            )
        )
        # Rule names only: never the session id (the cookie value), the IP or the User-Agent.
        logger.debug(
            "risk assessment on site %s: %s (score %.3f, rules: %s)",
            session.site_id,
            result.decision,
            result.score,
            ", ".join(hit.rule for hit in result.hits) or "none",
        )
        return result
