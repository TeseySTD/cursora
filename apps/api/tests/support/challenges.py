"""Test doubles and helpers for the challenges module."""

import math
from collections.abc import Sequence
from itertools import pairwise

from cursora_api.modules.challenges.models import Challenge, ChallengeStatus
from cursora_api.modules.challenges.repository import ChallengeRepository
from cursora_api.modules.challenges.route import Sample


class InMemoryChallengeRepository(ChallengeRepository):
    """Keeps challenges in a dict instead of the database, assigning ids like the identity."""

    def __init__(self) -> None:
        self.rows: dict[int, Challenge] = {}

    async def get(self, challenge_id: int) -> Challenge | None:
        return self.rows.get(challenge_id)

    async def replace_pending(self, challenge: Challenge) -> None:
        for row in self.rows.values():
            if row.session_id == challenge.session_id and row.status is ChallengeStatus.PENDING:
                row.status = ChallengeStatus.FAILED
        challenge.id = len(self.rows) + 1
        self.rows[challenge.id] = challenge

    async def settle(self, challenge_id: int, status: ChallengeStatus) -> bool:
        row = self.rows.get(challenge_id)
        if row is None or row.status is not ChallengeStatus.PENDING:
            return False
        row.status = status
        return True


def follow(route: Sequence[Sequence[float]], *, duration_ms: float = 3000) -> list[Sample]:
    """A drag along ``route`` from its first to its last point.

    The pace eases in and out, so the speed varies as a person's does and no speed rule fires.
    """
    steps = 60
    lengths = [math.dist(a, b) for a, b in pairwise(route)]
    total = sum(lengths)
    samples = []
    for step in range(steps + 1):
        # Distance covered so far, then the segment it falls on.
        remaining = (1 - math.cos(math.pi * step / steps)) / 2 * total
        for (ax, ay), (bx, by), length in zip(route, route[1:], lengths, strict=False):
            if remaining <= length:
                share = remaining / length
                samples.append(
                    Sample(
                        duration_ms * step / steps, ax + (bx - ax) * share, ay + (by - ay) * share
                    )
                )
                break
            remaining -= length
        else:  # rounding at the very end
            samples.append(Sample(duration_ms * step / steps, route[-1][0], route[-1][1]))
    return samples


def off_route(route: Sequence[Sequence[float]]) -> list[Sample]:
    """A drag that starts and ends right but passes far outside the canvas in between."""
    start, end = route[0], route[-1]
    return [
        Sample(0, start[0], start[1]),
        *(Sample(100 * i, start[0] + 1000, start[1] + 1000) for i in range(1, 30)),
        Sample(3000, end[0], end[1]),
    ]
