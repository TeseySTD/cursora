"""Pydantic request/response schemas of the gate module."""

from enum import StrEnum


class GateVerdict(StrEnum):
    """What the gate tells Nginx about a request to a protected route."""

    PASS = "pass"
    # No usable session, or one that is not verified yet: send the visitor to the challenge.
    UNVERIFIED = "unverified"
    BLOCKED = "blocked"
