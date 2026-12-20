"""The mirrored ramp-pair hop: pair placement and its landing slab (Step 3).

A pair replaces the single wedge of a descent segment: wedge A sits exactly
where the single wedge starts (same entry offset, half the length), the rider
crosses over onto the mirrored wedge B and hops from B's ridge-top far end to
the landing platform, like the single ramp hops from its own ridge end.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..aabb import Vec3, min_clearance, overlap
from .mathutil import ray_exit
from .presets import _landing_size
from .steer import _cross_tier_ok, _landing_shift

if TYPE_CHECKING:  # ramps / ramp_pair import this package, so those stay local
    from ..ramp_pair import RampPair
    from .course import _Course
    from .model import Platform
    from .steer import _SegSpec


def pair_exit_origin(pair: "RampPair") -> Vec3:
    """Ballistic launch point of the pair hop: B's ridge-top far end.

    Shared with the reachability validator so the generated slab and the checked
    landing point are placed from the same origin (B's ridge line, ridge top).
    """
    from ..ramp_pair import _ridge_top_end  # ramp_pair imports ramps: keep this local

    return _ridge_top_end(pair.second)


def _pair_hop(course: "_Course", spec: "_SegSpec", seg_index: int, prev: "Platform",
              heading: float, d, exit_dist: float, hop_drop: float):
    """Ramp pair and landing slab of a pair descent, or None when a wedge clips."""
    from ..ramp_pair import (  # ramps: keep this local
        PAIR_CROSS_DROP,
        PAIR_EXIT_CLEARANCE,
        build_ramp_pair,
    )
    from ..ramps import landing_point

    params = course.params
    pair = build_ramp_pair(
        prev_top=prev.center[2],
        heading=heading,
        d=d,
        exit_xy=(
            prev.center[0] + d[0] * exit_dist,
            prev.center[1] + d[1] * exit_dist,
        ),
        entry_offset=params.ramp_entry_offset,
        ramp_length=params.ramp_length,
        base_width=params.ramp_base_width,
        slope_deg=params.ramp_slope,
    )
    wedges = [wedge.aabb for wedge in pair.ramps]
    earlier_platforms = [platform.aabb for platform in course.chain[:-1]]
    earlier_ramps = [placed.aabb for _, placed in course.ramp_solids]
    if any(overlap(wedge, prev.aabb) for wedge in wedges):
        return None
    if earlier_platforms and min_clearance(pair.aabb, earlier_platforms) < params.clearance:
        return None
    if earlier_ramps and min_clearance(pair.aabb, earlier_ramps) < params.clearance:
        return None
    if not all(
        _cross_tier_ok(wedge, spec.tier, course.chain, course.platform_tiers,
                       course.ramp_entries, params.clearance_z)
        for wedge in wedges
    ):
        return None
    if any(overlap(wedge, shaft) for wedge in wedges for _, shaft in course.shafts):
        return None
    # Both the launch point (B's ridge top) and the target top (the departure top
    # minus the pair's own crossover drop) sit PAIR_CROSS_DROP lower, so the hop
    # falls exactly ``hop_drop`` and lands as far as the single-ramp hop would.
    target_z = prev.center[2] - PAIR_CROSS_DROP - hop_drop
    landing = landing_point(
        pair_exit_origin(pair),
        pair.exit_velocity(params.ramp_entry_speed),
        target_z=target_z,
    )
    candidate_size = _landing_size(params, seg_index + 1, course.checkpoints,
                                   base_size=course.landing_size)
    landing_half = (candidate_size[0] / 2, candidate_size[1] / 2)
    landing_exit = ray_exit(landing_half, d)
    # The slab's near edge sits PAIR_EXIT_CLEARANCE past B's ridge far end; the
    # far end of a pair is one pair_length past the entry edge, not ramp_length.
    shift = _landing_shift(prev, pair.second, landing, landing_half, params,
                           length=pair.pair_length, clearance=PAIR_EXIT_CLEARANCE)
    center = (
        landing[0] + d[0] * (landing_exit + shift),
        landing[1] + d[1] * (landing_exit + shift),
        target_z,
    )
    return pair, candidate_size, center
