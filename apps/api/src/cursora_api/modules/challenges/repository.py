"""Persistence layer of the challenges module: database access via SQLAlchemy sessions."""

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from cursora_api.modules.challenges.models import Challenge, ChallengeStatus


class ChallengeRepository:
    """Reads and writes ``challenges`` rows."""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def get(self, challenge_id: int) -> Challenge | None:
        return await self._db.get(Challenge, challenge_id)

    async def replace_pending(self, challenge: Challenge) -> None:
        """Store ``challenge`` and mark the session's other pending ones failed, in one commit,
        so a session has one pending challenge."""
        await self._db.execute(
            update(Challenge)
            .where(
                Challenge.session_id == challenge.session_id,
                Challenge.status == ChallengeStatus.PENDING,
            )
            .values(status=ChallengeStatus.FAILED)
        )
        self._db.add(challenge)
        await self._db.commit()

    async def settle(self, challenge_id: int, status: ChallengeStatus) -> bool:
        """Move a pending challenge to ``status`` in one conditional UPDATE.

        Returns False if it was not pending any more, so of two parallel answers only one
        counts.
        """
        settled = await self._db.scalar(
            update(Challenge)
            .where(Challenge.id == challenge_id, Challenge.status == ChallengeStatus.PENDING)
            .values(status=status)
            .returning(Challenge.id)
        )
        await self._db.commit()
        return settled is not None
