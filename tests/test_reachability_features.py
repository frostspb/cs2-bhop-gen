"""Rule 3 (mirrored ramp pairs): the four ``ramp_pair_*`` findings in isolation.

The ``pair_exit_height`` check is covered in tests/test_ramp_pair_exit_height.py.

Every fixture starts from a real generated Medium trajectory (count 30) whose
first ramp pair is located by a small seed search.  A single geometric mutation
(``dataclasses.replace`` on the ``Trajectory`` / ``RampPair`` / the landing
``Platform``) then breaks exactly one pair rule.

Assertions are scoped to the pair's own segment index, so unrelated findings on
neighbouring segments (a narrowed landing slab widens the next hop's edge gap)
never hide the code under test.  Every pair rule is a ``warning``.
"""

from __future__ import annotations

import dataclasses
from functools import lru_cache

from bhop_gen.geometry.aabb import Aabb
from bhop_gen.geometry.ballistics import RAMP_LANDING_MARGIN
from bhop_gen.geometry.ramp_pair import (
    PAIR_LATERAL_SPEED_MAX,
    RampPair,
    _ridge_top_mid,
)
from bhop_gen.geometry.ramps import SurfRamp, landing_point
from bhop_gen.geometry.reachability import check_trajectory
from bhop_gen.geometry.trajectory import (
    Platform,
    Trajectory,
    TrajectoryParams,
    generate,
    pair_exit_origin,
)

PRESET = "medium"
COUNT = 30
SEED_SEARCH = 40

#: Lowers A's ridge top: the crossover fall shrinks, so the fixed lateral
#: displacement PAIR_LATERAL_SHIFT is covered in less time and v_lat rises.
LATERAL_DROP = 48.0
#: Shifts B along its base, i.e. towards the crossover point, eating the margin
#: the point keeps from B's ridge line (32 u margin - 24 u shift = 8 < 24).
FACE_OFFSET = 24.0
LANDING_SIZE = (128.0, 128.0, 64.0)
LANDING_TARGET_MARGIN = 10.0  # XY margin the narrowed slab leaves the landing point


# --- fixture search ---------------------------------------------------------


def _find(seed: int) -> tuple[Trajectory, int, RampPair] | None:
    """First ramp pair of ``seed`` with the pair's segment index, or ``None``."""
    params = TrajectoryParams.for_preset(PRESET, count=COUNT, seed=seed)
    trajectory = generate(params)
    if not trajectory.ramp_pairs:
        return None
    index, pair = trajectory.ramp_pairs[0]
    return trajectory, index, pair


def _landing_margin(case: tuple[Trajectory, int, RampPair]) -> float:
    """XY edge margin of the pair hop's ballistic landing point (validator math)."""
    trajectory, index, pair = case
    segment = trajectory.segments[index]
    landing = trajectory.platforms[segment.end]
    hop = landing_point(
        pair_exit_origin(pair),
        pair.exit_velocity(trajectory.params.ramp_entry_speed),
        target_z=trajectory.platforms[segment.start].center[2] - segment.drop,
    )
    return min(
        hop[0] - landing.aabb.min[0],
        landing.aabb.max[0] - hop[0],
        hop[1] - landing.aabb.min[1],
        landing.aabb.max[1] - hop[1],
    )


@lru_cache(maxsize=None)
def _first_case(min_landing_margin: float = 0.0) -> tuple[Trajectory, int, RampPair]:
    """First seed with a ramp pair whose hop landing keeps ``min_landing_margin``."""
    for seed in range(SEED_SEARCH):
        case = _find(seed)
        if case is not None and _landing_margin(case) >= min_landing_margin:
            return case
    raise AssertionError(f"no pair with landing margin >= {min_landing_margin}")


# --- helpers ----------------------------------------------------------------


def _findings(trajectory: Trajectory, segment_index: int) -> dict[str, object]:
    """Findings of the pair's own segment, keyed by code."""
    report = check_trajectory(trajectory, preset=PRESET)
    return {
        violation.code: violation
        for violation in report.violations
        if violation.segment_index == segment_index
    }


