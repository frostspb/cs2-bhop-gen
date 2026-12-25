"""The tier-wave chain builder (the restart loop)."""

from __future__ import annotations

import random
from typing import Tuple

from ..aabb import Aabb, Vec3
from .candidate_options import _candidate_options
from .course import _Course
from .hops import _ascent_hop, _descent_hop
from .mathutil import ray_exit, unit_direction, wrap_angle
from .model import Platform, Segment, Trajectory, TrajectoryError
from .params import TrajectoryParams
from .plan_kinds import _plan_chutes, _plan_wave_kinds
from .presets import (
    _landing_size,
    spawn_footprint,
)
from .steer import (
    _flatten_tier_plan,
    _plan_wave_tiers,
    _steer_into_course,
)
from .wave_candidates import _assemble_waves, _choose_candidate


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


def _commit_segment(course: _Course, seg_index: int, spec, chosen, candidate_ramp,
                    rides_ramp, gap: float, drop: float, turn: float, heading: float,
                    is_pair: bool = False, is_chute: bool = False) -> None:
    from ..ramp_pair import PAIR_EXIT_HEIGHT  # ramp_pair imports ramps: keep this local
    from .wave_candidates import _shaft_exit_prism  # local: wave_candidates imports this module

    candidate, shaft = chosen
    if is_pair:
        # The landing top sits PAIR_EXIT_HEIGHT below the pair's actual exit z.
        committed_drop = (
            course.chain[-1].center[2] - candidate_ramp.exit_point()[2] + PAIR_EXIT_HEIGHT
        )
    else:
        committed_drop = drop
    course.chain.append(candidate)
    course.platform_tiers.append(spec.tier)
    course.segments.append(
        Segment(seg_index, seg_index + 1, gap, committed_drop, turn, rides_ramp,
                not spec.descent, is_pair, is_chute=is_chute)
    )
    if is_pair:
        course.pairs.append((seg_index, candidate_ramp))
        for wedge in candidate_ramp.ramps:
            course.ramp_entries.append((seg_index, wedge, spec.tier))
    elif is_chute:
        course.chutes.append((seg_index, candidate_ramp))
    elif candidate_ramp is not None:
        course.ramps.append((seg_index, candidate_ramp))
        course.ramp_entries.append((seg_index, candidate_ramp, spec.tier))
    if shaft is not None:
        from ..ballistics import push_solution, solve_push  # local: heavy import surface
        course.shafts.append((seg_index, shaft))
        course.shaft_prisms.append((seg_index, _shaft_exit_prism(shaft, candidate)))
        entry = course.chain[-2]
        launch = (shaft.center[0], shaft.center[1], entry.center[2])
        solution = solve_push(launch, candidate.aabb)
        if solution is None:
            solution = push_solution(launch, candidate.center[2], candidate.center[:2])
        course.push_arcs.append((seg_index, solution))
    course.headings.append(heading)
    sign = (turn > 0) - (turn < 0)
    if sign == 0:
        course.yaw_sign, course.yaw_run = 0, 0
    elif sign == course.yaw_sign:
        course.yaw_run += 1
    else:
        course.yaw_sign, course.yaw_run = sign, 1


def _pair_due(course: _Course, seg_index: int) -> bool:
    """True while a map of ``PAIR_MIN_MAP_COUNT``+ platforms still owes its pair.

    A map owes exactly one pair: the debt is collected on the first ramp descent
    segment that fits a pair, and once committed no further pair is placed.
    """
    from ..ramp_pair import PAIR_MIN_MAP_COUNT  # ramp_pair imports ramps: keep this local

    return course.params.count >= PAIR_MIN_MAP_COUNT and seg_index > 0


