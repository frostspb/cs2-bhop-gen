"""Hop builders: ramp-hop wedge/landing and plain ballistic landing geometry."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..aabb import Vec2, Vec3, min_clearance, overlap
from .mathutil import ray_exit
from .model import Platform
from .presets import _landing_size
from .steer import _landing_shift

if TYPE_CHECKING:
    from .generate import _Course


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
