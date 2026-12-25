"""New ramp-pair tuning: base gap 16, p=32, and the PAIR_EXIT_HEIGHT landing rule."""

from __future__ import annotations

import dataclasses

import pytest

from bhop_gen.geometry.aabb import Aabb
from bhop_gen.geometry.ramp_pair import (
    PAIR_BASE_GAP,
    PAIR_CROSS_DROP,
    PAIR_EXIT_HEIGHT,
    PAIR_LATERAL_SHIFT,
    PAIR_LATERAL_SPEED_MAX,
    PAIR_RIDGE_GAP,
    RampPair,
    _right_of,
    build_ramp_pair,
)
from bhop_gen.geometry.reachability import check_trajectory
from bhop_gen.geometry.trajectory import Platform, Trajectory, TrajectoryParams, generate

PRESET = "medium"
COUNT = 24


def _build(slope_deg: float = 50.0) -> RampPair:
    return build_ramp_pair(
        prev_top=0.0,
        heading=0.0,
        d=(1.0, 0.0),
        exit_xy=(32.0, -48.0),
        entry_offset=64.0,
        base_width=128.0,
        slope_deg=slope_deg,
    )


def test_new_pair_constants_and_p() -> None:
    assert PAIR_BASE_GAP == 16.0
    assert PAIR_CROSS_DROP == 64.0
    assert PAIR_LATERAL_SHIFT == 240.0
    assert PAIR_EXIT_HEIGHT == 96.0
    assert PAIR_RIDGE_GAP == 2.0 * 128.0 + 16.0 == 272.0
    assert PAIR_RIDGE_GAP - PAIR_LATERAL_SHIFT == 32.0
    assert PAIR_LATERAL_SPEED_MAX == 480.0


def test_base_edges_are_16_apart() -> None:
    pair = _build(50.0)
    right = _right_of((1.0, 0.0))
    axis = (32.0, -48.0)

    def lateral_mid(wedge) -> float:
        base_start, base_end = wedge.vertices()[2], wedge.vertices()[3]
        mid = ((base_start[0] + base_end[0]) / 2.0, (base_start[1] + base_end[1]) / 2.0)
        return (mid[0] - axis[0]) * right[0] + (mid[1] - axis[1]) * right[1]

    a_lat = lateral_mid(pair.first)
    b_lat = lateral_mid(pair.second)
    assert b_lat - a_lat == pytest.approx(PAIR_BASE_GAP, abs=1e-9)
    assert a_lat == pytest.approx(-PAIR_BASE_GAP / 2.0, abs=1e-9)
    assert b_lat == pytest.approx(PAIR_BASE_GAP / 2.0, abs=1e-9)


@pytest.mark.parametrize("slope_deg", [50.0, 52.0])
def test_crossover_lands_p_32_below_the_cap(slope_deg: float) -> None:
    pair = _build(slope_deg)
    cross = pair.crossover(380.0)
    assert PAIR_RIDGE_GAP - PAIR_LATERAL_SHIFT == 32.0
    assert 460.0 < cross.lateral_speed < 478.0
    assert cross.lateral_speed < PAIR_LATERAL_SPEED_MAX


def _first_pair_trajectory() -> tuple[Trajectory, int, RampPair]:
    for seed in range(20):
        params = TrajectoryParams.for_preset(PRESET, count=COUNT, seed=seed)
        trajectory = generate(params)
        if trajectory.ramp_pairs:
            index, pair = trajectory.ramp_pairs[0]
            return trajectory, index, pair
    raise AssertionError("no paired trajectory found")


def _segment_findings(trajectory: Trajectory, index: int) -> dict[str, object]:
    report = check_trajectory(trajectory, preset=PRESET)
    return {
        violation.code: violation
        for violation in report.violations
        if violation.segment_index == index
    }


def test_integrated_landing_top_is_96_below_pair_exit() -> None:
    trajectory, index, pair = _first_pair_trajectory()
    segment = trajectory.segments[index]
    landing = trajectory.platforms[segment.end]
    assert pair.exit_point()[2] - landing.center[2] == pytest.approx(
        PAIR_EXIT_HEIGHT, abs=1e-6
    )
    assert "pair_exit_height" not in _segment_findings(trajectory, index)


def test_pair_exit_height_validator_fires_when_perturbed() -> None:
    trajectory, index, pair = _first_pair_trajectory()
    assert _segment_findings(trajectory, index) == {}, "control must be clean"

    segment = trajectory.segments[index]
    landing = trajectory.platforms[segment.end]
    center = (landing.center[0], landing.center[1], landing.center[2] + 4.0)
    shifted = Platform(
        index=landing.index,
        center=center,
        size=landing.size,
        heading=landing.heading,
        aabb=Aabb.from_center_size(
            (center[0], center[1], center[2] - landing.size[2] / 2.0), landing.size
        ),
    )
    platforms = tuple(shifted if p.index == landing.index else p for p in trajectory.platforms)
    mutated = dataclasses.replace(trajectory, platforms=platforms)
    findings = _segment_findings(mutated, index)
    assert set(findings) == {"pair_exit_height"}, set(findings)

    violation = findings["pair_exit_height"]
    assert violation.severity == "warning"
    assert violation.data["expected"] == PAIR_EXIT_HEIGHT
    assert violation.data["actual"] == pytest.approx(PAIR_EXIT_HEIGHT - 4.0, abs=1e-6)
