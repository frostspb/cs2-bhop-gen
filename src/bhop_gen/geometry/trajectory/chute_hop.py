"""Chute descent hop: the V chute and its ballistic landing slab."""

from __future__ import annotations

from ..aabb import Vec3, min_clearance, overlap
from .course import _Course
from .mathutil import ray_exit
from .model import Platform
from .presets import _landing_size
from .steer import _cross_tier_ok, _landing_shift


def _chute_hop(course: _Course, spec, seg_index: int, prev: Platform,
               heading: float, d, exit_dist: float, drop: float):
    """Chute and ballistic landing slab of a chute descent, or None when it clips."""
    from ..chute import (  # chute imports ramps: keep this local
        CHUTE_EXIT_CLEARANCE,
        build_chute,
    )
    from ..ramps import landing_point

    params = course.params
    entry_edge: Vec3 = (
        prev.center[0] + d[0] * exit_dist,
        prev.center[1] + d[1] * exit_dist,
        prev.center[2],
    )
    chute = build_chute(entry_edge, d, params.ramp_slope)
    chute_aabb = chute.aabb
    earlier_platforms = [platform.aabb for platform in course.chain[:-1]]
    earlier_ramps = [placed.aabb for _, placed in course.ramp_solids]
    if chute.footprint_overlaps(prev.aabb):
        # The oriented footprint starts at the platform exit edge; only positive
        # area overlap with the platform XY rectangle must stay off it (the
        # rotated solids' AABBs are fat and would false-positive).
        return None
    if earlier_platforms and min_clearance(chute_aabb, earlier_platforms) < params.clearance:
        return None
    if earlier_ramps and min_clearance(chute_aabb, earlier_ramps) < params.clearance:
        return None
    if not _cross_tier_ok(chute_aabb, spec.tier, course.chain, course.platform_tiers,
                          course.ramp_entries, params.clearance_z):
        return None
    if any(overlap(chute_aabb, shaft) for _, shaft in course.shafts):
        return None
    # The rider leaves the ridge-top far end with a downward velocity and lands
    # on the slab placed ``drop`` below the departure top: the valve exit level.
    candidate_size = _landing_size(params, seg_index + 1, course.checkpoints,
                                   base_size=course.landing_size)
    target_z = prev.center[2] - drop
    landing = landing_point(
        chute.exit_origin(),
        chute.exit_velocity(params.ramp_entry_speed),
        target_z=target_z,
    )
    landing_half = (candidate_size[0] / 2, candidate_size[1] / 2)
    landing_exit = ray_exit(landing_half, d)
    # The slab's near edge sits CHUTE_EXIT_CLEARANCE past the chute far edge; the
    # far end of the chute is ``extent`` past the entry edge, not CHUTE_LENGTH.
    shift = _landing_shift(prev, chute.ramps[1], landing, landing_half, params,
                           length=chute.extent, clearance=CHUTE_EXIT_CLEARANCE,
                           entry_offset=0.0)
    center = (
        landing[0] + d[0] * (landing_exit + shift),
        landing[1] + d[1] * (landing_exit + shift),
        target_z,
    )
    return chute, candidate_size, center
