"""Pydantic request/response schemas of the risk module."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from cursora_api.modules.risk.evaluator import Decision
from cursora_api.modules.sessions.models import SessionState
from cursora_api.modules.sessions.schemas import Signal


class AssessRequest(BaseModel):
    """What the widget sends to get a decision for the visitor's session."""

    model_config = ConfigDict(extra="forbid")

    # The route-CAPTCHA stage is assessed server-side after an answer, never requested.
    stage: Literal["initial", "checkbox"]
    signals: list[Signal] | None = None


class AssessResponse(BaseModel):
    decision: Decision
    state: SessionState
