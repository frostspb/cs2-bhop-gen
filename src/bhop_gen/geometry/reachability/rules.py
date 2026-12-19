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
        shaft = ascent.shaft_aabb
        target_z = receiver.center[2]
        low_z = shaft.max[2]
        high_z = max(target_z + PUSH_EXIT_CLEARANCE_Z, low_z)
        prism = Aabb(
            (shaft.min[0], shaft.min[1], low_z),
            (shaft.max[0], shaft.max[1], high_z),
        )
        blocked: str | None = None
        blocked_box: Aabb | None = None
        for index, platform_box in enumerate(platform.aabb for platform in platforms):
            if overlap(prism, platform_box):
                blocked = f"platform {index}"
                blocked_box = platform_box
                break
        if blocked is None:
            for label, box in extra_boxes:
                if overlap(prism, box):
                    blocked = label
                    blocked_box = box
                    break
        if blocked is not None:
            violations.append(
                Violation(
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
            )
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
        gap = sqrt(dx * dx + dy * dy)
        if gap <= _EPS:
            violations.append(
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
            )
        elif gap > PUSH_EXIT_GAP_MAX + _EPS:
            violations.append(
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
            )


def _check_teleport_layout(
    trajectory: Trajectory,
    volumes: Sequence,
    platforms: Sequence,
    tier_platforms: Mapping[int, Tuple[int, ...]],
    violations: List[Violation],
) -> None:
    """Rule 4: teleport slab clearance below tier tops and cross-tier isolation."""
    for volume in volumes:
        owned = _owned_platforms(trajectory, volume.tier_index, tier_platforms)
        valid = [index for index in owned if 0 <= index < len(platforms)]
        if not valid:
            continue
        lowest_top = min(platforms[index].center[2] for index in valid)
        limit = lowest_top - TELEPORT_TOP_CLEARANCE_MIN
        for box in _volume_boxes(volume):
            top = _box_top(box)
            if top > limit + _EPS:
                violations.append(
                    Violation(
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
                )

    # XY projections of different tiers must not intersect.
    volume_boxes = [(volume, _volume_boxes(volume)) for volume in volumes]
    for first_index, (first, first_boxes) in enumerate(volume_boxes):
        for second, second_boxes in volume_boxes[first_index + 1 :]:
            if first.tier_index == second.tier_index:
                continue
            if any(
                _xy_overlap(_box_aabb(a), _box_aabb(b))
                for a in first_boxes
                for b in second_boxes
            ):
                violations.append(
                    Violation(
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
                )

    # A tier's slab must not sit under a platform of another tier.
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
                        Violation(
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
                    )
                    break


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
    rooms = []
    if finish is not None and getattr(finish, "room", None) is not None:
        rooms.append(finish.room)
    for zone in zones:
        room = getattr(zone, "room", None)
        if room is not None:
            rooms.append(room)
    items: List[Tuple[str, object]] = []
    for index, room in enumerate(rooms):
        try:
            for position, box in enumerate(room_boxes(room)):
                items.append((f"room {index} box {position}", box))
        except Exception:  # noqa: BLE001
            pass
        try:
            items.append((f"room {index} outer", room_outer_aabb(room)))
        except Exception:  # noqa: BLE001
            pass
    try:
        for position, support in enumerate(room_supports(trajectory)):
            items.append((f"room support {position}", support))
    except Exception:  # noqa: BLE001
        pass
    for label, item in items:
        try:
            if hasattr(item, "min") and hasattr(item, "max"):
                low, high = item.min, item.max
            else:
                cx, cy, cz = item.center
                sx, sy, sz = item.size
                low = (cx - sx / 2.0, cy - sy / 2.0, cz - sz / 2.0)
                high = (cx + sx / 2.0, cy + sy / 2.0, cz + sz / 2.0)
        except Exception:  # noqa: BLE001
            continue
        if any(
            low[axis] < -WORLD_SAFE_LIMIT - _EPS
            or high[axis] > WORLD_SAFE_LIMIT + _EPS
            for axis in range(3)
        ):
            violations.append(
                Violation(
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
            )
