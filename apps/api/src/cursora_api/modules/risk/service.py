"""Service layer of the risk module: use cases and business logic."""

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, IPv6Address
from typing import Any

from cursora_api.core.client_ip import network_prefix
from cursora_api.modules.risk.decision import AssessmentStage, Decision
from cursora_api.modules.risk.evaluator import ML_STAGES, RiskEvaluator, RiskInputs, RiskResult
from cursora_api.modules.risk.ml_port import MlScorer
from cursora_api.modules.risk.models import RiskDecision
from cursora_api.modules.risk.repository import DecisionRepository
from cursora_api.modules.risk.rules import RATE_WINDOW_S, default_rules
from cursora_api.modules.sessions.service import SessionService, SessionState, WidgetSession
from cursora_api.modules.tenant.service import TenantService
from cursora_features import FeatureVector, extract_features

logger = logging.getLogger(__name__)

# A block lasts 10 minutes and applies to the session only (MVP decisions D6); when it ends the
# visitor gets a new session.
BLOCK_DURATION = timedelta(minutes=10)
RATE_WINDOW = timedelta(seconds=RATE_WINDOW_S)

# The session state each decision leads to (MVP decisions, section 5).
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
    """What the router takes from the request that asks for an assessment.

    The service never sees the ``Request`` itself; no other header is kept.
    """

    client_ip: IPv4Address | IPv6Address | None
    # Keyed hash of client_ip, the form in which sessions keep it (D10).
    ip_hash: str | None
    user_agent: str | None
    accept_language: str | None


@dataclass(frozen=True, slots=True)
class AssessOutcome:
    """The answer to an assessment request: the decision and the session as it now is."""

    decision: Decision
    session: WidgetSession
    # The session's expiry moved (a block), so its cookie must move with it.
    expiry_changed: bool


def _features(
    signals: Sequence[Mapping[str, Any]],
    request: Mapping[str, Any],
    frame: Mapping[str, float] | None,
) -> FeatureVector:
    """The session's behavioural features (docs/mvp-decisions.md, section 4).

    TODO(team): ``t`` is time since the page started loading, and a session outlives a reload,
    so the signals of two pages of one session share no clock and sorting can interleave them.
    Separating them needs a page id (or a page start time) from the widget.
    """
    ordered = sorted(signals, key=lambda signal: float(signal.get("t", 0.0)))
    payload: dict[str, Any] = {"signals": ordered, "request": request}
    if frame is not None:
        payload["frame"] = frame
    return extract_features(payload)


class AssessmentService:
    def __init__(
        self,
        decisions: DecisionRepository,
        sessions: SessionService,
        tenant: TenantService,
        scorer: MlScorer,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._decisions = decisions
        self._sessions = sessions
        self._tenant = tenant
        self._scorer = scorer
        self._evaluator = RiskEvaluator(default_rules())
        self._clock = clock

    async def assess(
        self,
        session_id: str | None,
        stage: AssessmentStage,
        signals: Sequence[Mapping[str, Any]],
        request: RequestSignals,
        *,
        frame: Mapping[str, float] | None = None,
    ) -> AssessOutcome:
        """Assess the live session ``session_id`` at ``stage`` and move it to the state that
        follows from the decision: ``allow`` -> ``verified``, ``challenge`` ->
        ``challenge_required``, ``block`` -> ``blocked`` with its expiry moved to the end of the
        10-minute block (D6). ``signals`` are the widget's buffered signals sent with the
        request (the checkbox stage), on top of the stored ones.

        With a ``frame`` (``{"width", "height"}`` in pixels) the ``signals`` are a drag inside
        that box with its own coordinates and clock (the route CAPTCHA), so the behavioural
        features come from them alone: mixed with the page's signals, two coordinate systems
        and two time bases would make one meaningless trajectory.

        A ``verified`` or ``blocked`` session is answered from its state, without an
        assessment or a record. Raises ``SessionInvalidError`` without a live session.
        """
        session = await self._sessions.require_live_session(session_id)
        if session.state in (SessionState.VERIFIED, SessionState.BLOCKED):
            return AssessOutcome(DECISION_FOR[session.state], session, expiry_changed=False)

        # One clock reading: the block runs from the recorded assessment.
        now = self._clock()
        result = await self._evaluate(session, stage, signals, request, now, frame)
        expires_at = (
            now + BLOCK_DURATION if result.decision is Decision.BLOCK else session.expires_at
        )
        before = session.expires_at
        session = await self._sessions.transition(
            session, to=STATE_AFTER[result.decision], expires_at=expires_at
        )
        # A parallel request may have settled the session first: answer from what it left.
        decision = DECISION_FOR.get(session.state, result.decision)
        return AssessOutcome(decision, session, expiry_changed=session.expires_at != before)

    async def _evaluate(
        self,
        session: WidgetSession,
        stage: AssessmentStage,
        signals: Sequence[Mapping[str, Any]],
        request: RequestSignals,
        now: datetime,
        frame: Mapping[str, float] | None,
    ) -> RiskResult:
        site = await self._tenant.find_by_id(session.site_id)
        if site is None:
            # widget_sessions.site_id cascades on delete: a session never outlives its site.
            raise LookupError(f"site {session.site_id} of a session not found")

        # Assessments from the same IP hash in the window, this one included. Any session that
        # was live in the window can have made one.
        assessments = 1
        if request.ip_hash is not None:
            session_ids = await self._sessions.session_ids_with_ip_hash(
                request.ip_hash, now - RATE_WINDOW
            )
            assessments += await self._decisions.count_since(session_ids, now - RATE_WINDOW)

        stored = await self._sessions.signals_of(session.id)
        webdriver = await self._sessions.reported_webdriver(session.id) or any(
            signal.get("type") == "env" and signal.get("webdriver") is True for signal in signals
        )
        features = _features(
            signals if frame is not None else [*stored, *signals],
            {
                "user_agent": request.user_agent,
                "accept_language": request.accept_language,
                "requests_last_min": assessments,
            },
            frame,
        )
        inputs = RiskInputs(
            stage=stage,
            user_agent=request.user_agent,
            accept_language=request.accept_language,
            assessments_from_ip=assessments,
            webdriver=webdriver,
            features=features,
            challenge_pending=session.state is SessionState.CHALLENGE_REQUIRED,
        )
        # Only where the evaluator counts it: the scorer is not asked at the other stages.
        ml_score = self._scorer.score(features) if stage in ML_STAGES else None
        result = self._evaluator.evaluate(inputs, sensitivity=site.sensitivity, ml_score=ml_score)

        await self._decisions.add(
            RiskDecision(
                session_id=session.id,
                site_id=session.site_id,
                decision=result.decision,
                stage=stage,
                score=result.score,
                ml_score=ml_score,
                sensitivity=site.sensitivity,
                reasons=[hit.rule for hit in result.hits],
                ip_prefix=None if request.client_ip is None else network_prefix(request.client_ip),
                created_at=now,
            )
        )
        # Rule ids only: never the session id (the cookie value), the IP or the User-Agent.
        logger.debug(
            "risk assessment on site %s at %s: %s (score %.3f, rules: %s)",
            session.site_id,
            stage,
            result.decision,
            result.score,
            ", ".join(hit.rule for hit in result.hits) or "none",
        )
        return result
