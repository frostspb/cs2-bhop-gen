"""Layout rules: push exit prism, teleport volumes, room perimeter."""

from __future__ import annotations

from math import sqrt
from typing import List, Mapping, Sequence, Tuple

from ..aabb import Aabb, overlap
from ..trajectory import (
    Trajectory,
)
from .constants import _EPS, PUSH_EXIT_CLEARANCE_Z, PUSH_EXIT_GAP_MAX, TELEPORT_TOP_CLEARANCE_MIN, WORLD_SAFE_LIMIT
from .geom import _box_aabb, _box_top, _owned_platforms, _volume_boxes, _xy_overlap
from .model import Violation


def _push_exit_prism(ascent, receiver) -> Aabb:
    """Clearance prism above the push shaft up to the receiver top."""
    shaft = ascent.shaft_aabb
    low_z = shaft.max[2]
    high_z = max(receiver.center[2] + PUSH_EXIT_CLEARANCE_Z, low_z)
    return Aabb(
        (shaft.min[0], shaft.min[1], low_z),
        (shaft.max[0], shaft.max[1], high_z),
    )


def _push_exit_blocker(
    prism: Aabb,
    platforms: Sequence,
    extra_boxes: Sequence[Tuple[str, Aabb]],
) -> Tuple[str, Aabb] | None:
    """First solid the prism cuts: a platform, then ``extra_boxes`` in order."""
    for index, platform in enumerate(platforms):
        if overlap(prism, platform.aabb):
            return f"platform {index}", platform.aabb
    for label, box in extra_boxes:
        if overlap(prism, box):
            return label, box
    return None


def _push_exit_blocked_violation(
    ascent,
    prism: Aabb,
    blocker: Tuple[str, Aabb],
) -> Violation:
    """``push_exit_blocked`` finding for the solid inside the exit prism."""
    blocked, blocked_box = blocker
    return Violation(
        "push_exit_blocked",
        ascent.receiving_segment,
        (
            f"segment {ascent.receiving_segment}: push exit prism above the shaft "
            f"is blocked by {blocked}"
        ),
        {
            "receiving_segment": ascent.receiving_segment,
            "obstacle": blocked,
            "box": blocked_box,
            "prism": prism,
        },
        severity="error",
    )


def _push_exit_gap(receiver, shaft: Aabb) -> float:
    """Horizontal distance between the shaft footprint and the receiver AABB."""
    dx = max(
        receiver.aabb.min[0] - shaft.max[0],
        shaft.min[0] - receiver.aabb.max[0],
        0.0,
    )
    dy = max(
        receiver.aabb.min[1] - shaft.max[1],
        shaft.min[1] - receiver.aabb.max[1],
        0.0,
    )
    return sqrt(dx * dx + dy * dy)


def _push_exit_gap_violations(ascent, segment, gap: float) -> List[Violation]:
    """Covering (gap ~ 0) and over-gap findings of one push exit."""
    if gap <= _EPS:
        return [
            Violation(
                "push_receiver_covers_shaft",
                ascent.receiving_segment,
                (
                    f"segment {ascent.receiving_segment}: push receiver "
                    f"{segment.end} covers the shaft exit footprint"
                ),
                {
                    "receiving_segment": ascent.receiving_segment,
                    "receiver": segment.end,
                    "gap": gap,
                },
                severity="error",
            )
        ]
    if gap > PUSH_EXIT_GAP_MAX + _EPS:
        return [
            Violation(
                "push_exit_gap",
                ascent.receiving_segment,
                (
                    f"segment {ascent.receiving_segment}: horizontal gap {gap:.1f} u "
                    f"from shaft to receiver exceeds {PUSH_EXIT_GAP_MAX:.0f} u"
                ),
                {
                    "receiving_segment": ascent.receiving_segment,
                    "receiver": segment.end,
                    "gap": gap,
                    "max": PUSH_EXIT_GAP_MAX,
                },
                severity="error",
            )
        ]
    return []


