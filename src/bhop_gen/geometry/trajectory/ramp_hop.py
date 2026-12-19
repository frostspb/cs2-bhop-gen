"""Ramp and landing slab of a single ramp descent segment."""

from __future__ import annotations

from math import radians, tan

from ..aabb import Vec2, min_clearance, overlap
from .course import _Course
from .mathutil import ray_exit
from .model import Platform
from .presets import _landing_size
from .steer import _cross_tier_ok, _landing_shift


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
