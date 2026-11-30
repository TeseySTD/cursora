"""The route CAPTCHA rules: how a route is drawn and when a trajectory counts as following it.

Pure: no I/O and no clock. The randomness is passed in, so routes are reproducible in tests.
All numbers are from the MVP decisions, section 6.
"""

import math
from collections.abc import Sequence
from datetime import timedelta
from itertools import pairwise
from random import Random
from typing import NamedTuple

CANVAS_WIDTH = 320
CANVAS_HEIGHT = 160
# Allowed distance, in canvas pixels, from the route and from its two ends.
TOLERANCE = 22
ROUTE_POINTS = 4
# Keeps every point away from the canvas edge, and consecutive points apart.
MARGIN = 20
MIN_SEGMENT_LENGTH = 60

CHALLENGE_TTL = timedelta(minutes=2)
# Failed answers after which the session is blocked (D7).
MAX_ATTEMPTS = 3

# A human needs time to drag along the route; a script that replays it instantly or waits out
# the page does not look like one.
MIN_DURATION_MS = 800
MAX_DURATION_MS = 20_000
# Share of samples that has to stay within the tolerance of the route.
MIN_SHARE_ON_ROUTE = 0.9

type Point = tuple[float, float]


class Sample(NamedTuple):
    """One pointer sample of the visitor's drag: milliseconds since the pointer went down."""

    t: float
    x: float
    y: float


def generate_route(rng: Random) -> list[list[float]]:
    """A polyline of ``ROUTE_POINTS`` points inside the canvas, at least ``MARGIN`` from its
    edges and ``MIN_SEGMENT_LENGTH`` between consecutive points."""
    route: list[list[float]] = []
    while len(route) < ROUTE_POINTS:
        point = [
            float(rng.randint(MARGIN, CANVAS_WIDTH - MARGIN)),
            float(rng.randint(MARGIN, CANVAS_HEIGHT - MARGIN)),
        ]
        # Rejection sampling: most of the canvas is far enough from any point, so this is short.
        if not route or math.dist(route[-1], point) >= MIN_SEGMENT_LENGTH:
            route.append(point)
    return route


def distance_to_segment(point: Point, start: Point, end: Point) -> float:
    """Distance from ``point`` to the segment ``start``-``end`` (not to its infinite line)."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length_squared = dx * dx + dy * dy
    if length_squared == 0:
        return math.dist(point, start)
    along = ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length_squared
    along = min(1.0, max(0.0, along))
    return math.dist(point, (start[0] + along * dx, start[1] + along * dy))


def distance_to_route(point: Point, route: Sequence[Point]) -> float:
    return min(distance_to_segment(point, a, b) for a, b in pairwise(route))


def validate_trajectory(
    route: Sequence[Sequence[float]], trajectory: Sequence[Sample], tolerance: float
) -> bool:
    """Whether the drag follows the route.

    It has to start within ``tolerance`` of the first route point, end within it of the last,
    keep at least 90 % of its samples within it of the polyline, and last between 800 ms and
    20 s (last ``t`` minus first ``t``).
    """
    if len(trajectory) < 2 or len(route) < 2:
        return False
    points = [(float(x), float(y)) for x, y in route]
    first, last = trajectory[0], trajectory[-1]
    if not MIN_DURATION_MS <= last.t - first.t <= MAX_DURATION_MS:
        return False
    if math.dist((first.x, first.y), points[0]) > tolerance:
        return False
    if math.dist((last.x, last.y), points[-1]) > tolerance:
        return False
    on_route = sum(distance_to_route((s.x, s.y), points) <= tolerance for s in trajectory)
    return on_route / len(trajectory) >= MIN_SHARE_ON_ROUTE
