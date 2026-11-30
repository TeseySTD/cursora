"""Test doubles for the sessions module."""

from datetime import datetime, timedelta
from http.cookies import Morsel, SimpleCookie
from typing import Any

from httpx import Response

from cursora_api.modules.sessions.cookie import SESSION_COOKIE
from cursora_api.modules.sessions.models import SessionState, SignalBatch, WidgetSession
from cursora_api.modules.sessions.repository import SessionRepository


class InMemorySessionRepository(SessionRepository):
    """Keeps sessions and signal batches in memory instead of the database."""

    def __init__(self) -> None:
        self.rows: dict[str, WidgetSession] = {}
        self.batches: list[SignalBatch] = []

    async def get(self, session_id: str, *, fresh: bool = False) -> WidgetSession | None:
        return self.rows.get(session_id)

    async def add(self, session: WidgetSession) -> None:
        assert session.id not in self.rows, "primary key violation"
        self.rows[session.id] = session

    async def transition(
        self,
        session_id: str,
        *,
        from_state: SessionState,
        to_state: SessionState,
        expires_at: datetime,
        verified_at: datetime | None,
    ) -> WidgetSession | None:
        session = self.rows.get(session_id)
        if session is None or session.state is not from_state:
            return None
        session.state = to_state
        session.expires_at = expires_at
        session.verified_at = verified_at
        return session

    async def increment_failed_attempts(self, session_id: str) -> int | None:
        if session := self.rows.get(session_id):
            session.failed_attempts += 1
            return session.failed_attempts
        return None

    async def session_ids_with_ip_hash(self, ip_hash: str, live_after: datetime) -> list[str]:
        return [
            session.id
            for session in self.rows.values()
            if session.ip_hash == ip_hash and session.expires_at > live_after
        ]

    async def signals_of(self, session_id: str) -> list[dict[str, Any]]:
        return [
            signal
            for batch in self.batches
            if batch.session_id == session_id
            for signal in batch.payload.get("signals", [])
        ]

    async def reported_webdriver(self, session_id: str) -> bool:
        return any(
            signal.get("type") == "env" and signal.get("webdriver") is True
            for batch in self.batches
            if batch.session_id == session_id
            for signal in batch.payload.get("signals", [])
        )

    async def count_batches_since(self, session_id: str, since: datetime) -> int:
        return sum(
            batch.session_id == session_id and batch.received_at > since for batch in self.batches
        )

    async def add_batch(self, batch: SignalBatch) -> None:
        batch.id = len(self.batches) + 1
        self.batches.append(batch)

    async def increment_rejected_batches(self, session_id: str) -> None:
        if session := self.rows.get(session_id):
            session.rejected_signal_batches += 1


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, delta: timedelta) -> None:
        self.now += delta


def session_cookie(response: Response) -> Morsel[str]:
    """The session cookie from the response's Set-Cookie header, with its attributes."""
    return SimpleCookie(response.headers["set-cookie"])[SESSION_COOKIE]


def with_session(session_id: str) -> dict[str, str]:
    """Request headers that send ``session_id`` in the session cookie."""
    return {"Cookie": f"{SESSION_COOKIE}={session_id}"}
