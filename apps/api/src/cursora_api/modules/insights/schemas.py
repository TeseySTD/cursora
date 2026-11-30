"""Pydantic request/response schemas of the insights module."""

import datetime as dt

from pydantic import BaseModel


class DailyCounts(BaseModel):
    date: dt.date
    allow: int
    challenge: int
    block: int


class SummaryResponse(BaseModel):
    """Assessment counts: one per assessment, of every stage."""

    total: int
    allow: int
    challenge: int
    block: int
    daily: list[DailyCounts]
