"""Public entry point: ``generate(params)``."""

from __future__ import annotations

import random
from dataclasses import replace
from math import radians, tan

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

    from ..ramps import SurfRamp, landing_point  # ramps imports this module: keep this local

    rng = random.Random(params.seed)  # restarts keep consuming this stream
    spawn_count = _draw_spawn_count(params, rng)
    checkpoints = _plan_checkpoints(params, rng)
    if params.waves_enabled:
        return _generate_waves(params, rng, spawn_count, checkpoints)
    size = params.platform_size
    start_size = _landing_size(params, 0, checkpoints, base_size=size)
    if params.spawn_count is not None:
        spawn_x, spawn_y = spawn_footprint(spawn_count)
        start_size = (
            max(start_size[0], spawn_x),
            max(start_size[1], spawn_y),
            start_size[2],
        )
    restarts = 0
    ramp_height = params.ramp_base_width * tan(radians(params.ramp_slope))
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

    def start() -> tuple[list[Platform], list[float], list[Segment], list[tuple[int, "SurfRamp"]]]:
        first = Platform(
            index=0,
            center=(0.0, 0.0, 0.0),
            size=start_size,
            heading=0.0,
            aabb=Aabb.from_center_size((0.0, 0.0, -start_size[2] / 2), start_size),
        )
        return [first], [0.0], [], []

    # headings[i] is the heading of the segment that arrives at platform i (headings[0] = 0)
    chain, headings, segments, ramps = start()
    yaw_sign = 0
    yaw_run = 0
    while True:
        failed = False
        for i in range(1, params.count):
            placed = False
            segment_index = i - 1
            rides_ramp = kinds[segment_index] if segment_index < len(kinds) else False
            for _ in range(params.max_attempts):
                if rides_ramp:
                    drop_lo = min(
                        max(params.drop[0], 0.0, _min_ramp_drop(params)),
                        params.drop[1],
                    )
                else:
                    drop_lo = params.drop[0]
                drop = rng.uniform(drop_lo, params.drop[1])
                if segment_index == 0:
                    # Fixed warm-up hop off the start platform: straight, never
                    # uphill, and capped by first_gap_max.
                    rides_ramp = False
                    drop = abs(drop)
                if rides_ramp:
                    gap = 0.0
                else:
                    speed = FIRST_HOP_V_ENTRY if segment_index == 0 else params.v_entry
                    if segment_index == 0:
                        upper = min(
                            params.first_gap_max,
                            max_gap_for(drop, params.gap[1]),
                        )
                        gap_lo = 0.0
                    else:
                        # Uphill hops cannot reach gap[0]: the slope-capped
                        # upper bound is already below it, so they aim at the
                        # lower half of the reach instead of failing forever.
                        upper = max_gap_for(drop, params.gap[1])
                        if drop >= 0.0:
                            if upper < params.gap[0]:
                                continue
                            gap_lo = params.gap[0]
                        else:
                            gap_lo = min(params.gap[0], upper * 0.5)
                    gap = rng.uniform(gap_lo, upper)
                    if segment_index == 0 and gap <= 0.0:
                        gap = upper * 0.5
                    fitted = _fit_drop_to_gap(
                        speed, gap, drop, max(drop, params.drop[1])
                    )
                    if fitted is None:
                        continue
                    drop, gap = fitted
                    if gap < gap_lo:
                        continue
                forced_flip = yaw_run >= 2 and yaw_sign != 0
                if forced_flip and yaw_sign > 0 and params.turn[0] < 0:
                    turn = rng.uniform(params.turn[0], 0.0)
                elif forced_flip and yaw_sign < 0 and params.turn[1] > 0:
                    turn = rng.uniform(0.0, params.turn[1])
                else:
                    turn = rng.uniform(params.turn[0], params.turn[1])
                if segment_index == 0:
                    turn = 0.0
                prev = chain[-1]
                heading, turn = _steer_into_course(
                    prev, headings[-1], turn, params, yaw_sign, yaw_run
                )

                d = unit_direction(heading)
                prev = chain[-1]
                prev_half: Vec2 = (prev.size[0] / 2, prev.size[1] / 2)
                exit_dist = ray_exit(prev_half, d)
                earlier_platforms = [p.aabb for p in chain[:-1]]
                earlier_ramps = [ramp.aabb for _, ramp in ramps]

                candidate_ramp = None
                if rides_ramp:
                    # The wedge's ridge line is offset W/2 from its box centre, so the centre
                    # is pushed sideways: the ridge top start is set back from the predecessor's
                    # edge by ramp_entry_offset.
                    bx, by = -d[1], d[0]  # SurfRamp.base_dir for side=+1
                    offset = exit_dist + params.ramp_entry_offset + params.ramp_length / 2
                    ramp = SurfRamp(
                        center=(
                            prev.center[0] + d[0] * offset + bx * params.ramp_base_width / 2,
                            prev.center[1] + d[1] * offset + by * params.ramp_base_width / 2,
                            prev.center[2] - ramp_height / 2,
                        ),
                        length=params.ramp_length,
                        base_width=params.ramp_base_width,
                        slope_deg=params.ramp_slope,
                        heading=heading,
                        side=1,
                    )
                    if overlap(ramp.aabb, prev.aabb):
                        continue
                    if earlier_platforms and min_clearance(ramp.aabb, earlier_platforms) < params.clearance:
                        continue
                    if earlier_ramps and min_clearance(ramp.aabb, earlier_ramps) < params.clearance:
                        continue
                    # ``SurfRamp.exit_point`` reports the wedge's mid-height z; the rider leaves
                    # at the ridge top, which is flush with the predecessor's top face.
                    exit_x, exit_y, _ = ramp.exit_point()
                    landing = landing_point(
                        (exit_x, exit_y, prev.center[2]),
                        ramp.exit_velocity(params.ramp_entry_speed),
                        target_z=prev.center[2] - drop,
                    )
                    # The landing slab is pushed past the wedge far end by
                    # RAMP_EDGE_CLEARANCE so the rider exits the ridge cleanly.
                    candidate_ramp = ramp
                    candidate_size: Vec3 = _landing_size(
                        params, i, checkpoints, base_size=landing_size
                    )
                    landing_half: Vec2 = (candidate_size[0] / 2, candidate_size[1] / 2)
                    landing_exit = ray_exit(landing_half, d)
                    shift = _landing_shift(prev, ramp, landing, landing_half, params)
                    center = (
                        landing[0] + d[0] * (landing_exit + shift),
                        landing[1] + d[1] * (landing_exit + shift),
                        prev.center[2] - drop,
                    )
                    gap = 0.0  # distance from the ramp's far edge to the platform's leading edge
                else:
                    candidate_size = _landing_size(params, i, checkpoints, base_size=size)
                    # Bug 6: see _generate_waves (landing entry ray, not 2*exit).
                    dist = (
                        exit_dist
                        + gap
                        + ray_exit((candidate_size[0] / 2, candidate_size[1] / 2), d)
                    )
                    center = (prev.center[0] + d[0] * dist, prev.center[1] + d[1] * dist, prev.center[2] - drop)

                candidate = Platform(
                    index=i,
                    center=center,
                    size=candidate_size,
                    heading=heading,
                    aabb=Aabb.from_center_size(
                        (center[0], center[1], center[2] - candidate_size[2] / 2),
                        candidate_size,
                    ),
                )

                # Every earlier platform except the immediate predecessor must keep its distance
                if earlier_platforms and min_clearance(candidate.aabb, earlier_platforms) < params.clearance:
                    continue
                # Every ramp must be cleared; the candidate's own landing ramp only must not overlap
                if earlier_ramps and min_clearance(candidate.aabb, earlier_ramps) < params.clearance:
                    continue
                if candidate_ramp is not None and overlap(candidate.aabb, candidate_ramp.aabb):
                    continue
                if candidate_ramp is not None and (
                    not _ramp_neighbour_ok(candidate_ramp.aabb, prev.aabb)
                    or not _ramp_neighbour_ok(candidate_ramp.aabb, candidate.aabb)
                ):
                    continue

                chain.append(candidate)
                segments.append(Segment(segment_index, i, gap, drop, turn, rides_ramp))
                if candidate_ramp is not None:
                    ramps.append((segment_index, candidate_ramp))
                headings.append(heading)
                sign = (turn > 0) - (turn < 0)
                if sign == 0:
                    yaw_sign, yaw_run = 0, 0
                elif sign == yaw_sign:
                    yaw_run += 1
                else:
                    yaw_sign, yaw_run = sign, 1
                placed = True
                break

            if not placed:
                failed = True
                break

        if not failed:
            break
        if restarts >= params.max_restarts:
            raise TrajectoryError(f"no valid chain after {restarts} restarts: {params!r}")
        restarts += 1
        chain, headings, segments, ramps = start()
        yaw_sign = 0
        yaw_run = 0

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
    return _finalize(
        Trajectory(
            params,
            platforms,
            tuple(segments),
            restarts,
            bounds,
            tuple(ramps),
            decks,
            (),
            checkpoints,
            spawn_count,
        ),
        rng,
    )
