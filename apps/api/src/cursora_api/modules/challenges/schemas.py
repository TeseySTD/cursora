"""Pydantic request/response schemas of the challenges module."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from cursora_api.modules.risk.evaluator import Decision
from cursora_api.modules.sessions.models import SessionState

# [x, y] in canvas pixels.
type RoutePoint = Annotated[list[float], Field(min_length=2, max_length=2)]


class ChallengeResponse(BaseModel):
    """A route CAPTCHA: the canvas size, the allowed deviation and the polyline to follow."""

    id: int
    width: int
    height: int
    tolerance: int
    route: list[RoutePoint]


class TrajectoryPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Milliseconds since the pointer went down.
    t: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    x: Annotated[float, Field(allow_inf_nan=False)]
    y: Annotated[float, Field(allow_inf_nan=False)]


class AnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trajectory: list[TrajectoryPoint]


class AnswerResponse(BaseModel):
    decision: Decision
    state: SessionState
    attempts_left: int
