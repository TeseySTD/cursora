"""The Risk Engine's decisions and their order.

A module of its own, imported by the evaluator, the rules and the sensitivity mapping alike, so
none of them has to import another just for the enum.
"""

from enum import StrEnum


class Decision(StrEnum):
    ALLOW = "allow"
    CHALLENGE = "challenge"
    BLOCK = "block"


# From the most lenient to the strictest.
_SEVERITY = {Decision.ALLOW: 0, Decision.CHALLENGE: 1, Decision.BLOCK: 2}


def severity(decision: Decision) -> int:
    """Rank of ``decision``: a higher one never lets more through."""
    return _SEVERITY[decision]


def strictest(first: Decision, *others: Decision) -> Decision:
    return max((first, *others), key=severity)