def _ramp(ramp: SurfRamp, dx: float = 0.0, dy: float = 0.0, dz: float = 0.0) -> SurfRamp:
    """A copy of ``ramp`` translated by ``(dx, dy, dz)``."""
    return SurfRamp(
        center=(ramp.center[0] + dx, ramp.center[1] + dy, ramp.center[2] + dz),
        length=ramp.length,
        base_width=ramp.base_width,
        slope_deg=ramp.slope_deg,
        heading=ramp.heading,
        side=ramp.side,
    )


def _with_pair(trajectory: Trajectory, index: int, pair: RampPair) -> Trajectory:
    return dataclasses.replace(trajectory, ramp_pairs=((index, pair),))


# --- the clean control ------------------------------------------------------


def test_generated_pair_trajectory_is_completely_clean() -> None:
    trajectory, index, pair = _first_case()
    assert pair.first.side == -1, "pair first wedge must be side -1 (trough wall outside)"
    assert pair.second.side == 1, "pair second wedge must be side +1 (trough wall outside)"

    report = check_trajectory(trajectory, preset=PRESET)
    assert report.ok, report.lines()
    assert not [v for v in report.violations if v.code.startswith("ramp_pair_")]
    assert _findings(trajectory, index) == {}, "the pair's segment must be clean"


# --- rule 3: ramp_pair_lateral_speed ----------------------------------------


def test_lateral_speed_flags_a_shallow_crossover() -> None:
    trajectory, index, pair = _first_case()
    assert _findings(trajectory, index) == {}, "control must be clean"

    # Lowering A's ridge top shortens the ballistic fall, so the constant lateral
    # displacement |PAIR_LATERAL_SHIFT| is covered in less time: v_lat rises.
    # A is also pushed forward until its middle launch aligns with B's near
    # ridge end, so the short hop still lands inside B's face from both
    # launches and only the speed rule fires.
    travel = pair.first.ridge_dir
    a_mid = _ridge_top_mid(pair.first)
    b_start = pair.second.vertices()[0]
    align = (b_start[0] - a_mid[0]) * travel[0] + (b_start[1] - a_mid[1]) * travel[1]
    low = _ramp(
        pair.first,
        dx=travel[0] * align,
        dy=travel[1] * align,
        dz=-LATERAL_DROP,
    )
    shallow = RampPair(first=low, second=pair.second)
    findings = _findings(_with_pair(trajectory, index, shallow), index)
    assert set(findings) == {"ramp_pair_lateral_speed"}, set(findings)

    violation = findings["ramp_pair_lateral_speed"]
    assert violation.segment_index == index
    assert violation.severity == "warning"
    assert violation.data["lateral_speed"] > PAIR_LATERAL_SPEED_MAX
    assert violation.message and "lateral speed" in violation.message


# --- rule 3: ramp_pair_face_margin ------------------------------------------


def test_face_margin_flags_a_wedge_shifted_into_the_landing_path() -> None:
    # The shift also walks B's exit point, hence the landing point: pick a case
    # whose clean landing margin absorbs FACE_OFFSET and still stays legal.
    floor = RAMP_LANDING_MARGIN + FACE_OFFSET + 4.0
    trajectory, index, pair = _first_case(min_landing_margin=floor)
    assert _findings(trajectory, index) == {}, "control must be clean"

    bx, by = pair.second.base_dir  # base_dir points from B's ridge towards the crossover point
    moved = RampPair(
        first=pair.first,
        second=_ramp(pair.second, dx=bx * FACE_OFFSET, dy=by * FACE_OFFSET),
    )
    findings = _findings(_with_pair(trajectory, index, moved), index)
    assert set(findings) == {"ramp_pair_face_margin"}, set(findings)

    violation = findings["ramp_pair_face_margin"]
    assert violation.segment_index == index
    assert violation.severity == "warning"
    assert violation.data["margin"] < RAMP_LANDING_MARGIN
    assert violation.message and "face margin" in violation.message


