"""Pydantic request/response schemas of the risk module."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from cursora_api.modules.risk.decision import Decision
from cursora_api.modules.sessions.schemas import Signal
from cursora_api.modules.sessions.service import SessionState


class AssessRequest(BaseModel):
    """What the widget sends to get a decision for the visitor's session."""

    model_config = ConfigDict(extra="forbid")

    # The route-CAPTCHA stage is assessed server-side after an answer, never requested.
    stage: Literal["initial", "checkbox"]
    # The widget's buffered signals at the checkbox click; assessed with the stored ones.
    signals: list[Signal] | None = None


class AssessResponse(BaseModel):
    """The decision and the session state it left. Never the score, the rules (BR-11) or the
    session id, which stays in the HttpOnly cookie."""

    decision: Decision
    state: SessionState
