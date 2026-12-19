"""Public entry point: ``generate(params)``."""

from __future__ import annotations

import random
from dataclasses import dataclass, field, replace
from math import radians, tan
from typing import Tuple

from ..aabb import Aabb, Vec2, Vec3, min_clearance, overlap
from ..ballistics import (
    FIRST_HOP_V_ENTRY,
)
from .mathutil import ray_exit, unit_direction
from .model import Platform, Segment, Trajectory, TrajectoryError
from .params import TrajectoryParams
from .plan import plan_segment_kinds
from .presets import (
    _draw_spawn_count,
    _fit_drop_to_gap,
    _landing_size,
    _min_ramp_drop,
    _plan_checkpoints,
    max_gap_for,
    spawn_footprint,
)
from .steer import _finalize, _landing_shift, _ramp_neighbour_ok, _steer_into_course
from .waves import _generate_waves


@dataclass
class _Course:
    """Mutable state of the waves-off chain attempt (the restart loop scope)."""

    params: TrajectoryParams
    rng: random.Random
    kinds: list
    checkpoints: Tuple[int, ...]
    size: Vec3
    start_size: Vec3
    landing_size: Vec3
    ramp_height: float
    chain: list[Platform] = field(default_factory=list)
    headings: list[float] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)
    ramps: list[tuple[int, object]] = field(default_factory=list)
    yaw_sign: int = 0
    yaw_run: int = 0


def _start_size(params: TrajectoryParams, checkpoints: Tuple[int, ...], size: Vec3, spawn_count: int) -> Vec3:
    """Start slab size, widened to fit the spawn grid when one is explicit."""
    start_size = _landing_size(params, 0, checkpoints, base_size=size)
    if params.spawn_count is None:
        return start_size

    spawn_x, spawn_y = spawn_footprint(spawn_count)
    return (max(start_size[0], spawn_x), max(start_size[1], spawn_y), start_size[2])


def _reset(course: _Course) -> None:
    """Drop the previous attempt and lay the start platform (top face at z = 0)."""
    size = course.start_size
    first = Platform(
        index=0,
        center=(0.0, 0.0, 0.0),
        size=size,
        heading=0.0,
        aabb=Aabb.from_center_size((0.0, 0.0, -size[2] / 2), size),
    )
    course.chain = [first]
    course.headings = [0.0]
    course.segments = []
    course.ramps = []
    course.yaw_sign = 0
    course.yaw_run = 0


def _draw_drop(course: _Course, seg_index: int, rides_ramp: bool) -> tuple[float, bool]:
    """Draw one attempt's drop; the warm-up hop never rides a ramp."""
    params = course.params
    if rides_ramp:
        drop_lo = min(max(params.drop[0], 0.0, _min_ramp_drop(params)), params.drop[1])
    else:
        drop_lo = params.drop[0]
    drop = course.rng.uniform(drop_lo, params.drop[1])
    if seg_index == 0:
        # Fixed warm-up hop off the start platform: straight, never
        # uphill, and capped by first_gap_max.
        rides_ramp = False
        drop = abs(drop)
    return drop, rides_ramp


def _draw_gap(course: _Course, seg_index: int, rides_ramp: bool, drop: float) -> tuple[float, float] | None:
    """Draw the gap and refit the drop, or None when the pair is unreachable."""
    params = course.params
    rng = course.rng
    if rides_ramp:
        return drop, 0.0

    speed = FIRST_HOP_V_ENTRY if seg_index == 0 else params.v_entry
    if seg_index == 0:
        upper = min(params.first_gap_max, max_gap_for(drop, params.gap[1]))
        gap_lo = 0.0
    else:
        # Uphill hops cannot reach gap[0]: the slope-capped upper bound is
        # already below it, so they aim at the lower half of the reach instead
        # of failing forever.
        upper = max_gap_for(drop, params.gap[1])
        if drop >= 0.0:
            if upper < params.gap[0]:
                return None
            gap_lo = params.gap[0]
        else:
            gap_lo = min(params.gap[0], upper * 0.5)
    gap = rng.uniform(gap_lo, upper)
    if seg_index == 0 and gap <= 0.0:
        gap = upper * 0.5
    fitted = _fit_drop_to_gap(speed, gap, drop, max(drop, params.drop[1]))
    if fitted is None:
        return None
    drop, gap = fitted
    if gap < gap_lo:
        return None
    return drop, gap


def _draw_turn(course: _Course, seg_index: int) -> float:
    """Draw one attempt's turn (the warm-up hop always turns 0)."""
    params = course.params
    rng = course.rng
    yaw_sign, yaw_run = course.yaw_sign, course.yaw_run
    forced_flip = yaw_run >= 2 and yaw_sign != 0
    if forced_flip and yaw_sign > 0 and params.turn[0] < 0:
        turn = rng.uniform(params.turn[0], 0.0)
    elif forced_flip and yaw_sign < 0 and params.turn[1] > 0:
        turn = rng.uniform(0.0, params.turn[1])
    else:
        turn = rng.uniform(params.turn[0], params.turn[1])
    if seg_index == 0:
        turn = 0.0
    return turn


