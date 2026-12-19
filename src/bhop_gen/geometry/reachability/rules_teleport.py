"""Teleport layout rules: slab clearance, cross-tier isolation, under-platform."""

from __future__ import annotations

from typing import List, Mapping, Sequence, Tuple

from ..trajectory import (
    Trajectory,
)
from .constants import _EPS, TELEPORT_TOP_CLEARANCE_MIN
from .geom import _box_aabb, _box_top, _owned_platforms, _volume_boxes, _xy_overlap
from .model import Violation


def _teleport_valid_platforms(
    trajectory: Trajectory,
    volume,
    platforms: Sequence,
    tier_platforms: Mapping[int, Tuple[int, ...]],
) -> List[int]:
    """Indices of the volume's tier that exist in ``platforms``."""
    owned = _owned_platforms(trajectory, volume.tier_index, tier_platforms)
    return [index for index in owned if 0 <= index < len(platforms)]


def _teleport_slab_violation(volume, top: float, lowest_top: float) -> Violation:
    """``teleport_slab_too_high`` finding for one teleport slab box."""
    limit = lowest_top - TELEPORT_TOP_CLEARANCE_MIN
    return Violation(
        "teleport_slab_too_high",
        None,
        (
            f"tier {volume.tier_index} teleport slab top {top:.1f} u is above "
            f"{limit:.1f} u (lowest tier top {lowest_top:.1f} - "
            f"{TELEPORT_TOP_CLEARANCE_MIN:.0f})"
        ),
        {
            "tier": volume.tier_index,
            "top": top,
            "limit": limit,
            "lowest_top": lowest_top,
        },
        severity="error",
    )


def _check_teleport_slab_heights(
    trajectory: Trajectory,
    volumes: Sequence,
    platforms: Sequence,
    tier_platforms: Mapping[int, Tuple[int, ...]],
    violations: List[Violation],
) -> None:
    """Teleport slabs stay below the lowest platform top of their tier."""
    for volume in volumes:
        valid = _teleport_valid_platforms(trajectory, volume, platforms, tier_platforms)
        if not valid:
            continue

        lowest_top = min(platforms[index].center[2] for index in valid)
        limit = lowest_top - TELEPORT_TOP_CLEARANCE_MIN
        for box in _volume_boxes(volume):
            top = _box_top(box)
            if top > limit + _EPS:
                violations.append(_teleport_slab_violation(volume, top, lowest_top))


def _teleport_boxes_intersect(first_boxes, second_boxes) -> bool:
    """True when any XY projection of the two volumes' boxes overlaps."""
    return any(
        _xy_overlap(_box_aabb(a), _box_aabb(b))
        for a in first_boxes
        for b in second_boxes
    )


def _tier_volume_overlap_violation(first, second) -> Violation:
    """``tier_teleport_overlap`` finding for two volumes of different tiers."""
    return Violation(
        "tier_teleport_overlap",
        None,
        (
            f"tier {first.tier_index} and tier {second.tier_index} "
            f"teleport XY projections overlap"
        ),
        {
            "tier": first.tier_index,
            "other_tier": second.tier_index,
            "kind": "volume_volume",
        },
        severity="error",
    )


def _check_teleport_tier_isolation(
    volume_boxes: Sequence[Tuple[object, Sequence]],
    violations: List[Violation],
) -> None:
    """XY projections of different tiers must not intersect."""
    for first_index, (first, first_boxes) in enumerate(volume_boxes):
        for second, second_boxes in volume_boxes[first_index + 1 :]:
            if first.tier_index == second.tier_index:
                continue
            if _teleport_boxes_intersect(first_boxes, second_boxes):
                violations.append(_tier_volume_overlap_violation(first, second))


def _teleport_under_platform_violation(
    volume,
    index: int,
    trigger_top: float,
    platform,
) -> Violation:
    """``tier_teleport_overlap`` finding for a slab beneath a foreign platform."""
    return Violation(
        "tier_teleport_overlap",
        None,
        (
            f"tier {volume.tier_index} teleport slab sits under "
            f"platform {index} of another tier"
        ),
        {
            "tier": volume.tier_index,
            "platform": index,
            "trigger_top": trigger_top,
            "platform_bottom": platform.aabb.min[2],
            "kind": "under_platform",
        },
        severity="error",
    )


def _check_teleport_under_platforms(
    trajectory: Trajectory,
    volume_boxes: Sequence[Tuple[object, Sequence]],
    platforms: Sequence,
    tier_platforms: Mapping[int, Tuple[int, ...]],
    violations: List[Violation],
) -> None:
    """A tier's slab must not sit under a platform of another tier."""
    for volume, boxes in volume_boxes:
        owned = set(_owned_platforms(trajectory, volume.tier_index, tier_platforms))
        for box in boxes:
            box_aabb = _box_aabb(box)
            trigger_top = _box_top(box)
            for index, platform in enumerate(platforms):
                if index in owned:
                    continue
                if not _xy_overlap(box_aabb, platform.aabb):
                    continue
                if trigger_top < platform.aabb.min[2] - _EPS:
                    violations.append(
                        _teleport_under_platform_violation(
                            volume, index, trigger_top, platform
                        )
                    )
                    break


def _check_teleport_layout(
    trajectory: Trajectory,
    volumes: Sequence,
    platforms: Sequence,
    tier_platforms: Mapping[int, Tuple[int, ...]],
    violations: List[Violation],
) -> None:
    """Rule 4: teleport slab clearance below tier tops and cross-tier isolation."""
    _check_teleport_slab_heights(
        trajectory, volumes, platforms, tier_platforms, violations
    )
    volume_boxes = [(volume, _volume_boxes(volume)) for volume in volumes]
    _check_teleport_tier_isolation(volume_boxes, violations)
    _check_teleport_under_platforms(
        trajectory, volume_boxes, platforms, tier_platforms, violations
    )
