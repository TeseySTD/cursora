"""Test doubles for the risk module."""

from datetime import datetime

from cursora_api.modules.risk.models import RiskDecision
from cursora_api.modules.risk.repository import DecisionRepository


class InMemoryDecisionRepository(DecisionRepository):
    """Keeps decision rows in a list instead of the database."""

    def __init__(self) -> None:
        self.rows: list[RiskDecision] = []

    async def add(self, decision: RiskDecision) -> None:
        decision.id = len(self.rows) + 1
        self.rows.append(decision)

    async def count_since(self, session_ids: list[str], since: datetime) -> int:
        return sum(row.session_id in session_ids and row.created_at > since for row in self.rows)
