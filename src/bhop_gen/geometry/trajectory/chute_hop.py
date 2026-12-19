"""Chute descent hop: the slide and its abutting receiver slab."""

from __future__ import annotations

from ..aabb import Vec3, min_clearance, overlap
from .course import _Course
from .mathutil import ray_exit
from .model import Platform
from .presets import _landing_size
from .steer import _cross_tier_ok


def _chute_hop(course: _Course, spec, seg_index: int, prev: Platform,
               heading: float, d, exit_dist: float, drop: float):
    """Chute and abutting receiver slab of a chute descent, or None when it clips."""
    from ..chute import build_chute  # chute imports ramps: keep this local

    params = course.params
    entry_edge: Vec3 = (
        prev.center[0] + d[0] * exit_dist,
        prev.center[1] + d[1] * exit_dist,
        prev.center[2],
    )
    chute = build_chute(entry_edge, d, drop, params.ramp_slope)
    chute_aabb = chute.aabb
    earlier_platforms = [platform.aabb for platform in course.chain[:-1]]
    earlier_ramps = [placed.aabb for _, placed in course.ramp_solids]
    if chute.footprint_distance(prev.aabb) <= 0.0:
        # Curbs may legitimately flank the upper platform edge; only the slab
        # footprint must stay off the platform (its AABB is fat, false-positive).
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
    # The receiver abuts the chute: the rider leaves the slope with a downward
    # velocity component and must meet the floor immediately, so the slab top is
    # the chute exit height and there is no edge clearance.
    candidate_size = _landing_size(params, seg_index + 1, course.checkpoints,
                                   base_size=course.landing_size)
    bottom = chute.exit_point()
    landing_half = (candidate_size[0] / 2, candidate_size[1] / 2)
    landing_exit = ray_exit(landing_half, d)
    center = (
        bottom[0] + d[0] * landing_exit,
        bottom[1] + d[1] * landing_exit,
        bottom[2],
    )
    return chute, candidate_size, center
