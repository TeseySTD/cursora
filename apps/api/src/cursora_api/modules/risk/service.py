"""Service layer of the risk module: use cases and business logic."""

from cursora_api.modules.risk.evaluator import Decision
from cursora_api.modules.risk.schemas import AssessRequest, AssessResponse
from cursora_api.modules.sessions.models import SessionState


class AssessmentService:
    async def assess(self, request: AssessRequest) -> AssessResponse:
        """STUB: a fixed ``allow``, so the widget and the API client can be built against the
        contract. TODO(team): features, rules, evaluator and the session transition (T4)."""
        return AssessResponse(decision=Decision.ALLOW, state=SessionState.VERIFIED)
