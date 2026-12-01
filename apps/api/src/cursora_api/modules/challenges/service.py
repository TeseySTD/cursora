"""Service layer of the challenges module: use cases and business logic."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from random import Random, SystemRandom

from cursora_api.modules.challenges.models import Challenge, ChallengeStatus
from cursora_api.modules.challenges.repository import ChallengeRepository
from cursora_api.modules.challenges.route import (
    CANVAS_HEIGHT,
    CANVAS_WIDTH,
    CHALLENGE_TTL,
    MAX_ATTEMPTS,
    TOLERANCE,
    Sample,
    generate_route,
    validate_trajectory,
)
from cursora_api.modules.risk.decision import AssessmentStage, Decision
from cursora_api.modules.risk.service import (
    BLOCK_DURATION,
    DECISION_FOR,
    AssessmentService,
    RequestSignals,
)
from cursora_api.modules.sessions.service import SessionService, SessionState, WidgetSession


def utc_now() -> datetime:
    return datetime.now(UTC)


class NotChallengeableError(Exception):
    """The session is not in ``challenge_required``, so it has nothing to solve."""


class ChallengeNotFoundError(Exception):
    """No challenge has this id."""


class ChallengeNotAnswerableError(Exception):
    """The challenge is not pending, has expired, or belongs to another session."""


@dataclass(frozen=True, slots=True)
class AnswerOutcome:
    decision: Decision
    session: WidgetSession
    attempts_left: int
    # The session's expiry moved (a block), so its cookie must move with it.
    expiry_changed: bool


class ChallengeService:
    def __init__(
        self,
        repository: ChallengeRepository,
        sessions: SessionService,
        assessments: AssessmentService,
        *,
        clock: Callable[[], datetime] = utc_now,
        rng: Random | None = None,
    ) -> None:
        self._repository = repository
        self._sessions = sessions
        self._assessments = assessments
        self._clock = clock
        # Unpredictable routes: a replayable one would defeat the challenge.
        self._rng = rng or SystemRandom()

    async def issue(self, session_id: str | None) -> Challenge:
        """A new route for the live session ``session_id``; its earlier pending one fails.

        Raises ``SessionInvalidError`` without a live session and ``NotChallengeableError``
        unless the session is ``challenge_required``.
        """
        session = await self._sessions.require_live_session(session_id)
        if session.state is not SessionState.CHALLENGE_REQUIRED:
            raise NotChallengeableError
        now = self._clock()
        challenge = Challenge(
            session_id=session.id,
            route=generate_route(self._rng),
            issued_at=now,
            expires_at=now + CHALLENGE_TTL,
            status=ChallengeStatus.PENDING,
        )
        await self._repository.replace_pending(challenge)
        return challenge

    async def answer(
        self,
        session_id: str | None,
        challenge_id: int,
        trajectory: Sequence[Sample],
        request: RequestSignals,
    ) -> AnswerOutcome:
        """Check the visitor's drag against the challenge and settle the session.

        A failed drag counts as an attempt; the third blocks the session for ``BLOCK_DURATION``.
        A drag that follows the route is assessed at the challenge stage, and that decision
        moves the session. Raises ``SessionInvalidError`` without a live session,
        ``ChallengeNotFoundError`` for an unknown id and ``ChallengeNotAnswerableError``.
        """
        session = await self._sessions.require_live_session(session_id)
        challenge = await self._repository.get(challenge_id)
        if challenge is None:
            raise ChallengeNotFoundError
        now = self._clock()
        if (
            challenge.session_id != session.id
            or challenge.status is not ChallengeStatus.PENDING
            or challenge.expires_at <= now
            or session.state is not SessionState.CHALLENGE_REQUIRED
        ):
            raise ChallengeNotAnswerableError

        passed = validate_trajectory(challenge.route, trajectory, TOLERANCE)
        status = ChallengeStatus.PASSED if passed else ChallengeStatus.FAILED
        if not await self._repository.settle(challenge.id, status):
            raise ChallengeNotAnswerableError

        if passed:
            return await self._assess(session, trajectory, request)
        return await self._fail(session, now)

    async def _fail(self, session: WidgetSession, now: datetime) -> AnswerOutcome:
        failed = await self._sessions.record_failed_attempt(session)
        before = session.expires_at
        if failed >= MAX_ATTEMPTS:
            session = await self._sessions.transition(
                session, to=SessionState.BLOCKED, expires_at=now + BLOCK_DURATION
            )
        decision = DECISION_FOR.get(session.state, Decision.CHALLENGE)
        return AnswerOutcome(
            decision, session, max(0, MAX_ATTEMPTS - failed), session.expires_at != before
        )

    async def _assess(
        self, session: WidgetSession, trajectory: Sequence[Sample], request: RequestSignals
    ) -> AnswerOutcome:
        # The drag is pointer movement like any other: the Risk Engine reads it as move signals.
        signals = [
            {"type": "move", "t": sample.t, "x": sample.x, "y": sample.y, "pointer": "mouse"}
            for sample in trajectory
        ]
        # The drag is in canvas pixels and timed from pointer-down: assessed on its own, in
        # the canvas frame, so it is measured like the training data.
        outcome = await self._assessments.assess(
            session.id,
            AssessmentStage.CHALLENGE,
            signals,
            request,
            frame={"width": CANVAS_WIDTH, "height": CANVAS_HEIGHT},
        )
        return AnswerOutcome(
            outcome.decision,
            outcome.session,
            max(0, MAX_ATTEMPTS - outcome.session.failed_attempts),
            outcome.expiry_changed,
        )
