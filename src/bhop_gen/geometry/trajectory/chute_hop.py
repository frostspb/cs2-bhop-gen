"""Chute descent hop: the U chute and its ballistic landing slab."""

from __future__ import annotations

from ..aabb import Vec3, min_clearance, overlap
from ..ballistics import RAMP_LANDING_MARGIN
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
    chute = build_chute(entry_edge, d)
    chute_aabb = chute.aabb
    earlier_platforms = [platform.aabb for platform in course.chain[:-1]]
    earlier_ramps = [placed.aabb for _, placed in course.ramp_solids]
    # The U trough starts flush on the departure exit edge; its full-width
    # entry edge may clip the platform corner for diagonal headings, so only
    # earlier (not the departure) platforms are checked for clearance.
    if earlier_platforms and min_clearance(chute_aabb, earlier_platforms) < params.clearance:
        return None
    if earlier_ramps and min_clearance(chute_aabb, earlier_ramps) < params.clearance:
        return None
    if not _cross_tier_ok(chute_aabb, spec.tier, course.chain, course.platform_tiers,
                          course.ramp_entries, params.clearance_z):
        return None
    if any(overlap(chute_aabb, shaft) for _, shaft in course.shafts):
        return None
    # The rider launches from the floor centre at the exit edge: the slab top
    # sits CHUTE_EXIT_DROP below that edge (``drop`` = CHUTE_DROP + exit drop).
    candidate_size = _landing_size(params, seg_index + 1, course.checkpoints,
                                   base_size=course.landing_size)
    target_z = prev.center[2] - drop
    landing = landing_point(
        chute.exit_origin(),
        chute.exit_velocity(params.v_entry),
        target_z=target_z,
    )
    landing_half = (candidate_size[0] / 2, candidate_size[1] / 2)
    landing_exit = ray_exit(landing_half, d)
    # The slab's near edge sits CHUTE_EXIT_CLEARANCE past the chute far edge;
    # the U trough ends exactly CHUTE_LENGTH past the entry edge.
    shift = _landing_shift(prev, chute, landing, landing_half, params,
                           length=chute.extent, clearance=CHUTE_EXIT_CLEARANCE,
                           entry_offset=0.0)
    cx = landing[0] + d[0] * (landing_exit + shift)
    cy = landing[1] + d[1] * (landing_exit + shift)
    left = (-d[1], d[0])
    lateral = _landing_lateral_shift(landing, (cx, cy), landing_half, left)
    center = (cx + left[0] * lateral, cy + left[1] * lateral, target_z)
    return chute, candidate_size, center


def _landing_lateral_shift(
    landing: Vec3, center_xy, landing_half, left,
) -> float:
    """Smallest lateral slab shift keeping ``landing`` inside the AABB margin.

    For a diagonal travel direction the slab's near support plane touches a
    corner, so a landing point just past the near edge can fall outside the
    axis-aligned box; shifting the slab perpendicular to travel centres the
    landing point within the slab without changing the near-edge gap.
    """
    margin = RAMP_LANDING_MARGIN
    p = (landing[0] - center_xy[0], landing[1] - center_xy[1])
    low, high = float("-inf"), float("inf")
    for axis in (0, 1):
        bound = landing_half[axis] - margin
        component = p[axis]
        lever = left[axis]
        if abs(lever) <= 1e-12:
            if abs(component) > bound:
                return 0.0
            continue
        first = (component - bound) / lever
        second = (component + bound) / lever
        axis_low, axis_high = min(first, second), max(first, second)
        low = max(low, axis_low)
        high = min(high, axis_high)
    if low > high:
        return 0.0
    return min(max(0.0, low), high)
