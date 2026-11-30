"""Service layer of the risk module: use cases and business logic."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, IPv6Address

from cursora_api.core.client_ip import network_prefix
from cursora_api.modules.risk.evaluator import RiskEvaluator, RiskInputs, RiskResult
from cursora_api.modules.risk.models import RiskDecision
from cursora_api.modules.risk.repository import DecisionRepository
from cursora_api.modules.risk.rules import RateLimits, default_rules, missing_browser_headers
from cursora_api.modules.risk.sensitivity import DEFAULT_SENSITIVITY
from cursora_api.modules.sessions.service import SessionService, SessionState, WidgetSession
from cursora_api.modules.tenant.service import TenantService

logger = logging.getLogger(__name__)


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

    async def assess(self, session: WidgetSession, request: RequestSignals) -> RiskResult:
        """Assess ``session`` for the request that asks for a decision, and record it.

        Runs the rules without an ML score: no model is served yet (CAPTHCA-41, CAPTHCA-50).
        Every assessment is stored with the sensitivity in force and only the /24 or /48 prefix
        of the client IP (BR-6, BR-44).
        """
        site = await self._tenant.get_site(session.site_id)
        if site is None:
            # widget_sessions.site_id cascades on delete: a session never outlives its site.
            raise LookupError(f"site {session.site_id} of a session not found")
        sensitivity = DEFAULT_SENSITIVITY if site.sensitivity is None else site.sensitivity

        now = self._clock()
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
