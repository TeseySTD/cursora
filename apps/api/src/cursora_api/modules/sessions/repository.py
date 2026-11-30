"""Persistence layer of the sessions module: database access via SQLAlchemy sessions."""

from datetime import datetime
from typing import Any

from sqlalchemy import exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from cursora_api.modules.sessions.models import SessionState, SignalBatch, WidgetSession


class SessionRepository:
    """Reads and writes ``widget_sessions`` and ``signal_batches`` rows."""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def get(self, session_id: str, *, fresh: bool = False) -> WidgetSession | None:
        """The session row; ``fresh`` reads it from the database even if this database session
        already holds a copy, which another request may have changed since."""
        return await self._db.get(WidgetSession, session_id, populate_existing=fresh)

    async def add(self, session: WidgetSession) -> None:
        self._db.add(session)
        await self._db.commit()

    async def transition(
        self,
        session_id: str,
        *,
        from_state: SessionState,
        to_state: SessionState,
        expires_at: datetime,
        verified_at: datetime | None,
    ) -> WidgetSession | None:
        """Set the state, expiry and verification time if the session is still in
        ``from_state``, in one conditional UPDATE. Returns the updated session, or None if it was
        not in that state (another request changed it first) or does not exist."""
        updated = await self._db.scalar(
            update(WidgetSession)
            .where(WidgetSession.id == session_id, WidgetSession.state == from_state)
            .values(state=to_state, expires_at=expires_at, verified_at=verified_at)
            .returning(WidgetSession)
            # Only the row the database returns updates the copy this database session holds:
            # SQLAlchemy's default would apply the WHERE to that copy in Python and could mark
            # a stale copy as updated although the database row did not match.
            .execution_options(synchronize_session=False, populate_existing=True)
        )
        await self._db.commit()
        return updated

    async def increment_failed_attempts(self, session_id: str) -> int | None:
        """Count one failed route-CAPTCHA attempt in one atomic UPDATE, so parallel failures
        are all counted. Returns the new count, or None if the session does not exist."""
        attempts = await self._db.scalar(
            update(WidgetSession)
            .where(WidgetSession.id == session_id)
            .values(failed_attempts=WidgetSession.failed_attempts + 1)
            .returning(WidgetSession.failed_attempts)
            # The copy this database session holds is refreshed by the next fresh read.
            .execution_options(synchronize_session=False)
        )
        await self._db.commit()
        return attempts

    async def session_ids_with_ip_hash(self, ip_hash: str, live_after: datetime) -> list[str]:
        result = await self._db.scalars(
            select(WidgetSession.id).where(
                WidgetSession.ip_hash == ip_hash, WidgetSession.expires_at > live_after
            )
        )
        return list(result)

    async def signals_of(self, session_id: str) -> list[dict[str, Any]]:
        """Every stored signal of the session, batch by batch in the order received."""
        payloads = await self._db.scalars(
            select(SignalBatch.payload)
            .where(SignalBatch.session_id == session_id)
            .order_by(SignalBatch.received_at, SignalBatch.id)
        )
        return [signal for payload in payloads for signal in payload.get("signals", [])]

    async def reported_webdriver(self, session_id: str) -> bool:
        """Whether any stored ``env`` signal of the session had ``webdriver: true``."""
        # JSONB containment: matches an env signal anywhere in any batch of the session.
        env_with_webdriver = [{"type": "env", "webdriver": True}]
        found = await self._db.scalar(
            select(
                exists().where(
                    SignalBatch.session_id == session_id,
                    SignalBatch.payload["signals"].contains(env_with_webdriver),
                )
            )
        )
        return bool(found)

    async def count_batches_since(self, session_id: str, since: datetime) -> int:
        count = await self._db.scalar(
            select(func.count())
            .select_from(SignalBatch)
            .where(SignalBatch.session_id == session_id, SignalBatch.received_at > since)
        )
        return count or 0

    async def add_batch(self, batch: SignalBatch) -> None:
        self._db.add(batch)
        await self._db.commit()

    async def increment_rejected_batches(self, session_id: str) -> None:
        # One atomic UPDATE: concurrent rejections of the same session are all counted.
        await self._db.execute(
            update(WidgetSession)
            .where(WidgetSession.id == session_id)
            .values(rejected_signal_batches=WidgetSession.rejected_signal_batches + 1)
        )
        await self._db.commit()