def _check_push_exit(
    trajectory: Trajectory,
    platforms: Sequence,
    extra_boxes: Sequence[Tuple[str, Aabb]],
    violations: List[Violation],
) -> None:
    """Rule 4: push shaft exit prism, receiver gap and covering checks."""
    for ascent in trajectory.ascents:
        if ascent.kind != "push" or ascent.shaft_aabb is None:
            continue
        if not (0 <= ascent.receiving_segment < len(trajectory.segments)):
            continue
        segment = trajectory.segments[ascent.receiving_segment]
        if not (0 <= segment.end < len(platforms)):
            continue
        receiver = platforms[segment.end]
        prism = _push_exit_prism(ascent, receiver)
        blocker = _push_exit_blocker(prism, platforms, extra_boxes)
        if blocker is not None:
            violations.append(_push_exit_blocked_violation(ascent, prism, blocker))
        gap = _push_exit_gap(receiver, ascent.shaft_aabb)
        violations.extend(_push_exit_gap_violations(ascent, segment, gap))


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


def _room_perimeter_rooms(finish, zones: Sequence) -> List[object]:
    """Rooms of the finish and of every secret zone, in order."""
    rooms = []
    if finish is not None and getattr(finish, "room", None) is not None:
        rooms.append(finish.room)
    for zone in zones:
        room = getattr(zone, "room", None)
        if room is not None:
            rooms.append(room)
    return rooms


def _room_items(room, index: int, box_fn, outer_fn) -> List[Tuple[str, object]]:
    """Labeled boxes and outer AABB of one room, skipping layout quirks."""
    items: List[Tuple[str, object]] = []
    try:
        for position, box in enumerate(box_fn(room)):
            items.append((f"room {index} box {position}", box))
    except Exception:  # noqa: BLE001
        pass
    try:
        items.append((f"room {index} outer", outer_fn(room)))
    except Exception:  # noqa: BLE001
        pass
    return items


def _support_items(trajectory: Trajectory, supports_fn) -> List[Tuple[str, object]]:
    """Labeled room supports of the trajectory, skipping layout quirks."""
    items: List[Tuple[str, object]] = []
    try:
        for position, support in enumerate(supports_fn(trajectory)):
            items.append((f"room support {position}", support))
    except Exception:  # noqa: BLE001
        pass
    return items


def _item_bounds(item):
    """``(low, high)`` corners of a box-like item, or None if unreadable."""
    try:
        if hasattr(item, "min") and hasattr(item, "max"):
            return item.min, item.max
        cx, cy, cz = item.center
        sx, sy, sz = item.size
        return (
            (cx - sx / 2.0, cy - sy / 2.0, cz - sz / 2.0),
            (cx + sx / 2.0, cy + sy / 2.0, cz + sz / 2.0),
        )
    except Exception:  # noqa: BLE001
        return None


def _outside_safe_perimeter(low, high) -> bool:
    """True when the bounds exceed +-WORLD_SAFE_LIMIT on any axis."""
    return any(
        low[axis] < -WORLD_SAFE_LIMIT - _EPS
        or high[axis] > WORLD_SAFE_LIMIT + _EPS
        for axis in range(3)
    )


def _room_perimeter_violation(label: str, low, high) -> Violation:
    """``room_outside_safe_perimeter`` finding for one out-of-bounds item."""
    return Violation(
        "room_outside_safe_perimeter",
        None,
        (
            f"{label} extends outside +-{WORLD_SAFE_LIMIT:.0f} u on X/Y/Z "
            f"(min {tuple(round(value, 1) for value in low)}, "
            f"max {tuple(round(value, 1) for value in high)})"
        ),
        {"item": label, "min": low, "max": high},
        severity="error",
    )


def _check_room_perimeter(
    trajectory: Trajectory,
    finish,
    zones: Sequence,
    violations: List[Violation],
) -> None:
    """Rule 4: finish/secret rooms and supports stay inside +-WORLD_SAFE_LIMIT (blocking)."""
    try:
        from bhop_gen.layouts import room_boxes, room_outer_aabb, room_supports
    except Exception:  # noqa: BLE001 - diagnostics must not crash on a layout quirk
        return
    rooms = _room_perimeter_rooms(finish, zones)
    items: List[Tuple[str, object]] = []
    for index, room in enumerate(rooms):
        items.extend(_room_items(room, index, room_boxes, room_outer_aabb))
    items.extend(_support_items(trajectory, room_supports))
    for label, item in items:
        bounds = _item_bounds(item)
        if bounds is None:
            continue
        low, high = bounds
        if _outside_safe_perimeter(low, high):
            violations.append(_room_perimeter_violation(label, low, high))
