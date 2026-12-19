"""The tier-wave chain builder (the restart loop)."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from math import radians, tan
from typing import Tuple

from ..aabb import Aabb, Vec2, Vec3, min_clearance, overlap
from ..ballistics import (
    FIRST_HOP_V_ENTRY,
    reach_limit,
)
from .mathutil import ray_exit, unit_direction, wrap_angle
from .model import Platform, Segment, Trajectory, TrajectoryError
from .pair_hop import _pair_hop
from .params import TrajectoryParams
from .plan_kinds import _plan_ramp_pairs, _plan_wave_kinds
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


@dataclass
class _Course:
    """Mutable state of one chain attempt (the restart loop scope)."""

    params: TrajectoryParams
    rng: random.Random
    specs: list
    kinds: list
    checkpoints: Tuple[int, ...]
    size: Vec3
    landing_size: Vec3
    pair_segments: frozenset[int] = frozenset()
    chain: list[Platform] = field(default_factory=list)
    headings: list[float] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)
    ramps: list[tuple[int, object]] = field(default_factory=list)
    pairs: list[tuple[int, object]] = field(default_factory=list)
    ramp_entries: list[tuple[int, object, int]] = field(default_factory=list)
    platform_tiers: list[int] = field(default_factory=list)
    shafts: list[tuple[int, Aabb]] = field(default_factory=list)
    yaw_sign: int = 0
    yaw_run: int = 0

    @property
    def ramp_solids(self) -> list[tuple[int, object]]:
        """Singles plus both wedges of every committed pair (clearance solids)."""
        pair_wedges = [
            (index, wedge) for index, pair in self.pairs for wedge in pair.ramps
        ]
        return list(self.ramps) + pair_wedges


def _descent_hop(rng: random.Random, params: TrajectoryParams, seg_index: int,
                 rides_ramp, yaw_sign: int, yaw_run: int):
    """Sample ``(drop, turn, gap)`` for a descent hop, or None to retry."""
    if rides_ramp:
        drop_lo = min(max(params.drop[0], 0.0, _min_ramp_drop(params)), params.drop[1])
    else:
        drop_lo = params.drop[0]
    drop = rng.uniform(drop_lo, params.drop[1])
    forced_flip = yaw_run >= 2 and yaw_sign != 0
    turn = _sample_turn(rng, params, forced_flip, yaw_sign)
    if seg_index == 0:
        # Fixed warm-up hop off the start platform: straight, never uphill,
        # and capped by first_gap_max.
        drop = abs(drop)
        upper = min(params.first_gap_max, max_gap_for(drop, params.gap[1]))
        gap = rng.uniform(0.0, upper)
        if gap <= 0.0:
            gap = upper * 0.5
        fitted = _fit_drop_to_gap(FIRST_HOP_V_ENTRY, gap, drop, max(drop, params.drop[1]))
        if fitted is None:
            return None
        return fitted[0], 0.0, fitted[1]
    if rides_ramp:
        return drop, turn, 0.0
    upper = max_gap_for(drop, params.gap[1])
    if upper < params.gap[0]:
        return None
    gap = rng.uniform(params.gap[0], upper)
    fitted = _fit_drop_to_gap(params.v_entry, gap, drop, params.drop[1])
    if fitted is None:
        return None
    drop, gap = fitted
    if gap < params.gap[0]:
        return None
    return drop, turn, gap


def _ascent_hop(rng: random.Random, params: TrajectoryParams, spec, yaw_sign: int, yaw_run: int):
    """Sample ``(drop, turn, gap)`` for an ascent hop, or None to retry."""
    drop = float(spec.drop)
    forced_flip = yaw_run >= 2 and yaw_sign != 0
    if spec.ascent_kind == "push":
        # Bug 5 / user spec: the booster always launches along
        # the arrival heading, so the push segment never turns.
        return drop, 0.0, 0.0
    if spec.step == 0:
        turn = _sample_turn(rng, params, forced_flip, yaw_sign, nonzero=True)
    else:
        turn = 0.0
    limit = reach_limit(params.v_entry, drop)
    if limit is None:
        return None
    allowed_max_gap = min(max_gap_for(drop, params.gap[1]), limit)
    gap_lo = min(params.gap[0], allowed_max_gap * 0.5)
    gap = rng.uniform(gap_lo, allowed_max_gap)
    return drop, turn, gap


def _segment_heading(course: _Course, seg_index: int, spec, turn: float):
    """Heading and effective turn of the next hop (forced tier turn plus steering)."""
    params = course.params
    base = course.headings[-1]
    heading = wrap_angle(base + turn)
    prev_spec = course.specs[seg_index - 1] if seg_index > 0 else None
    if spec.descent and prev_spec is not None and spec.tier != prev_spec.tier:
        # Z-shaped course: the hop leaving a new tier's receiving checkpoint
        # platform takes a forced 90/180 degree turn. After a push the receiver
        # sits right beside its shaft, so a 180 would fold back over the entry:
        # alternate +-90.
        turns = params.tier_turns
        if prev_spec.ascent_kind == "push":
            forced = 90.0 if spec.tier % 2 else -90.0
        else:
            forced = turns[(spec.tier - 1) % len(turns)]
        heading = wrap_angle(base + forced)
        turn = wrap_angle(heading - base)
    heading, turn = _steer_into_course(course.chain[-1], base, turn, params,
                                       course.yaw_sign, course.yaw_run)
    return heading, turn


def _ramp_candidate(course: _Course, spec, seg_index: int, prev: Platform,
                    heading: float, d, exit_dist: float, drop: float):
    """Ramp and landing slab of a ramp descent, or None when the ramp clips."""
    from ..ramps import SurfRamp, landing_point  # ramps imports this module: keep this local

    params = course.params
    ramp_height = params.ramp_base_width * tan(radians(params.ramp_slope))
    bx, by = -d[1], d[0]
    offset = exit_dist + params.ramp_entry_offset + params.ramp_length / 2
    ramp = SurfRamp(
        center=(
            prev.center[0] + d[0] * offset + bx * params.ramp_base_width / 2,
            prev.center[1] + d[1] * offset + by * params.ramp_base_width / 2,
            prev.center[2] - ramp_height / 2,
        ),
        length=params.ramp_length, base_width=params.ramp_base_width,
        slope_deg=params.ramp_slope, heading=heading, side=1,
    )
    earlier_platforms = [p.aabb for p in course.chain[:-1]]
    earlier_ramps = [placed.aabb for _, placed in course.ramp_solids]
    if overlap(ramp.aabb, prev.aabb):
        return None
    if earlier_platforms and min_clearance(ramp.aabb, earlier_platforms) < params.clearance:
        return None
    if earlier_ramps and min_clearance(ramp.aabb, earlier_ramps) < params.clearance:
        return None
    if not _cross_tier_ok(ramp.aabb, spec.tier, course.chain, course.platform_tiers,
                          course.ramp_entries, params.clearance_z):
        return None
    if any(overlap(ramp.aabb, shaft) for _, shaft in course.shafts):
        return None
    exit_x, exit_y, _ = ramp.exit_point()
    landing = landing_point(
        (exit_x, exit_y, prev.center[2]),
        ramp.exit_velocity(params.ramp_entry_speed),
        target_z=prev.center[2] - drop,
    )
    # The landing slab is pushed past the wedge far end by RAMP_EDGE_CLEARANCE
    # so the rider exits the ridge cleanly instead of landing under the slab edge.
    candidate_size = _landing_size(params, seg_index + 1, course.checkpoints,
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


def _candidate_options(course: _Course, seg_index: int, spec, rides_ramp,
                       heading: float, d, exit_dist: float, drop: float, gap: float,
                       is_pair: bool = False):
    """Candidate ramp, receiver options and effective gap for one hop, or None."""
    params = course.params
    prev = course.chain[-1]
    candidate_ramp = None
    if rides_ramp:
        builder = _pair_hop if is_pair else _ramp_candidate
        built = builder(course, spec, seg_index, prev, heading, d, exit_dist, drop)
        if built is None:
            return None
        candidate_ramp, candidate_size, center = built
        gap = 0.0
    else:
        candidate_size = _landing_size(params, seg_index + 1, course.checkpoints,
                                       base_size=course.size)
        # Bug 6: the centre distance is the predecessor's exit ray plus the gap
        # plus the *landing's* entry ray (platform sizes differ for checkpoints
        # and finish), so the nearest-edge 2D distance matches the drawn gap.
        dist = exit_dist + gap + ray_exit((candidate_size[0] / 2, candidate_size[1] / 2), d)
        center = (
            prev.center[0] + d[0] * dist,
            prev.center[1] + d[1] * dist,
            prev.center[2] - drop,
        )
    if spec.ascent_kind == "push":
        # Vertical ascent: the trigger_push launches the player straight up out
        # of a shaft centred over the entry platform, so the receiver must NOT
        # cover the shaft exit. Prefer a 96 u shaft and fall back to 64 u.
        base_receiver_size = _landing_size(params, seg_index + 1, course.checkpoints,
                                           base_size=course.size)
        options = _push_receiver_options(prev, d, drop, heading, seg_index,
                                         course.chain, base_receiver_size)
    else:
        candidate = Platform(
            index=seg_index + 1, center=center, size=candidate_size, heading=heading,
            aabb=Aabb.from_center_size(
                (center[0], center[1], center[2] - candidate_size[2] / 2), candidate_size
            ),
        )
        options = [(candidate, None)]
    return candidate_ramp, options, gap


def _commit_segment(course: _Course, seg_index: int, spec, chosen, candidate_ramp,
                    rides_ramp, gap: float, drop: float, turn: float, heading: float,
                    is_pair: bool = False) -> None:
    from ..ramp_pair import PAIR_CROSS_DROP  # ramp_pair imports ramps: keep this local

    candidate, shaft = chosen
    committed_drop = drop + PAIR_CROSS_DROP if is_pair else drop
    course.chain.append(candidate)
    course.platform_tiers.append(spec.tier)
    course.segments.append(
        Segment(seg_index, seg_index + 1, gap, committed_drop, turn, rides_ramp,
                not spec.descent, is_pair)
    )
    if is_pair:
        course.pairs.append((seg_index, candidate_ramp))
        for wedge in candidate_ramp.ramps:
            course.ramp_entries.append((seg_index, wedge, spec.tier))
    elif candidate_ramp is not None:
        course.ramps.append((seg_index, candidate_ramp))
        course.ramp_entries.append((seg_index, candidate_ramp, spec.tier))
    if shaft is not None:
        course.shafts.append((seg_index, shaft))
    course.headings.append(heading)
    sign = (turn > 0) - (turn < 0)
    if sign == 0:
        course.yaw_sign, course.yaw_run = 0, 0
    elif sign == course.yaw_sign:
        course.yaw_run += 1
    else:
        course.yaw_sign, course.yaw_run = sign, 1


def _place_segment(course: _Course, seg_index: int) -> bool:
    """Try up to ``params.max_attempts`` candidates for segment ``seg_index``."""
    params = course.params
    rng = course.rng
    spec = course.specs[seg_index]
    rides_ramp = spec.descent and course.kinds[seg_index]
    is_pair = rides_ramp and seg_index in course.pair_segments
    for _ in range(params.max_attempts):
        if spec.descent:
            hop = _descent_hop(rng, params, seg_index, rides_ramp, course.yaw_sign, course.yaw_run)
            if seg_index == 0:
                rides_ramp = False
        else:
            hop = _ascent_hop(rng, params, spec, course.yaw_sign, course.yaw_run)
        if hop is None:
            continue
        drop, turn, gap = hop
        heading, turn = _segment_heading(course, seg_index, spec, turn)
        prev = course.chain[-1]
        d = unit_direction(heading)
        exit_dist = ray_exit((prev.size[0] / 2, prev.size[1] / 2), d)
        built = _candidate_options(course, seg_index, spec, rides_ramp,
                                   heading, d, exit_dist, drop, gap, is_pair=is_pair)
        if built is None:
            continue
        candidate_ramp, options, gap = built
        chosen = _choose_candidate(options, candidate_ramp, prev, spec.tier,
                                   course.chain, course.platform_tiers, course.ramp_entries,
                                   course.ramp_solids, course.shafts, params)
        if chosen is None:
            continue
        _commit_segment(course, seg_index, spec, chosen, candidate_ramp, rides_ramp,
                        gap, drop, turn, heading, is_pair=is_pair)
        return True
    return False


def _attempt_course(params: TrajectoryParams, rng: random.Random, specs: list, kinds: list,
                    start_size: Vec3, size: Vec3, landing_size: Vec3,
                    total_segments: int, checkpoints: Tuple[int, ...],
                    pair_segments: frozenset[int] = frozenset()) -> _Course | None:
    """One full chain attempt; None when a segment runs out of candidates."""
    course = _Course(params=params, rng=rng, specs=specs, kinds=kinds,
                     checkpoints=checkpoints, size=size, landing_size=landing_size,
                     pair_segments=pair_segments)
    course.chain.append(
        Platform(
            index=0, center=(0.0, 0.0, 0.0), size=start_size, heading=0.0,
            aabb=Aabb.from_center_size((0.0, 0.0, -start_size[2] / 2), start_size),
        )
    )
    course.headings.append(0.0)
    course.platform_tiers.append(0)
    for seg_index in range(total_segments):
        if not _place_segment(course, seg_index):
            return None
    return course


def _generate_waves(
    params: TrajectoryParams,
    rng: random.Random,
    spawn_count: int = 1,
    checkpoints: Tuple[int, ...] = (0,),
) -> Trajectory:
    size = params.platform_size
    start_size = _landing_size(params, 0, checkpoints, base_size=size)
    if params.spawn_count is not None:
        spawn_x, spawn_y = spawn_footprint(spawn_count)
        start_size = (
            max(start_size[0], spawn_x),
            max(start_size[1], spawn_y),
            start_size[2],
        )
    landing_size: Vec3 = (
        size[0] * params.landing_scale,
        size[1] * params.landing_scale,
        size[2],
    )
    total_segments = params.count - 1
    plans = _plan_wave_tiers(total_segments, params, rng)
    specs, tier_segments = _flatten_tier_plan(plans, params)
    kinds, decks = _plan_wave_kinds(total_segments, params, specs, rng)
    pair_segments = frozenset(_plan_ramp_pairs(kinds, specs, params))
    restarts = 0
    while True:
        course = _attempt_course(params, rng, specs, kinds, start_size, size,
                                 landing_size, total_segments, checkpoints,
                                 pair_segments=pair_segments)
        if course is not None:
            break
        if restarts >= params.max_restarts:
            raise TrajectoryError(f"no valid chain after {restarts} restarts: {params!r}")
        restarts += 1
    return _assemble_waves(
        course.chain, course.segments, course.headings, course.ramps, course.shafts,
        plans, tier_segments, decks, checkpoints, spawn_count, restarts, params, rng,
        pairs=course.pairs,
    )
