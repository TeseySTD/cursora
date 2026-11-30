"""Persistence layer of the sessions module: database access via SQLAlchemy sessions."""

from datetime import datetime
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network

from sqlalchemy import ColumnElement, Select, exists, func, literal, select, update
from sqlalchemy.dialects.postgresql import CIDR
from sqlalchemy.ext.asyncio import AsyncSession

from cursora_api.modules.sessions.models import SessionState, SignalBatch, WidgetSession

# A client IP, or the network around it.
type IpSource = IPv4Address | IPv6Address | IPv4Network | IPv6Network


def count_sessions_since_query(source: IpSource, since: datetime) -> Select[int]:
    """How many sessions were created from ``source`` after ``since``.

    An address matches by equality, a network by ``<<`` (contained in). Both are range scans on
    ``ix_widget_sessions_client_ip_created_at``: Postgres turns ``<<`` on a B-tree over inet
    into a range of addresses.
    """
    match: ColumnElement[bool]
    if isinstance(source, IPv4Network | IPv6Network):
        match = WidgetSession.client_ip.op("<<", is_comparison=True)(literal(source, CIDR))
    else:
        match = WidgetSession.client_ip == source
    return (
        select(func.count())
        .select_from(WidgetSession)
        .where(match, WidgetSession.created_at > since)
    )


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
    ) -> WidgetSession | None:
        """Set the state and expiry if the session is still in ``from_state``, in one
        conditional UPDATE. Returns the updated session, or None if it was not in that state
        (another request changed it first) or does not exist."""
        updated = await self._db.scalar(
            update(WidgetSession)
            .where(WidgetSession.id == session_id, WidgetSession.state == from_state)
            .values(state=to_state, expires_at=expires_at)
            .returning(WidgetSession)
            # Only the row the database returns updates the copy this database session holds:
            # SQLAlchemy's default would apply the WHERE to that copy in Python and could mark
            # a stale copy as updated although the database row did not match.
            .execution_options(synchronize_session=False, populate_existing=True)
        )
        await self._db.commit()
        return updated

    async def count_sessions_since(self, source: IpSource, since: datetime) -> int:
        count = await self._db.scalar(count_sessions_since_query(source, since))
        return count or 0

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