def _place_segment(course: _Course, seg_index: int) -> bool:
    """Try up to ``params.max_attempts`` candidates for segment ``seg_index``."""
    params = course.params
    rng = course.rng
    spec = course.specs[seg_index]
    rides_ramp = spec.descent and course.kinds[seg_index]
    sticky = not course.pairs and _pair_due(course, seg_index)
    is_pair = rides_ramp and sticky
    is_chute = (spec.descent and seg_index > 0 and not rides_ramp
                and seg_index in course.chute_segments)
    # The hop leaving the landing platform after a committed chute carries the
    # chute's horizontal exit speed instead of the flat preset entry speed.
    prev_chute = next((chute for index, chute in course.chutes
                       if index == seg_index - 1), None)
    entry_speed = (None if prev_chute is None
                   else prev_chute.exit_speed(params.v_entry))
    for attempt in range(params.max_attempts):
        # A planned chute is attempted only for the first half of the attempts;
        # after that it degrades to a plain hop. A chute that does not fit must
        # not sink the whole course: the segment then commits as a normal hop,
        # so nothing ``None`` reaches ``course.chutes``.
        if is_chute and attempt >= params.max_attempts // 2:
            is_chute = False
        if spec.descent:
            hop = _descent_hop(rng, params, seg_index, rides_ramp or is_chute,
                               course.yaw_sign, course.yaw_run, is_pair=is_pair,
                               entry_speed=entry_speed)
            if seg_index == 0:
                rides_ramp = False
        else:
            hop = _ascent_hop(rng, params, spec, course.yaw_sign, course.yaw_run,
                              entry_speed=entry_speed)
        if hop is None:
            continue
        drop, turn, gap = hop
        if is_chute:
            # The chute geometry fixes the descent: override the drawn drop
            # after _descent_hop so the RNG stream stays unchanged.
            from ..chute import CHUTE_DROP, CHUTE_EXIT_DROP  # local: chute imports ramps
            drop = CHUTE_DROP + CHUTE_EXIT_DROP
        heading, turn = _segment_heading(course, seg_index, spec, turn)
        prev = course.chain[-1]
        d = unit_direction(heading)
        exit_dist = ray_exit((prev.size[0] / 2, prev.size[1] / 2), d)
        built = _candidate_options(course, seg_index, spec, rides_ramp or is_chute,
                                   heading, d, exit_dist, drop, gap, is_pair=is_pair,
                                   is_chute=is_chute)
        if built is None and is_pair and sticky:
            # The owed pair does not fit here: the segment degrades to a single
            # ramp and the debt moves on to the next eligible segment.
            built = _candidate_options(course, seg_index, spec, rides_ramp,
                                       heading, d, exit_dist, drop, gap)
            is_pair = False
        if built is None:
            continue
        candidate_ramp, options, gap = built
        chosen = _choose_candidate(options, candidate_ramp, prev, spec.tier,
                                   course.chain, course.platform_tiers, course.ramp_entries,
                                   course.ramp_solids, course.shafts, params,
                                   shaft_prisms=course.shaft_prisms,
                                   push_arcs=course.push_arcs)
        if chosen is None:
            continue
        _commit_segment(course, seg_index, spec, chosen, candidate_ramp, rides_ramp,
                        gap, drop, turn, heading, is_pair=is_pair, is_chute=is_chute)
        return True
    return False


def _attempt_course(params: TrajectoryParams, rng: random.Random, specs: list, kinds: list,
                    start_size: Vec3, size: Vec3, landing_size: Vec3,
                    total_segments: int, checkpoints: Tuple[int, ...],
                    chute_segments: frozenset[int] = frozenset()) -> _Course | None:
    """One full chain attempt; None when a segment runs out of candidates."""
    course = _Course(params=params, rng=rng, specs=specs, kinds=kinds,
                     checkpoints=checkpoints, size=size, landing_size=landing_size,
                     chute_segments=chute_segments)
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
    chute_segments = frozenset(_plan_chutes(kinds, specs, params))
    from ..ramp_pair import PAIR_MIN_MAP_COUNT  # local: ramp_pair imports ramps

    require_top_chute = params.count >= PAIR_MIN_MAP_COUNT
    top_tier = max((spec.tier for spec in specs), default=-1)
    restarts = 0
    best_chute_course = None
    best_chute_rank = (-1, -1)
    last_course = None
    while True:
        course = _attempt_course(params, rng, specs, kinds, start_size, size,
                                 landing_size, total_segments, checkpoints,
                                 chute_segments=chute_segments)
        if course is None:
            if restarts >= params.max_restarts:
                if best_chute_course is not None:
                    course = best_chute_course
                    break
                if last_course is not None:
                    course = last_course
                    break
                raise TrajectoryError(f"no valid chain after {restarts} restarts: {params!r}")
            restarts += 1
            continue
        if not require_top_chute:
            break
        tiers = [specs[index].tier for index, _ in course.chutes]
        if tiers and max(tiers) == top_tier:
            break
        if tiers:
            rank = (max(tiers), len(tiers))
            if rank > best_chute_rank:
                best_chute_rank = rank
                best_chute_course = course
        last_course = course
        if restarts >= params.max_restarts:
            # Top tier could not host a chute: accept the best committed-chute
            # attempt (highest feasible tier), never a zero-chute one if possible.
            course = best_chute_course if best_chute_course is not None else last_course
            break
        restarts += 1
    return _assemble_waves(
        course.chain, course.segments, course.headings, course.ramps, course.shafts,
        plans, tier_segments, decks, checkpoints, spawn_count, restarts, params, rng,
        pairs=course.pairs,
        chutes=course.chutes,
    )
