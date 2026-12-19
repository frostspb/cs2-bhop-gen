"""Layout rules: push exit prism, teleport volumes, room perimeter."""

from __future__ import annotations

from math import sqrt
from typing import List, Sequence, Tuple

from ..aabb import Aabb, overlap
from ..trajectory import (
    Trajectory,
)
from .constants import _EPS, PUSH_EXIT_CLEARANCE_Z, PUSH_EXIT_GAP_MAX, WORLD_SAFE_LIMIT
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
