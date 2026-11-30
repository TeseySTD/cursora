"""The Risk Engine's decisions and assessment stages.

A module of its own, imported by the evaluator, the rules, the sensitivity mapping and the ORM
model alike, so none of them has to import another just for the enums.
"""

from enum import StrEnum


class Decision(StrEnum):
    ALLOW = "allow"
    CHALLENGE = "challenge"
    BLOCK = "block"


class AssessmentStage(StrEnum):
    """The point of the visitor flow at which an assessment was made (MVP decisions, section 5)."""

    INITIAL = "initial"
    CHECKBOX = "checkbox"
    CHALLENGE = "challenge"


# From the most lenient to the strictest.
_SEVERITY = {Decision.ALLOW: 0, Decision.CHALLENGE: 1, Decision.BLOCK: 2}


def severity(decision: Decision) -> int:
    """Rank of ``decision``: a higher one never lets more through."""
    return _SEVERITY[decision]


def strictest(first: Decision, *others: Decision) -> Decision:
    return max((first, *others), key=severity)