# --- rule 3: ramp_pair_crossover --------------------------------------------


def test_crossover_flags_an_obstacle_in_the_corridor() -> None:
    trajectory, index, pair = _first_case()
    assert _findings(trajectory, index) == {}, "control must be clean"

    # Independent corridor reconstruction: A's ridge-top middle -> crossover point.
    cross = pair.crossover(trajectory.params.ramp_entry_speed, launch="mid")
    corridor = Aabb.from_points([_ridge_top_mid(pair.first), cross.point])
    size = (32.0, 32.0, 32.0)
    obstacle = Platform(
        index=len(trajectory.platforms),
        center=corridor.center,
        size=size,
        heading=0.0,
        aabb=Aabb.from_center_size(corridor.center, size),
    )
    mutated = dataclasses.replace(trajectory, platforms=(*trajectory.platforms, obstacle))
    findings = _findings(mutated, index)
    assert set(findings) == {"ramp_pair_crossover"}, set(findings)

    violation = findings["ramp_pair_crossover"]
    assert violation.segment_index == index
    assert violation.severity == "warning"
    assert violation.data["obstacle"] == f"platform {obstacle.index}"
    assert violation.data["clearance"] == trajectory.params.clearance
    assert violation.message and "crossover corridor" in violation.message


def test_late_launcher_fall_off_is_flagged_when_b_is_shifted() -> None:
    trajectory, index, pair = _first_case()
    travel = pair.first.ridge_dir
    shift = 48.0
    moved = RampPair(
        first=pair.first,
        second=_ramp(
            pair.second,
            dx=-travel[0] * shift,
            dy=-travel[1] * shift,
        ),
    )
    report = check_trajectory(_with_pair(trajectory, index, moved), preset=PRESET)
    face = [
        v
        for v in report.violations
        if v.segment_index == index and v.code == "ramp_pair_face_margin"
    ]
    mid = [v for v in face if v.data["launch"] == "mid"]
    late = [v for v in face if v.data["launch"] == "late"]
    assert not mid, "the middle launch stays inside B after the shift"
    assert late, "the late launch falls off B's far end"
    assert late[0].data["margin"] < RAMP_LANDING_MARGIN


# --- rule 3: ramp_pair_landing_margin ---------------------------------------


def test_landing_margin_flags_a_narrow_landing_slab() -> None:
    trajectory, index, pair = _first_case()
    assert _findings(trajectory, index) == {}, "control must be clean"

    segment = trajectory.segments[index]
    landing = trajectory.platforms[segment.end]
    hop = landing_point(
        pair_exit_origin(pair),
        pair.exit_velocity(trajectory.params.ramp_entry_speed),
        target_z=trajectory.platforms[segment.start].center[2] - segment.drop,
    )
    half = LANDING_SIZE[0] / 2.0
    # Narrow slab, recentred so the ballistic landing point sits
    # LANDING_TARGET_MARGIN inside the +X edge: still inside, below the spec.
    center = (hop[0] - (half - LANDING_TARGET_MARGIN), hop[1], landing.center[2])
    narrow = Platform(
        index=landing.index,
        center=center,
        size=LANDING_SIZE,
        heading=landing.heading,
        aabb=Aabb.from_center_size(
            (center[0], center[1], center[2] - LANDING_SIZE[2] / 2.0), LANDING_SIZE
        ),
    )
    platforms = tuple(narrow if p.index == landing.index else p for p in trajectory.platforms)
    mutated = dataclasses.replace(trajectory, platforms=platforms)
    findings = _findings(mutated, index)
    assert set(findings) == {"ramp_pair_landing_margin"}, set(findings)

    violation = findings["ramp_pair_landing_margin"]
    assert violation.segment_index == index
    assert violation.severity == "warning"
    assert 0.0 <= violation.data["margin"] < RAMP_LANDING_MARGIN
    assert violation.data["platform"] == landing.index
    assert violation.message and "landing point" in violation.message
