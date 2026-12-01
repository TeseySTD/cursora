"""Test doubles for the risk module."""

from datetime import datetime
from typing import Any

from cursora_api.modules.risk.models import RiskDecision
from cursora_api.modules.risk.repository import DecisionRepository

_HUMAN_TRACE = [
    (0, 200, 300), (70, 214, 296), (120, 231, 288), (210, 240, 275), (260, 262, 270),
    (380, 270, 252), (430, 291, 249), (520, 300, 231), (640, 322, 226), (700, 330, 214),
    (810, 344, 212), (900, 351, 195), (1080, 371, 191), (1200, 380, 175),
]  # fmt: skip
HUMAN_MOVES: list[dict[str, Any]] = [
    {"type": "move", "t": float(t), "x": float(x), "y": float(y), "pointer": "mouse"}
    for t, x, y in _HUMAN_TRACE
]
"""1.2 s of uneven, curved pointer movement that fires no behavioural rule. Tests about other
rules send it so that a visitor without any movement (``low_activity``) does not mix in."""


class InMemoryDecisionRepository(DecisionRepository):
    """Keeps decision rows in a list instead of the database."""

    def __init__(self) -> None:
        self.rows: list[RiskDecision] = []

    async def add(self, decision: RiskDecision) -> None:
        decision.id = len(self.rows) + 1
        self.rows.append(decision)

    async def count_since(self, session_ids: list[str], since: datetime) -> int:
        return sum(row.session_id in session_ids and row.created_at > since for row in self.rows)
