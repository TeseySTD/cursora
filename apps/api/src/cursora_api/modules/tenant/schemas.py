"""Pydantic request/response schemas of the tenant module."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from cursora_api.modules.risk.sensitivity import SENSITIVITY_MAX, SENSITIVITY_MIN

type Sensitivity = Annotated[int, Field(ge=SENSITIVITY_MIN, le=SENSITIVITY_MAX)]


class SiteResponse(BaseModel):
    """A site as the admin sees it. The secret key hash and the origins are not exposed."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    site_key: str
    sensitivity: Sensitivity


class SiteUpdate(BaseModel):
    """The only setting the MVP admin edits."""

    model_config = ConfigDict(extra="forbid")

    sensitivity: Sensitivity