def _ramp_hop(course: _Course, platform_index: int, prev: Platform, d, exit_dist: float,
              heading: float, drop: float):
    """Ramp and landing slab of a ramp hop, or None when the ramp clips."""
    from ..ramps import SurfRamp, landing_point  # ramps imports this module: keep this local

    params = course.params
    bx, by = -d[1], d[0]  # SurfRamp.base_dir for side=+1
    offset = exit_dist + params.ramp_entry_offset + params.ramp_length / 2
    ramp = SurfRamp(
        center=(
            prev.center[0] + d[0] * offset + bx * params.ramp_base_width / 2,
            prev.center[1] + d[1] * offset + by * params.ramp_base_width / 2,
            prev.center[2] - course.ramp_height / 2,
        ),
        length=params.ramp_length,
        base_width=params.ramp_base_width,
        slope_deg=params.ramp_slope,
        heading=heading,
        side=1,
    )
    earlier_platforms = [p.aabb for p in course.chain[:-1]]
    earlier_ramps = [placed.aabb for _, placed in course.ramps]
    if overlap(ramp.aabb, prev.aabb):
        return None
    if earlier_platforms and min_clearance(ramp.aabb, earlier_platforms) < params.clearance:
        return None
    if earlier_ramps and min_clearance(ramp.aabb, earlier_ramps) < params.clearance:
        return None
    # ``SurfRamp.exit_point`` reports the wedge's mid-height z; the rider leaves
    # at the ridge top, which is flush with the predecessor's top face.
    exit_x, exit_y, _ = ramp.exit_point()
    landing = landing_point(
        (exit_x, exit_y, prev.center[2]),
        ramp.exit_velocity(params.ramp_entry_speed),
        target_z=prev.center[2] - drop,
    )
    candidate_size: Vec3 = _landing_size(params, platform_index, course.checkpoints,
                                         base_size=course.landing_size)
    landing_half: Vec2 = (candidate_size[0] / 2, candidate_size[1] / 2)
    landing_exit = ray_exit(landing_half, d)
    shift = _landing_shift(prev, ramp, landing, landing_half, params)
    center = (
        landing[0] + d[0] * (landing_exit + shift),
        landing[1] + d[1] * (landing_exit + shift),
        prev.center[2] - drop,
    )
    return ramp, candidate_size, center


def _flat_hop(course: _Course, platform_index: int, prev: Platform, d, exit_dist: float,
              drop: float, gap: float):
    """Landing slab (size, centre) of a plain ballistic hop."""
    params = course.params
    candidate_size = _landing_size(params, platform_index, course.checkpoints,
                                   base_size=course.size)
    # Bug 6: see _generate_waves (landing entry ray, not 2*exit).
    dist = exit_dist + gap + ray_exit((candidate_size[0] / 2, candidate_size[1] / 2), d)
    center = (prev.center[0] + d[0] * dist, prev.center[1] + d[1] * dist, prev.center[2] - drop)
    return candidate_size, center


def _clear(course: _Course, candidate: Platform, candidate_ramp, prev: Platform) -> bool:
    """Clearance against every earlier slab, every ramp and the hop's own wedge."""
    params = course.params
    earlier_platforms = [p.aabb for p in course.chain[:-1]]
    earlier_ramps = [placed.aabb for _, placed in course.ramps]
    # Every earlier platform except the immediate predecessor must keep its distance
    if earlier_platforms and min_clearance(candidate.aabb, earlier_platforms) < params.clearance:
        return False
    # Every ramp must be cleared; the candidate's own landing ramp only must not overlap
    if earlier_ramps and min_clearance(candidate.aabb, earlier_ramps) < params.clearance:
        return False
    if candidate_ramp is not None and overlap(candidate.aabb, candidate_ramp.aabb):
        return False
    if candidate_ramp is not None and (
        not _ramp_neighbour_ok(candidate_ramp.aabb, prev.aabb)
        or not _ramp_neighbour_ok(candidate_ramp.aabb, candidate.aabb)
    ):
        return False
    return True


def _commit(course: _Course, seg_index: int, candidate: Platform, candidate_ramp,
            rides_ramp: bool, gap: float, drop: float, turn: float, heading: float) -> None:
    """Append the accepted hop and update the yaw drift state."""
    course.chain.append(candidate)
    course.segments.append(Segment(seg_index, seg_index + 1, gap, drop, turn, rides_ramp))
    if candidate_ramp is not None:
        course.ramps.append((seg_index, candidate_ramp))
    course.headings.append(heading)
    sign = (turn > 0) - (turn < 0)
    if sign == 0:
        course.yaw_sign, course.yaw_run = 0, 0
    elif sign == course.yaw_sign:
        course.yaw_run += 1
    else:
        course.yaw_sign, course.yaw_run = sign, 1


