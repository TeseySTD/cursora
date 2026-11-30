"""Service layer of the sessions module: use cases and business logic."""

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Self

from sqlalchemy.ext.asyncio import AsyncSession

# Re-exported: other modules (risk) read the sessions this service returns, and their state,
# without importing sessions models.
from cursora_api.modules.sessions.models import USER_AGENT_MAX_LENGTH, SignalBatch
from cursora_api.modules.sessions.models import SessionState as SessionState
from cursora_api.modules.sessions.models import WidgetSession as WidgetSession
from cursora_api.modules.sessions.repository import SessionRepository
from cursora_api.modules.sessions.schemas import SignalBatchIn
from cursora_api.modules.tenant.service import TenantService

# 32 random bytes = 256 bits of entropy, 43 URL-safe characters.
SESSION_ID_BYTES = 32


def new_session_id() -> str:
    """A cryptographically secure, URL- and cookie-safe session id."""
    return secrets.token_urlsafe(SESSION_ID_BYTES)


def utc_now() -> datetime:
    return datetime.now(UTC)


async def _live_session(
    repository: SessionRepository, session_id: str | None, now: datetime
) -> WidgetSession:
    """The live session with ``session_id``, or ``SessionInvalidError``."""
    if session_id:
        session = await repository.get(session_id)
        if session is not None and session.expires_at > now:
            return session
    raise SessionInvalidError


class SiteNotFoundError(Exception):
    """No site has the site key the widget sent."""


class SessionInvalidError(Exception):
    """No session cookie, or its session is unknown or expired."""


class RateLimitedError(Exception):
    """The session sent more signal batches than the rate limit allows."""


class BatchTooLargeError(Exception):
    """The signal batch is larger than allowed."""


