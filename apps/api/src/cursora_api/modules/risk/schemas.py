"""Pydantic request/response schemas of the risk module."""

from datetime import datetime

from pydantic import BaseModel

from cursora_api.modules.risk.decision import Decision
from cursora_api.modules.sessions.service import SessionState


class DecisionResponse(BaseModel):
    """The decision on the visitor's session and the session it left.

    Never the score, the rules (BR-11) or the session id, which stays in the HttpOnly cookie.
    """

    decision: Decision
    state: SessionState
    expires_at: datetime
