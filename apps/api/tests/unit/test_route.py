"""The route CAPTCHA rules (MVP decisions, section 6): generation and trajectory validation."""

import itertools
import math
from random import Random

import pytest
from support.challenges import follow

from cursora_api.modules.challenges.route import (
    CANVAS_HEIGHT,
    CANVAS_WIDTH,
    MARGIN,
    MIN_SEGMENT_LENGTH,
    ROUTE_POINTS,
    TOLERANCE,
    Sample,
    distance_to_segment,
    generate_route,
    validate_trajectory,
)

ROUTE = [[20.0, 20.0], [100.0, 120.0], [200.0, 40.0], [300.0, 140.0]]


def check(trajectory: list[Sample]) -> bool:
    return validate_trajectory(ROUTE, trajectory, TOLERANCE)


@pytest.mark.parametrize("seed", range(200))
def test_generated_routes_fit_the_canvas_and_have_long_segments(seed: int) -> None:
    route = generate_route(Random(seed))

    assert len(route) == ROUTE_POINTS
    for x, y in route:
        assert MARGIN <= x <= CANVAS_WIDTH - MARGIN
        assert MARGIN <= y <= CANVAS_HEIGHT - MARGIN
    for a, b in itertools.pairwise(route):
        assert math.dist(a, b) >= MIN_SEGMENT_LENGTH


def test_the_same_seed_gives_the_same_route_and_others_differ() -> None:
    assert generate_route(Random(1)) == generate_route(Random(1))
    assert len({str(generate_route(Random(seed))) for seed in range(20)}) > 1


@pytest.mark.parametrize(
    ("point", "expected"),
    [
        ((50, 10), 10),  # beside the middle of the segment
        ((-30, 0), 30),  # before the start: the distance is to the start point, not the line
        ((103, 4), 5),  # past the end: to the end point
    ],
)
def test_distance_to_segment(point: tuple[float, float], expected: float) -> None:
    assert distance_to_segment(point, (0, 0), (100, 0)) == pytest.approx(expected)


def test_distance_to_a_zero_length_segment_is_to_its_point() -> None:
    assert distance_to_segment((3, 4), (0, 0), (0, 0)) == 5


def shifted(samples: list[Sample], dx: float, dy: float) -> list[Sample]:
    return [Sample(s.t, s.x + dx, s.y + dy) for s in samples]


def test_a_perfect_drag_passes() -> None:
    assert check(follow(ROUTE))


def test_a_drag_within_the_tolerance_passes() -> None:
    # Everywhere 10 px off the route, but the ends stay inside the tolerance too.
    assert check(shifted(follow(ROUTE), 0, -10))


def test_a_drag_off_the_route_fails() -> None:
    assert not check(shifted(follow(ROUTE), 0, -40))


def test_a_drag_straight_from_start_to_end_fails() -> None:
    samples = [
        Sample(30 * i, 20 + 280 * i / 60, 20 + 120 * i / 60) for i in range(61)
    ]  # a diagonal: the route bends away from it
    assert not check(samples)


def test_a_drag_that_leaves_the_route_for_a_while_passes_above_90_percent() -> None:
    samples = follow(ROUTE)
    # 5 of 61 samples (8 %) strayed, with the first and last on the route.
    for i in range(20, 25):
        samples[i] = Sample(samples[i].t, 160, 150)
    assert check(samples)


def test_a_drag_that_strays_for_more_than_10_percent_fails() -> None:
    samples = follow(ROUTE)
    # 7 of 61 samples (11 %).
    for i in range(20, 27):
        samples[i] = Sample(samples[i].t, 160, 150)
    assert not check(samples)


def test_a_drag_that_starts_too_far_from_the_first_point_fails() -> None:
    samples = follow(ROUTE)
    samples[0] = Sample(0, 20 + TOLERANCE + 1, 20)
    # The first sample is also within the tolerance of the route's first segment, so only the
    # start rule rejects it.
    assert not check(samples)


def test_a_drag_that_ends_too_far_from_the_last_point_fails() -> None:
    samples = follow(ROUTE)
    samples[-1] = Sample(samples[-1].t, 300 - TOLERANCE - 1, 140)
    assert not check(samples)


def test_the_start_and_end_tolerance_is_inclusive() -> None:
    samples = follow(ROUTE)
    samples[0] = Sample(0, 20 + TOLERANCE, 20)
    samples[-1] = Sample(samples[-1].t, 300, 140 - TOLERANCE)
    assert check(samples)


@pytest.mark.parametrize(
    ("duration_ms", "passes"),
    [(799, False), (800, True), (20_000, True), (20_001, False), (100, False)],
)
def test_the_duration_must_be_between_800_ms_and_20_s(duration_ms: float, passes: bool) -> None:
    assert check(follow(ROUTE, duration_ms=duration_ms)) is passes


def test_the_duration_is_last_t_minus_first_t_not_the_absolute_time() -> None:
    late = [Sample(s.t + 50_000, s.x, s.y) for s in follow(ROUTE)]
    assert check(late)


@pytest.mark.parametrize("count", [0, 1])
def test_too_few_samples_fail(count: int) -> None:
    assert not check(follow(ROUTE)[:count])
