"""Geometry and ballistics tests for mirrored surf ramp pairs."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from math import radians, tan

import pytest

from bhop_gen.geometry.aabb import overlap
from bhop_gen.geometry.ballistics import RAMP_LANDING_MARGIN
from bhop_gen.geometry.ramp_pair import (
    PAIR_BASE_GAP,
    PAIR_CROSS_DROP,
    PAIR_CROSS_GAP,
    PAIR_EXIT_BOOST,
    PAIR_EXIT_CLEARANCE,
    PAIR_EXIT_HEIGHT,
    PAIR_LATERAL_SHIFT,
    PAIR_LATERAL_SPEED_MAX,
    PAIR_MIN_MAP_COUNT,
    PAIR_OVERLAP,
    PAIR_RIDGE_GAP,
    PAIR_WEDGE_LENGTH,
    Crossover,
    RampPair,
    _ridge_top_mid,
    build_ramp_pair,
    pair_wedge_length,
)
from bhop_gen.geometry.ramps import BOOST, GRAVITY, SurfRamp
from bhop_gen.geometry.trajectory import unit_direction

Vec3 = tuple[float, float, float]

#: (name, ramp_entry_speed, ramp_slope, ramp_entry_offset) of easy/medium/hard.
PRESET_CASES = (
    ("easy", 380.0, 50.0, 48.0),
    ("medium", 380.0, 50.0, 64.0),
    ("hard", 400.0, 52.0, 80.0),
)

BASE_WIDTH = 128.0
PREV_TOP = 256.0
EXIT_XY = (32.0, -48.0)


def _build(
    entry_speed: float = 380.0,
    slope_deg: float = 50.0,
    entry_offset: float = 64.0,
    heading: float = 0.0,
    prev_top: float = PREV_TOP,
    exit_xy: tuple[float, float] = EXIT_XY,
    base_width: float = BASE_WIDTH,
) -> tuple[RampPair, tuple[float, float]]:
    d = unit_direction(heading)
    pair = build_ramp_pair(
        prev_top=prev_top,
        heading=heading,
        d=d,
        exit_xy=exit_xy,
        entry_offset=entry_offset,
        base_width=base_width,
        slope_deg=slope_deg,
    )
    return pair, d


def _local(point: Vec3, origin_xy: tuple[float, float], d: tuple[float, float]) -> Vec3:
    """Express ``point`` in the travel frame: (along d, lateral right r, z)."""
    dx = point[0] - origin_xy[0]
    dy = point[1] - origin_xy[1]
    right = (d[1], -d[0])
    return (dx * d[0] + dy * d[1], dx * right[0] + dy * right[1], point[2])


def _frame_samples(pair: RampPair, d: tuple[float, float], entry_speed: float) -> list[Vec3]:
    points: list[Vec3] = [pair.first.center, pair.second.center]
    points.extend(pair.first.vertices())
    points.extend(pair.second.vertices())
    points.append(pair.crossover(entry_speed).point)
    return [_local(point, EXIT_XY, d) for point in points]


def test_pair_constants_match_contract() -> None:
    assert PAIR_WEDGE_LENGTH == 448.0
    assert PAIR_OVERLAP == 0.375
    assert PAIR_BASE_GAP == 16.0
    assert PAIR_CROSS_GAP == -PAIR_WEDGE_LENGTH * PAIR_OVERLAP == -168.0
    assert PAIR_CROSS_DROP == 64.0
    assert PAIR_RIDGE_GAP == 2 * BASE_WIDTH + PAIR_BASE_GAP == 272.0
    assert PAIR_LATERAL_SHIFT == 240.0
    assert PAIR_LATERAL_SPEED_MAX == 480.0
    assert PAIR_EXIT_CLEARANCE == 96.0
    assert PAIR_EXIT_HEIGHT == 96.0
    assert PAIR_EXIT_BOOST == pytest.approx(1.39)
    assert PAIR_MIN_MAP_COUNT == 24
    assert RAMP_LANDING_MARGIN == 24.0


def test_wedge_pair_geometry_and_offsets() -> None:
    entry_offset = 64.0
    pair, d = _build(entry_offset=entry_offset)
    first, second = pair.ramps
    assert (first, second) == (pair.first, pair.second)
    # Trough: A's ridge is left of the travel axis, B's right; both bases look
    # towards the axis and their low edges sit PAIR_BASE_GAP apart across it
    # (symmetrically about the axis).  The vertical walls are on the outside.
    assert first.side == -1
    assert second.side == 1
    assert first.heading == second.heading == 0.0

    wedge_length = pair_wedge_length()
    assert wedge_length == PAIR_WEDGE_LENGTH == 448.0
    assert first.length == second.length == wedge_length

    width = BASE_WIDTH
    half_gap = PAIR_RIDGE_GAP / 2.0
    height = width * tan(radians(50.0))
    assert first.height == pytest.approx(height, abs=1e-9)
    assert first.center[2] + first.height / 2 == pytest.approx(PREV_TOP, abs=1e-9)

    # A's ridge line sits half_gap to the LEFT of the travel axis and starts at
    # ramp_entry_offset.
    a_start, a_end = first.vertices()[:2]
    assert a_start[2] == pytest.approx(PREV_TOP, abs=1e-9)
    assert a_end[2] == pytest.approx(PREV_TOP, abs=1e-9)
    la_start = _local(a_start, EXIT_XY, d)
    la_end = _local(a_end, EXIT_XY, d)
    assert la_start[1] == pytest.approx(-half_gap, abs=1e-9)
    assert la_end[1] == pytest.approx(-half_gap, abs=1e-9)
    assert la_start[0] == pytest.approx(entry_offset, abs=1e-9)
    assert la_end[0] == pytest.approx(entry_offset + wedge_length, abs=1e-9)
    assert _local(first.center, EXIT_XY, d)[1] == pytest.approx(-half_gap + width / 2, abs=1e-9)
    assert first.base_dir == pytest.approx((d[1], -d[0]))  # A's base towards +lateral (the axis)
    # A's face falls from its ridge towards the axis: the base corners are lower
    # and one base_width to the right of the ridge corners.
    assert min(_local(v, EXIT_XY, d)[1] for v in first.vertices()) == pytest.approx(-half_gap, abs=1e-9)
    assert max(_local(v, EXIT_XY, d)[1] for v in first.vertices()) == pytest.approx(
        -half_gap + width, abs=1e-9
    )

    # B's ridge top is PAIR_CROSS_DROP lower and half_gap to the RIGHT of the axis.
    b_start, b_end = second.vertices()[:2]
    assert b_start[2] == pytest.approx(PREV_TOP - PAIR_CROSS_DROP, abs=1e-9)
    assert b_end[2] == pytest.approx(PREV_TOP - PAIR_CROSS_DROP, abs=1e-9)
    lb_start = _local(b_start, EXIT_XY, d)
    lb_end = _local(b_end, EXIT_XY, d)
    assert lb_start[1] == pytest.approx(half_gap, abs=1e-9)
    assert lb_end[1] == pytest.approx(half_gap, abs=1e-9)
    b_start_along = entry_offset + wedge_length * (1.0 - PAIR_OVERLAP)
    assert lb_start[0] == pytest.approx(b_start_along, abs=1e-9)
    assert lb_end[0] == pytest.approx(b_start_along + wedge_length, abs=1e-9)
    assert lb_start[0] == pytest.approx(entry_offset + wedge_length + PAIR_CROSS_GAP, abs=1e-9)
    assert _local(second.center, EXIT_XY, d)[1] == pytest.approx(
        half_gap - width / 2, abs=1e-9
    )
    # B's face falls from its ridge towards the axis (towards A's base edge).
    assert second.base_dir == pytest.approx((-d[1], d[0]))
    laterals = [_local(v, EXIT_XY, d)[1] for v in second.vertices()]
    assert min(laterals) == pytest.approx(half_gap - width, abs=1e-9)
    assert max(laterals) == pytest.approx(half_gap, abs=1e-9)
    # Base gap: the two base edges sit PAIR_BASE_GAP apart, symmetric about the axis.
    a_base_lateral = max(_local(v, EXIT_XY, d)[1] for v in first.vertices())
    b_base_lateral = min(laterals)
    assert b_base_lateral - a_base_lateral == pytest.approx(PAIR_BASE_GAP, abs=1e-9)
    assert a_base_lateral == pytest.approx(-PAIR_BASE_GAP / 2.0, abs=1e-9)
    assert b_base_lateral == pytest.approx(PAIR_BASE_GAP / 2.0, abs=1e-9)

    # Longitudinal overlap: A's far end is L * PAIR_OVERLAP past B's near end.
    assert la_end[0] - lb_start[0] == pytest.approx(
        wedge_length * PAIR_OVERLAP, abs=1e-9
    )
    assert la_end[0] - lb_start[0] == pytest.approx(168.0, abs=1e-9)
    assert pair.pair_length == pytest.approx(wedge_length * (2.0 - PAIR_OVERLAP), abs=1e-9)
    assert pair.pair_length == pytest.approx(728.0, abs=1e-9)
    assert pair.pair_length == pytest.approx(lb_end[0] - la_start[0], abs=1e-9)

    # Ridge top height difference between the two wedges.
    a_top = first.center[2] + first.height / 2
    b_top = second.center[2] + second.height / 2
    assert a_top - b_top == pytest.approx(PAIR_CROSS_DROP, abs=1e-9)


def test_aabbs_are_disjoint_and_union_is_exposed() -> None:
    pair, _ = _build()
    first, second = pair.ramps
    assert not overlap(first.aabb, second.aabb)
    assert pair.aabb == first.aabb.union(second.aabb)
    for ramp in pair.ramps:
        for point in ramp.vertices():
            assert pair.aabb.contains_point(point)


@pytest.mark.parametrize("name,entry_speed,slope_deg,entry_offset", PRESET_CASES)
def test_crossover_lands_inside_second_face(
    name: str, entry_speed: float, slope_deg: float, entry_offset: float
) -> None:
    pair, d = _build(entry_speed=entry_speed, slope_deg=slope_deg, entry_offset=entry_offset)
    first, second = pair.ramps
    cross = pair.crossover(entry_speed)
    assert isinstance(cross, Crossover)
    assert cross.forward_speed == pytest.approx(entry_speed * BOOST, abs=1e-9)

    origin = _ridge_top_mid(first)  # A ridge_top_mid (start of the overlap window)
    ridge_start = second.vertices()[0]  # B ridge_top_start
    base_dir = second.base_dir
    point = cross.point
    delta = (point[0] - ridge_start[0], point[1] - ridge_start[1])
    along = delta[0] * d[0] + delta[1] * d[1]
    lateral = delta[0] * base_dir[0] + delta[1] * base_dir[1]

    # The point lies on the face plane of B, p = ridge_gap - shift down from the ridge.
    ridge_top_z = second.center[2] + second.height / 2
    expected_p = 2 * second.base_width + PAIR_BASE_GAP - PAIR_LATERAL_SHIFT
    assert lateral == pytest.approx(expected_p, abs=1e-6)
    assert point[2] == pytest.approx(
        ridge_top_z - lateral * tan(radians(slope_deg)), abs=1e-6
    )
    assert second.aabb.contains_point(point)

    # Landing margins from the ridge line, the base edge and both ridge ends.
    assert lateral >= RAMP_LANDING_MARGIN
    assert second.base_width - lateral >= RAMP_LANDING_MARGIN
    assert along >= RAMP_LANDING_MARGIN
    assert second.length - along >= RAMP_LANDING_MARGIN

    # Upper half of B's face, lateral speed within the expected band and under the cap.
    assert lateral < second.base_width / 2.0
    assert 460.0 < cross.lateral_speed < 478.0
    assert cross.lateral_speed < PAIR_LATERAL_SPEED_MAX
    assert cross.lateral_speed == pytest.approx(
        abs(PAIR_LATERAL_SHIFT) / cross.time, abs=1e-9
    )

    # Analytic self-consistency of the ballistic crossover (right of A's ridge).
    t = cross.time
    fall = origin[2] - point[2]
    assert fall == pytest.approx(0.5 * GRAVITY * t * t, abs=1e-6)
    right = (d[1], -d[0])
    assert PAIR_LATERAL_SHIFT > 0.0
    assert point[0] == pytest.approx(
        origin[0] + d[0] * cross.forward_speed * t + right[0] * PAIR_LATERAL_SHIFT, abs=1e-6
    )
    assert point[1] == pytest.approx(
        origin[1] + d[1] * cross.forward_speed * t + right[1] * PAIR_LATERAL_SHIFT, abs=1e-6
    )


@pytest.mark.parametrize("name,entry_speed,slope_deg,entry_offset", PRESET_CASES)
def test_late_crossover_lands_inside_second_face(
    name: str, entry_speed: float, slope_deg: float, entry_offset: float
) -> None:
    pair, d = _build(entry_speed=entry_speed, slope_deg=slope_deg, entry_offset=entry_offset)
    cross = pair.crossover(entry_speed, launch="late")
    assert cross.forward_speed == pytest.approx(entry_speed * BOOST, abs=1e-9)
    assert cross.lateral_speed < PAIR_LATERAL_SPEED_MAX

    second = pair.second
    ridge_start = second.vertices()[0]
    base_dir = second.base_dir
    point = cross.point
    delta = (point[0] - ridge_start[0], point[1] - ridge_start[1])
    along = delta[0] * d[0] + delta[1] * d[1]
    lateral = delta[0] * base_dir[0] + delta[1] * base_dir[1]
    ridge_top_z = second.center[2] + second.height / 2
    assert lateral == pytest.approx(
        2 * second.base_width + PAIR_BASE_GAP - PAIR_LATERAL_SHIFT, abs=1e-6
    )
    assert lateral < second.base_width / 2.0
    assert point[2] == pytest.approx(
        ridge_top_z - lateral * tan(radians(slope_deg)), abs=1e-6
    )
    assert second.aabb.contains_point(point)
    assert lateral >= RAMP_LANDING_MARGIN
    assert second.base_width - lateral >= RAMP_LANDING_MARGIN
    assert along >= RAMP_LANDING_MARGIN
    assert second.length - along >= RAMP_LANDING_MARGIN


@pytest.mark.parametrize("name,entry_speed,slope_deg,entry_offset", PRESET_CASES)
def test_crossover_clearance_and_near_end_height(
    name: str, entry_speed: float, slope_deg: float, entry_offset: float
) -> None:
    pair, d = _build(entry_speed=entry_speed, slope_deg=slope_deg, entry_offset=entry_offset)
    first, second = pair.ramps
    cross = pair.crossover(entry_speed)
    origin = _ridge_top_mid(first)
    ridge_start = second.vertices()[0]
    ridge_top_z = second.center[2] + second.height / 2
    right = (d[1], -d[0])
    base_dir = second.base_dir
    slope_tan = tan(radians(slope_deg))
    width = second.base_width
    t = cross.time

    def rider_xy(s: float) -> tuple[float, float]:
        frac = s / t
        return (
            origin[0] + d[0] * cross.forward_speed * s + right[0] * PAIR_LATERAL_SHIFT * frac,
            origin[1] + d[1] * cross.forward_speed * s + right[1] * PAIR_LATERAL_SHIFT * frac,
        )

    def rider_z(s: float) -> float:
        return origin[2] - 0.5 * GRAVITY * s * s

    def surface_z(xy: tuple[float, float]) -> float:
        u = (xy[0] - ridge_start[0]) * base_dir[0] + (xy[1] - ridge_start[1]) * base_dir[1]
        if u <= 0:
            return ridge_top_z
        if u <= width:
            return ridge_top_z - u * slope_tan
        return ridge_top_z - width * slope_tan

    def clearance(s: float) -> float:
        return rider_z(s) - surface_z(rider_xy(s))

    samples = 200
    assert samples - 1 >= 100
    for index in range(1, samples):
        assert clearance(t * index / samples) > 0.0

    # Once over B's footprint the approach is monotone, ending at zero clearance.
    tail = [clearance(t * index / 100) for index in range(60, 101)]
    assert tail[-1] == pytest.approx(0.0, abs=1e-6)
    assert all(tail[index + 1] < tail[index] for index in range(len(tail) - 1))

    # B's near ridge end shares the along-travel station of A's middle, so the
    # rider leaves A PAIR_CROSS_DROP above B's ridge top.
    assert origin[2] - ridge_top_z >= 20.0


def test_headings_preserve_local_geometry() -> None:
    headings = (0.0, 37.0, 90.0, 180.0, -120.0)
    entry_speed = 380.0
    baseline_pair, baseline_d = _build(heading=headings[0])
    baseline = _frame_samples(baseline_pair, baseline_d, entry_speed)
    baseline_cross = baseline_pair.crossover(entry_speed)

    for heading in headings[1:]:
        pair, d = _build(heading=heading)
        samples = _frame_samples(pair, d, entry_speed)
        assert len(samples) == len(baseline)
        for got, expected in zip(samples, baseline):
            assert got[0] == pytest.approx(expected[0], abs=1e-9)
            assert got[1] == pytest.approx(expected[1], abs=1e-9)
            assert got[2] == pytest.approx(expected[2], abs=1e-9)

        cross = pair.crossover(entry_speed)
        assert cross.forward_speed == pytest.approx(baseline_cross.forward_speed, abs=1e-9)
        assert cross.lateral_speed == pytest.approx(baseline_cross.lateral_speed, abs=1e-9)
        assert cross.time == pytest.approx(baseline_cross.time, abs=1e-9)


def test_invalid_inputs_raise_value_error() -> None:
    base = dict(
        prev_top=PREV_TOP,
        heading=0.0,
        d=(1.0, 0.0),
        exit_xy=EXIT_XY,
        entry_offset=64.0,
        base_width=BASE_WIDTH,
        slope_deg=50.0,
    )

    for base_width in (0.0, -128.0):
        with pytest.raises(ValueError):
            build_ramp_pair(**{**base, "base_width": base_width})
    for slope_deg in (44.9, 55.1, 0.0, 90.0):
        with pytest.raises(ValueError):
            build_ramp_pair(**{**base, "slope_deg": slope_deg})
    for d in ((1.0, 1.0), (0.0, 0.0), (0.5, 0.0), (float("nan"), 0.0)):
        with pytest.raises(ValueError):
            build_ramp_pair(**{**base, "d": d})

    assert pair_wedge_length() == PAIR_WEDGE_LENGTH == 448.0
    pair, _ = _build()
    with pytest.raises(ValueError):
        pair.crossover(380.0, launch="unknown")
    with pytest.raises(ValueError):
        pair.crossover(380.0, launch="")


def test_deterministic_frozen_and_pair_validation() -> None:
    first_pair, _ = _build()
    second_pair, _ = _build()
    assert first_pair == second_pair
    assert hash(first_pair) == hash(second_pair)

    cross_a = first_pair.crossover(380.0)
    cross_b = second_pair.crossover(380.0)
    assert cross_a == cross_b
    assert hash(cross_a) == hash(cross_b)

    with pytest.raises(FrozenInstanceError):
        first_pair.first = first_pair.second  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        cross_a.time = 0.0  # type: ignore[misc]
    with pytest.raises(ValueError):
        RampPair(first=first_pair.second, second=first_pair.first)

    assert isinstance(first_pair.first, SurfRamp)
    assert isinstance(first_pair.second, SurfRamp)
    assert first_pair.exit_point() == pytest.approx(first_pair.second.exit_point(), abs=1e-12)
    # Two wedges, two speed-ups: the pair exits at PAIR_EXIT_BOOST.
    assert first_pair.exit_velocity(380.0) == pytest.approx(
        first_pair.second.exit_velocity(380.0, boost=PAIR_EXIT_BOOST), abs=1e-12
    )
    assert abs(first_pair.exit_velocity(380.0)[0]) == pytest.approx(380.0 * PAIR_EXIT_BOOST)
