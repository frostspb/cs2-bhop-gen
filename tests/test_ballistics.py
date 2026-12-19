"""Unit tests for the directed ``trigger_push`` solver and the 2D edge gap."""

from math import atan2, degrees

import pytest

from bhop_gen.geometry.aabb import Aabb
from bhop_gen.geometry.ballistics import (
    PUSH_APEX_EXTRA,
    PUSH_ENGINE_SCALE,
    edge_gap_2d,
    emitted_push_speed,
    push_solution,
)


@pytest.mark.parametrize("rise", [256.0, 512.0, 1024.0])
def test_push_solution_apex_and_landing(rise: float) -> None:
    solution = push_solution((0.0, 0.0, 0.0), rise, (144.0, 0.0))
    assert solution.apex_height == pytest.approx(rise + PUSH_APEX_EXTRA)
    assert solution.landing_xy == (144.0, 0.0)
    assert solution.point_at(solution.flight_time)[2] == pytest.approx(rise)
    assert 300.0 < solution.speed < 1400.0
    assert solution.pitch < 0.0  # Source 2 pitch: negative is up
    assert solution.yaw == pytest.approx(0.0)


def test_push_solution_diagonal_yaw_follows_target() -> None:
    solution = push_solution((10.0, -20.0, 100.0), 612.0, (154.0, 124.0))
    assert solution.yaw == pytest.approx(degrees(atan2(144.0, 144.0)))
    assert solution.run == pytest.approx((144.0**2 + 144.0**2) ** 0.5)
    assert solution.pitch == pytest.approx(-degrees(atan2(solution.vz, solution.vh)))


def test_push_solution_apex_extra_range() -> None:
    with pytest.raises(ValueError):
        push_solution((0.0, 0.0, 0.0), 512.0, (144.0, 0.0), apex_extra=47.0)
    with pytest.raises(ValueError):
        push_solution((0.0, 0.0, 0.0), 512.0, (144.0, 0.0), apex_extra=65.0)
    assert push_solution((0.0, 0.0, 0.0), 512.0, (144.0, 0.0), apex_extra=64.0).apex_extra == 64.0


def test_emitted_push_speed_applies_engine_scale() -> None:
    solution = push_solution((0.0, 0.0, 0.0), 512.0, (144.0, 0.0))
    emitted = emitted_push_speed(solution)
    assert isinstance(emitted, int)
    # The entity speed is the analytic speed times the engine launch margin:
    # round(speed * PUSH_ENGINE_SCALE).
    assert emitted == int(solution.speed * PUSH_ENGINE_SCALE + 0.5)
    # A scale of 1.0 gives the full analytic speed; the production margin (1.10)
    # sits above it, and any non-positive scale is rejected.
    assert emitted_push_speed(solution, 1.0) == int(solution.speed + 0.5)
    assert emitted > emitted_push_speed(solution, 1.0)
    with pytest.raises(ValueError):
        emitted_push_speed(solution, 0.0)
    with pytest.raises(ValueError):
        emitted_push_speed(solution, -1.0)


def test_edge_gap_2d_aligned_diagonal_and_overlapping() -> None:
    a = Aabb.from_bounds((0.0, 0.0, 0.0), (100.0, 100.0, 10.0))
    assert edge_gap_2d(a, a.translated((150.0, 0.0, 0.0))) == pytest.approx(50.0)
    assert edge_gap_2d(a, a.translated((150.0, 200.0, 0.0))) == pytest.approx((50.0**2 + 100.0**2) ** 0.5)
    assert edge_gap_2d(a, a.translated((50.0, 0.0, 0.0))) == 0.0
