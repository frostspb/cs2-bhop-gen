"""The tier-wave chain builder (the restart loop)."""

from __future__ import annotations

import random
from math import radians, tan
from typing import Tuple

from ..aabb import Aabb, Vec2, Vec3, min_clearance, overlap
from ..ballistics import (
    FIRST_HOP_V_ENTRY,
    reach_limit,
)
from .mathutil import ray_exit, unit_direction, wrap_angle
from .model import Platform, Segment, Trajectory, TrajectoryError
from .params import TrajectoryParams
from .plan import _plan_wave_kinds
from .presets import (
    _fit_drop_to_gap,
    _landing_size,
    _min_ramp_drop,
    max_gap_for,
    spawn_footprint,
)
from .steer import (
    _cross_tier_ok,
    _flatten_tier_plan,
    _landing_shift,
    _plan_wave_tiers,
    _sample_turn,
    _steer_into_course,
)
from .wave_candidates import _assemble_waves, _choose_candidate, _push_receiver_options


def _generate_waves(
    params: TrajectoryParams,
    rng: random.Random,
    spawn_count: int = 1,
    checkpoints: Tuple[int, ...] = (0,),
) -> Trajectory:
    from ..ramps import SurfRamp, landing_point  # ramps imports this module: keep this local

    # The validator owns the push-exit prism height; import it lazily
    # (reachability imports this module at load time).

    size = params.platform_size
    start_size = _landing_size(params, 0, checkpoints, base_size=size)
    if params.spawn_count is not None:
        spawn_x, spawn_y = spawn_footprint(spawn_count)
        start_size = (
            max(start_size[0], spawn_x),
            max(start_size[1], spawn_y),
            start_size[2],
        )
    ramp_height = params.ramp_base_width * tan(radians(params.ramp_slope))
    landing_size: Vec3 = (
        size[0] * params.landing_scale,
        size[1] * params.landing_scale,
        size[2],
    )
    total_segments = params.count - 1
    plans = _plan_wave_tiers(total_segments, params, rng)
    specs, tier_segments = _flatten_tier_plan(plans, params)
    kinds, decks = _plan_wave_kinds(total_segments, params, specs, rng)

    restarts = 0
    while True:
        first = Platform(
            index=0,
            center=(0.0, 0.0, 0.0),
            size=start_size,
            heading=0.0,
            aabb=Aabb.from_center_size((0.0, 0.0, -start_size[2] / 2), start_size),
        )
        chain: list[Platform] = [first]
        headings: list[float] = [0.0]
        segments: list[Segment] = []
        ramps: list[tuple[int, SurfRamp]] = []
        ramp_entries: list[tuple[int, SurfRamp, int]] = []
        platform_tiers: list[int] = [0]
        shafts: list[tuple[int, Aabb]] = []
        yaw_sign = 0
        yaw_run = 0
        failed = False

        for seg_index in range(total_segments):
            spec = specs[seg_index]
            rides_ramp = spec.descent and kinds[seg_index]
            placed = False
            for _ in range(params.max_attempts):
                if spec.descent:
                    if rides_ramp:
                        drop_lo = min(
                            max(params.drop[0], 0.0, _min_ramp_drop(params)),
                            params.drop[1],
                        )
                    else:
                        drop_lo = params.drop[0]
                    drop = rng.uniform(drop_lo, params.drop[1])
                    forced_flip = yaw_run >= 2 and yaw_sign != 0
                    turn = _sample_turn(rng, params, forced_flip, yaw_sign)
                    if seg_index == 0:
                        # Fixed warm-up hop off the start platform: straight,
                        # never uphill, and capped by first_gap_max.
                        rides_ramp = False
                        drop = abs(drop)
                        turn = 0.0
                        upper = min(
                            params.first_gap_max,
                            max_gap_for(drop, params.gap[1]),
                        )
                        gap = rng.uniform(0.0, upper)
                        if gap <= 0.0:
                            gap = upper * 0.5
                        fitted = _fit_drop_to_gap(
                            FIRST_HOP_V_ENTRY,
                            gap,
                            drop,
                            max(drop, params.drop[1]),
                        )
                        if fitted is None:
                            continue
                        drop, gap = fitted
                    elif rides_ramp:
                        gap = 0.0
                    else:
                        upper = max_gap_for(drop, params.gap[1])
                        if upper < params.gap[0]:
                            continue
                        gap = rng.uniform(params.gap[0], upper)
                        fitted = _fit_drop_to_gap(
                            params.v_entry, gap, drop, params.drop[1]
                        )
                        if fitted is None:
                            continue
                        drop, gap = fitted
                        if gap < params.gap[0]:
                            continue
                else:
                    drop = float(spec.drop)
                    forced_flip = yaw_run >= 2 and yaw_sign != 0
                    if spec.ascent_kind == "push":
                        # Bug 5 / user spec: the booster always launches along
                        # the arrival heading, so the push segment never turns.
                        turn = 0.0
                        gap = 0.0
                    else:
                        if spec.step == 0:
                            turn = _sample_turn(
                                rng, params, forced_flip, yaw_sign, nonzero=True
                            )
                        else:
                            turn = 0.0
                        limit = reach_limit(params.v_entry, drop)
                        if limit is None:
                            continue
                        allowed_max_gap = min(max_gap_for(drop, params.gap[1]), limit)
                        gap_lo = min(params.gap[0], allowed_max_gap * 0.5)
                        gap = rng.uniform(gap_lo, allowed_max_gap)

                heading = wrap_angle(headings[-1] + turn)
                if (
                    spec.descent
                    and seg_index > 0
                    and spec.tier != specs[seg_index - 1].tier
                ):
                    # Z-shaped course: the hop leaving a new tier's receiving
                    # checkpoint platform takes a forced 90/180 degree turn.
                    # After a push the receiver sits right beside its shaft, so
                    # a 180 would fold back over the entry: alternate +-90.
                    turns = params.tier_turns
                    if specs[seg_index - 1].ascent_kind == "push":
                        forced = 90.0 if spec.tier % 2 else -90.0
                    else:
                        forced = turns[(spec.tier - 1) % len(turns)]
                    heading = wrap_angle(headings[-1] + forced)
                    turn = wrap_angle(heading - headings[-1])
                prev = chain[-1]
                heading, turn = _steer_into_course(
                    prev, headings[-1], turn, params, yaw_sign, yaw_run
                )
                d = unit_direction(heading)
                prev_half: Vec2 = (prev.size[0] / 2, prev.size[1] / 2)
                exit_dist = ray_exit(prev_half, d)
                earlier_platforms = [p.aabb for p in chain[:-1]]
                earlier_ramps = [ramp.aabb for _, ramp in ramps]

                candidate_ramp = None
                if rides_ramp:
                    bx, by = -d[1], d[0]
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
                    if not _cross_tier_ok(
                        ramp.aabb,
                        spec.tier,
                        chain,
                        platform_tiers,
                        ramp_entries,
                        params.clearance_z,
                    ):
                        continue
                    if any(overlap(ramp.aabb, shaft) for _, shaft in shafts):
                        continue
                    exit_x, exit_y, _ = ramp.exit_point()
                    landing = landing_point(
                        (exit_x, exit_y, prev.center[2]),
                        ramp.exit_velocity(params.ramp_entry_speed),
                        target_z=prev.center[2] - drop,
                    )
                    # The landing slab is pushed past the wedge far end by
                    # RAMP_EDGE_CLEARANCE so the rider exits the ridge cleanly
                    # instead of landing under the slab edge.
                    candidate_ramp = ramp
                    candidate_size: Vec3 = _landing_size(
                        params, seg_index + 1, checkpoints, base_size=landing_size
                    )
                    landing_half: Vec2 = (candidate_size[0] / 2, candidate_size[1] / 2)
                    landing_exit = ray_exit(landing_half, d)
                    shift = _landing_shift(prev, ramp, landing, landing_half, params)
                    center = (
                        landing[0] + d[0] * (landing_exit + shift),
                        landing[1] + d[1] * (landing_exit + shift),
                        prev.center[2] - drop,
                    )
                    gap = 0.0
                else:
                    candidate_size = _landing_size(
                        params, seg_index + 1, checkpoints, base_size=size
                    )
                    # Bug 6: the centre distance is the predecessor's exit ray
                    # plus the gap plus the *landing's* entry ray (platform
                    # sizes differ for checkpoints/finish), so the nearest-edge
                    # 2D distance matches the drawn gap.
                    dist = (
                        exit_dist
                        + gap
                        + ray_exit((candidate_size[0] / 2, candidate_size[1] / 2), d)
                    )
                    center = (
                        prev.center[0] + d[0] * dist,
                        prev.center[1] + d[1] * dist,
                        prev.center[2] - drop,
                    )

                if spec.ascent_kind == "push":
                    # Vertical ascent: the trigger_push launches the player
                    # straight up out of a shaft centred over the entry
                    # platform, so the receiver must NOT cover the shaft exit.
                    # It is shifted forward along the departure heading (on the
                    # dominant XY axis, which keeps the axis-wise gap the
                    # validator reads exactly PUSH_EXIT_GAP) and never sits on
                    # top of the shaft prism.  Prefer a 96 u shaft and fall
                    # back to the 64 u minimum when clearance requires it.
                    base_receiver_size = _landing_size(
                        params, seg_index + 1, checkpoints, base_size=size
                    )
                    options = _push_receiver_options(
                        prev, d, drop, heading, seg_index, chain, base_receiver_size
                    )
                else:
                    candidate = Platform(
                        index=seg_index + 1,
                        center=center,
                        size=candidate_size,
                        heading=heading,
                        aabb=Aabb.from_center_size(
                            (center[0], center[1], center[2] - candidate_size[2] / 2),
                            candidate_size,
                        ),
                    )
                    options = [(candidate, None)]

                chosen = _choose_candidate(
                    options,
                    candidate_ramp,
                    prev,
                    spec.tier,
                    chain,
                    platform_tiers,
                    ramp_entries,
                    ramps,
                    shafts,
                    params,
                )
                if chosen is None:
                    continue
                candidate, shaft = chosen

                chain.append(candidate)
                platform_tiers.append(spec.tier)
                segments.append(
                    Segment(
                        seg_index,
                        seg_index + 1,
                        gap,
                        drop,
                        turn,
                        rides_ramp,
                        not spec.descent,
                    )
                )
                if candidate_ramp is not None:
                    ramps.append((seg_index, candidate_ramp))
                    ramp_entries.append((seg_index, candidate_ramp, spec.tier))
                if shaft is not None:
                    shafts.append((seg_index, shaft))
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

    return _assemble_waves(
        chain,
        segments,
        headings,
        ramps,
        shafts,
        plans,
        tier_segments,
        decks,
        checkpoints,
        spawn_count,
        restarts,
        params,
        rng,
    )
