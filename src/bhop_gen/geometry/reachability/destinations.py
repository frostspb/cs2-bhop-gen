"""Layout rule: teleport destinations under ``base_slab``."""

from __future__ import annotations

from typing import Dict, List, Sequence, Tuple

from ..aabb import Aabb
from ..trajectory import (
    Trajectory,
)
from .constants import _EPS, DESTINATION_HEIGHT_MAX, DESTINATION_HEIGHT_MIN
from .geom import _box_aabb, _volume_boxes
from .model import Violation


def _destination_rooms(finish, zones: Sequence) -> List:
    """Rooms whose ``back_trigger`` also contains destination points."""
    room_list = []
    if finish is not None and getattr(finish, "room", None) is not None:
        room_list.append(finish.room)
    for zone in zones:
        room = getattr(zone, "room", None)
        if room is not None:
            room_list.append(room)
    return room_list


def _destination_trigger_boxes(volumes: Sequence, finish, zones: Sequence) -> List[Aabb]:
    """Every trigger box a destination point must stay outside of."""
    trigger_boxes: List[Aabb] = []
    for volume in volumes:
        for box in _volume_boxes(volume):
            trigger_boxes.append(_box_aabb(box))
    if finish is not None:
        trigger = getattr(finish, "trigger", None)
        if trigger is not None:
            trigger_boxes.append(_box_aabb(trigger))
    for zone in zones:
        trigger = getattr(zone, "trigger", None)
        if trigger is not None:
            trigger_boxes.append(_box_aabb(trigger))
    for room in _destination_rooms(finish, zones):
        back_trigger = getattr(room, "back_trigger", None)
        if back_trigger is not None:
            trigger_boxes.append(_box_aabb(back_trigger))
    return trigger_boxes


def _check_destination_point(
    point: Tuple[float, float, float],
    floor_z: float,
    floor_aabb: Aabb,
    label: str,
    data: Dict[str, object],
    violations: List[Violation],
    trigger_boxes: Sequence[Aabb],
) -> None:
    """Height, XY containment and trigger overlap checks for one destination."""
    low = floor_z + DESTINATION_HEIGHT_MIN
    high = floor_z + DESTINATION_HEIGHT_MAX
    z = point[2]
    if z < low - _EPS or z > high + _EPS:
        violations.append(
            Violation(
                "destination_height",
                None,
                (
                    f"{label}: destination z {z:.2f} is outside "
                    f"[{low:.1f}, {high:.1f}] ({floor_z:.1f} + "
                    f"{DESTINATION_HEIGHT_MIN:.0f}..{DESTINATION_HEIGHT_MAX:.0f})"
                ),
                {**data, "z": z, "floor": floor_z, "low": low, "high": high},
                severity="error",
            )
        )
    inside_xy = (
        floor_aabb.min[0] - _EPS <= point[0] <= floor_aabb.max[0] + _EPS
        and floor_aabb.min[1] - _EPS <= point[1] <= floor_aabb.max[1] + _EPS
    )
    if not inside_xy:
        violations.append(
            Violation(
                "destination_outside_floor",
                None,
                f"{label}: destination XY ({point[0]:.1f}, {point[1]:.1f}) is outside its floor",
                {**data, "point": point, "floor_aabb": floor_aabb},
                severity="error",
            )
        )
    for trigger_index, trigger_box in enumerate(trigger_boxes):
        if trigger_box.contains_point(point, _EPS):
            violations.append(
                Violation(
                    "destination_in_trigger",
                    None,
                    f"{label}: destination lies inside trigger_teleport box {trigger_index}",
                    {
                        **data,
                        "point": point,
                        "trigger": trigger_index,
                        "trigger_box": trigger_box,
                    },
                    severity="error",
                )
            )
            break


def _check_tier_destinations(
    volumes: Sequence,
    platforms: Sequence,
    violations: List[Violation],
    trigger_boxes: Sequence[Aabb],
) -> None:
    """Teleport destination of every tier volume."""
    for volume in volumes:
        checkpoint = volume.checkpoint_platform
        if not (0 <= checkpoint < len(platforms)):
            continue
        platform = platforms[checkpoint]
        _check_destination_point(
            volume.destination,
            platform.center[2],
            platform.aabb,
            f"tier {volume.tier_index} teleport destination",
            {"kind": "tier", "tier": volume.tier_index, "platform": checkpoint},
            violations,
            trigger_boxes,
        )


def _check_finish_destinations(
    finish,
    platforms: Sequence,
    violations: List[Violation],
    trigger_boxes: Sequence[Aabb],
) -> None:
    """Finish room destination and its return trip to the first platform."""
    if finish is not None and getattr(finish, "room", None) is not None:
        room = finish.room
        _check_destination_point(
            finish.destination,
            room.interior.min[2],
            room.interior,
            "finish room destination",
            {"kind": "finish_room"},
            violations,
            trigger_boxes,
        )
        if platforms:
            _check_destination_point(
                room.back_destination,
                platforms[0].center[2],
                platforms[0].aabb,
                "finish room back destination",
                {"kind": "finish_back", "platform": 0},
                violations,
                trigger_boxes,
            )


def _check_zone_destinations(
    zones: Sequence,
    trajectory: Trajectory,
    platforms: Sequence,
    violations: List[Violation],
    trigger_boxes: Sequence[Aabb],
) -> None:
    """Secret room destination and its return trip to the linked platform."""
    for zone in zones:
        room = getattr(zone, "room", None)
        if room is None:
            continue
        _check_destination_point(
            zone.destination,
            room.interior.min[2],
            room.interior,
            f"secret {zone.index} room destination",
            {"kind": "secret_room", "secret": zone.index},
            violations,
            trigger_boxes,
        )
        target_index: int | None = None
        if 0 <= zone.index < len(trajectory.secrets):
            target_index = trajectory.secrets[zone.index].checkpoint_platform
        if target_index is not None and 0 <= target_index < len(platforms):
            platform = platforms[target_index]
            _check_destination_point(
                room.back_destination,
                platform.center[2],
                platform.aabb,
                f"secret {zone.index} room back destination",
                {"kind": "secret_back", "secret": zone.index, "platform": target_index},
                violations,
                trigger_boxes,
            )


def _check_destinations(
    trajectory: Trajectory,
    volumes: Sequence,
    finish,
    zones: Sequence,
    platforms: Sequence,
    violations: List[Violation],
) -> None:
    """Rule 4: teleport destinations sit 16..32 u above their floor, in XY, outside triggers."""
    trigger_boxes = _destination_trigger_boxes(volumes, finish, zones)
    _check_tier_destinations(volumes, platforms, violations, trigger_boxes)
    _check_finish_destinations(finish, platforms, violations, trigger_boxes)
    _check_zone_destinations(zones, trajectory, platforms, violations, trigger_boxes)