class SessionService:
    def __init__(
        self,
        repository: SessionRepository,
        tenant: TenantService,
        *,
        ttl: timedelta,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._repository = repository
        self._tenant = tenant
        self._ttl = ttl
        self._clock = clock

    @classmethod
    def for_db(cls, db: AsyncSession, *, ttl: timedelta) -> Self:
        """The service on a request's database session, for other modules' dependencies."""
        return cls(SessionRepository(db), TenantService.for_db(db), ttl=ttl)

    async def get_live(self, session_id: str | None, site_id: int) -> WidgetSession | None:
        """The unexpired session with this id on the given site, or ``None``."""
        if not session_id:
            return None
        session = await self._repository.get(session_id)
        if (
            session is not None
            and session.site_id == site_id
            and session.expires_at > self._clock()
        ):
            return session
        return None

    async def get_or_create(
        self,
        session_id: str | None,
        site_key: str,
        *,
        ip_hash: str | None = None,
        user_agent: str | None = None,
    ) -> tuple[WidgetSession, bool]:
        """Return ``(session, created)`` for the id from the visitor's cookie on the given site.

        A live session of the same site is returned unchanged, state included. A missing,
        unknown or expired id, or a session of another site, is ignored and a new session in
        state ``new`` is created with a fresh id (BR-3, BR-4), bound to the keyed hash of the
        client IP and the User-Agent it was opened with (MVP decisions, section 3).

        Raises ``SiteNotFoundError`` if no site has ``site_key``.

        TODO(team): absolute lifetime for now; decide whether reuse should extend ``expires_at``.
        """
        site = await self._tenant.find_by_site_key(site_key)
        if site is None:
            raise SiteNotFoundError

        if (session := await self.get_live(session_id, site.id)) is not None:
            return session, False

        now = self._clock()

        session = WidgetSession(
            id=new_session_id(),
            site_id=site.id,
            state=SessionState.NEW,
            created_at=now,
            expires_at=now + self._ttl,
            rejected_signal_batches=0,
            failed_attempts=0,
            ip_hash=ip_hash,
            user_agent=None if user_agent is None else user_agent[:USER_AGENT_MAX_LENGTH],
        )
        await self._repository.add(session)
        return session, True

    async def require_live_session(self, session_id: str | None) -> WidgetSession:
        """The live session from the cookie, or ``SessionInvalidError`` when there is no cookie
        or its session is unknown or expired. Other modules act only on a live session."""
        return await _live_session(self._repository, session_id, self._clock())

    async def transition(
        self, session: WidgetSession, *, to: SessionState, expires_at: datetime
    ) -> WidgetSession:
        """Move ``session`` from its current state to ``to`` with a new expiry, and return it.
        Moving to ``verified`` records the time (``verified_at``).

        The update applies only if the stored state is still the one ``session`` holds. If
        another request changed it first, nothing is written and the session is returned as
        that request left it, so a stale caller can never undo, say, a block.
        Raises ``SessionInvalidError`` if the session no longer exists.
        """
        verified_at = self._clock() if to is SessionState.VERIFIED else session.verified_at
        updated = await self._repository.transition(
            session.id,
            from_state=session.state,
            to_state=to,
            expires_at=expires_at,
            verified_at=verified_at,
        )
        if updated is not None:
            return updated
        current = await self._repository.get(session.id, fresh=True)
        if current is None:
            raise SessionInvalidError
        return current

    async def record_failed_attempt(self, session: WidgetSession) -> int:
        """Count a failed route-CAPTCHA attempt and return how many the session has now.

        Raises ``SessionInvalidError`` if the session no longer exists.
        """
        attempts = await self._repository.increment_failed_attempts(session.id)
        if attempts is None:
            raise SessionInvalidError
        return attempts

    async def session_ids_with_ip_hash(self, ip_hash: str, live_after: datetime) -> list[str]:
        """Ids of the sessions of any site opened from the same IP hash that were still live
        after ``live_after``."""
        return await self._repository.session_ids_with_ip_hash(ip_hash, live_after)

    async def signals_of(self, session_id: str) -> list[dict[str, Any]]:
        """Every signal the widget sent for the session, in the order the batches arrived."""
        return await self._repository.signals_of(session_id)

    async def reported_webdriver(self, session_id: str) -> bool:
        """Whether the widget reported ``navigator.webdriver`` as true for the session."""
        return await self._repository.reported_webdriver(session_id)


@dataclass(frozen=True, slots=True)
class SignalLimits:
    """Limits on the signal batches one session may send.

    TODO(team): the values come from settings and are placeholders (CAPTHCA-17 open questions).
    """

    max_signals: int
    rate_max_batches: int
    rate_window: timedelta


class SignalService:
    """Stores the widget's signal batches for live sessions (BR-6)."""

    def __init__(
        self,
        repository: SessionRepository,
        *,
        limits: SignalLimits,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._repository = repository
        self._limits = limits
        self._clock = clock

    async def require_live_session(self, session_id: str | None) -> WidgetSession:
        """The live session from the cookie, or ``SessionInvalidError``.

        Signals are accepted only for a live session; without one the widget opens a new
        session instead of retrying (CAPTHCA-17 AC4).
        """
        return await _live_session(self._repository, session_id, self._clock())

    async def check_rate(self, session: WidgetSession) -> None:
        """Raise ``RateLimitedError`` once the session reached the batch limit in the window.

        Runs before the body is read, so a flood costs one count query per request.
        Concurrent requests are not serialised: a burst can exceed the limit by a few batches,
        which is fine for a signal and needs no lock.
        """
        since = self._clock() - self._limits.rate_window
        sent = await self._repository.count_batches_since(session.id, since)
        if sent >= self._limits.rate_max_batches:
            await self.record_rejected(session)
            raise RateLimitedError

    async def record_rejected(self, session: WidgetSession) -> None:
        """Count a batch rejected as too large or too frequent (CAPTHCA-17 AC6)."""
        await self._repository.increment_rejected_batches(session.id)

    async def store(self, session: WidgetSession, batch: SignalBatchIn) -> None:
        """Store a validated batch as JSONB, linked to the session and its site."""
        if len(batch.signals) > self._limits.max_signals:
            await self.record_rejected(session)
            raise BatchTooLargeError
        await self._repository.add_batch(
            SignalBatch(
                session_id=session.id,
                site_id=session.site_id,
                received_at=self._clock(),
                payload=batch.model_dump(mode="json"),
                signal_count=len(batch.signals),
            )
        )
