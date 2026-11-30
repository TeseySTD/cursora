"""Service layer of the challenges module: use cases and business logic."""

from cursora_api.modules.challenges.schemas import (
    AnswerRequest,
    AnswerResponse,
    ChallengeResponse,
)
from cursora_api.modules.risk.evaluator import Decision
from cursora_api.modules.sessions.models import SessionState

STUB_CHALLENGE_ID = 1


class ChallengeService:
    """STUB: fixed data in the final shapes.

    TODO(team): route generation, validation and attempt counting (T5).
    """

    async def issue(self) -> ChallengeResponse:
        return ChallengeResponse(
            id=STUB_CHALLENGE_ID,
            width=320,
            height=160,
            tolerance=22,
            route=[[20, 20], [100, 120], [200, 40], [300, 140]],
        )

    async def answer(self, challenge_id: int, answer: AnswerRequest) -> AnswerResponse:
        return AnswerResponse(decision=Decision.ALLOW, state=SessionState.VERIFIED, attempts_left=3)