def _place_segment(course: _Course, seg_index: int) -> bool:
    """Try up to ``params.max_attempts`` candidates for platform ``seg_index + 1``."""
    params = course.params
    rides_ramp = course.kinds[seg_index] if seg_index < len(course.kinds) else False
    platform_index = seg_index + 1
    for _ in range(params.max_attempts):
        drop, rides_ramp = _draw_drop(course, seg_index, rides_ramp)
        hop = _draw_gap(course, seg_index, rides_ramp, drop)
        if hop is None:
            continue

        drop, gap = hop
        turn = _draw_turn(course, seg_index)
        prev = course.chain[-1]
        heading, turn = _steer_into_course(
            prev, course.headings[-1], turn, params, course.yaw_sign, course.yaw_run
        )
        d = unit_direction(heading)
        prev_half: Vec2 = (prev.size[0] / 2, prev.size[1] / 2)
        exit_dist = ray_exit(prev_half, d)
        candidate_ramp = None
        if rides_ramp:
            # The wedge's ridge line is offset W/2 from its box centre, so the
            # centre is pushed sideways (see _ramp_hop).
            built = _ramp_hop(course, platform_index, prev, d, exit_dist, heading, drop)
            if built is None:
                continue

            candidate_ramp, candidate_size, center = built
            gap = 0.0
        else:
            candidate_size, center = _flat_hop(
                course, platform_index, prev, d, exit_dist, drop, gap
            )
        candidate = Platform(
            index=platform_index,
            center=center,
            size=candidate_size,
            heading=heading,
            aabb=Aabb.from_center_size(
                (center[0], center[1], center[2] - candidate_size[2] / 2), candidate_size
            ),
        )
        if not _clear(course, candidate, candidate_ramp, prev):
            continue

        _commit(course, seg_index, candidate, candidate_ramp, rides_ramp, gap, drop, turn, heading)
        return True

    return False


def _attempt_chain(course: _Course) -> bool:
    """One full chain attempt from a fresh start; False when a segment runs out."""
    _reset(course)
    for seg_index in range(course.params.count - 1):
        if not _place_segment(course, seg_index):
            return False

    return True


def _assemble(course: _Course, restarts: int, decks, checkpoints: Tuple[int, ...],
              spawn_count: int) -> Trajectory:
    """Build the immutable trajectory from the accepted chain."""
    chain, headings, segments, ramps = course.chain, course.headings, course.segments, course.ramps
    # The segment leaving platform i is the one that arrives at i + 1; the last platform repeats it
    last = len(chain) - 1
    platforms = tuple(
        Platform(index, p.center, p.size, headings[-1] if index == last else headings[index + 1], p.aabb)
        for index, p in enumerate(chain)
    )
    bounds = platforms[0].aabb
    for platform in platforms[1:]:
        bounds = bounds.union(platform.aabb)
    for _, ramp in ramps:
        bounds = bounds.union(ramp.aabb)
    return Trajectory(
        course.params,
        platforms,
        tuple(segments),
        restarts,
        bounds,
        tuple(ramps),
        decks,
        (),
        checkpoints,
        spawn_count,
    )


def generate(params: TrajectoryParams | None = None, **overrides) -> Trajectory:
    """Generate a trajectory with given parameters.

    Args:
        params: Optional initial parameters.
        **overrides: Override specific parameter values.

    Returns:
        Generated trajectory.

    Raises:
        TrajectoryError: If generation fails after max_restarts attempts.
    """
    base = params if params is not None else TrajectoryParams()
    params = replace(base, **overrides)
    params.validate()

    rng = random.Random(params.seed)  # restarts keep consuming this stream
    spawn_count = _draw_spawn_count(params, rng)
    checkpoints = _plan_checkpoints(params, rng)
    if params.waves_enabled:
        return _generate_waves(params, rng, spawn_count, checkpoints)

    size = params.platform_size
    landing_size: Vec3 = (
        size[0] * params.landing_scale,
        size[1] * params.landing_scale,
        size[2],
    )
    kinds, decks = plan_segment_kinds(
        params.count - 1,
        params.ramp_every,
        params.max_flat_streak,
        rng,
    )
    course = _Course(
        params=params,
        rng=rng,
        kinds=kinds,
        checkpoints=checkpoints,
        size=size,
        start_size=_start_size(params, checkpoints, size, spawn_count),
        landing_size=landing_size,
        ramp_height=params.ramp_base_width * tan(radians(params.ramp_slope)),
    )
    restarts = 0
    while True:
        if _attempt_chain(course):
            break

        if restarts >= params.max_restarts:
            raise TrajectoryError(f"no valid chain after {restarts} restarts: {params!r}")
        restarts += 1

    return _finalize(
        _assemble(course, restarts, decks, checkpoints, spawn_count),
        rng,
    )
