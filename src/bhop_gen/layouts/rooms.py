"""Finish and secret rooms: the finish/secret teleport zones, the open-top
destination rooms laid out in a row beyond the playable bounds, their
support posts and the spawn points.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

from bhop_gen.geometry.aabb import Aabb, overlap
from bhop_gen.geometry.mesh import Box
from bhop_gen.geometry.reachability import WORLD_SAFE_LIMIT
from bhop_gen.geometry.trajectory import Trajectory

from .geom import _nudge_destination
from .teleports import _finish_trigger_box, _platform_trigger_boxes

ROOM_SIZE: Tuple[float, float, float] = (512.0, 512.0, 256.0)


ROOM_WALL: float = 32.0


ROOM_FLOOR: float = 64.0


ROOM_CLEARANCE: float = 1024.0


ROOM_GAP: float = 256.0


ROOM_BACK_TRIGGER_SIZE: Tuple[float, float, float] = (128.0, 128.0, 128.0)


#: Padding the base slab keeps around every room's outer footprint, so a room
#: support block always stands inset on the slab instead of on its edge.
ROOM_SUPPORT_MARGIN: float = 256.0


#: Room support posts: four square corner posts per room, inset from the room's
#: outer footprint and running from the floor underside down to the base slab.
ROOM_POST_SIZE: float = 96.0


ROOM_POST_INSET: float = 32.0


#: Legacy room material override; Stage 3.5 themes supply ``theme.room``.
ROOM_MATERIAL: str | None = None


@dataclass(frozen=True)
class Room:
    """A small open-top room: its interior AABB, destination and back-teleport.

    ``interior`` is the free space inside the walls (the floor top up to the
    wall top); ``destination`` is the ``info_teleport_destination`` origin on
    the floor; ``destination_heading`` faces into the room; ``back_trigger`` is
    the ``trigger_teleport`` volume that warps the player to ``back_destination``
    (an ``info_teleport_destination`` named ``back_target``).
    """

    interior: Aabb
    destination: Tuple[float, float, float]
    destination_heading: float
    back_trigger: Box
    back_target: str
    back_destination: Tuple[float, float, float]
    back_heading: float


def room_boxes(room: Room) -> Tuple[Box, ...]:
    """Floor plus four walls of ``room`` (open top, no ceiling)."""
    interior = room.interior
    cx, cy, _ = interior.center
    width, depth, _ = interior.size
    outer_x = width + 2.0 * ROOM_WALL
    outer_y = depth + 2.0 * ROOM_WALL
    floor_top = interior.min[2]
    wall_bottom = floor_top - ROOM_FLOOR
    wall_top = interior.max[2]
    wall_height = wall_top - wall_bottom
    wall_center_z = (wall_bottom + wall_top) / 2.0
    boxes = [
        Box(
            center=(cx, cy, floor_top - ROOM_FLOOR / 2.0),
            size=(outer_x, outer_y, ROOM_FLOOR),
        )
    ]
    for sign in (-1.0, 1.0):
        boxes.append(
            Box(
                center=(cx + sign * (width + ROOM_WALL) / 2.0, cy, wall_center_z),
                size=(ROOM_WALL, outer_y, wall_height),
            )
        )
        boxes.append(
            Box(
                center=(cx, cy + sign * (depth + ROOM_WALL) / 2.0, wall_center_z),
                size=(outer_x, ROOM_WALL, wall_height),
            )
        )
    return tuple(boxes)


def _room(
    center: Tuple[float, float],
    floor_z: float,
    back_target: str,
    destination_heading: float,
    back_destination: Tuple[float, float, float],
    back_heading: float,
) -> Room:
    interior = Aabb.from_center_size(
        (center[0], center[1], floor_z + ROOM_SIZE[2] / 2.0),
        (ROOM_SIZE[0] - 2.0 * ROOM_WALL, ROOM_SIZE[1] - 2.0 * ROOM_WALL, ROOM_SIZE[2]),
    )
    back_x = center[0] - (ROOM_SIZE[0] / 2.0 - ROOM_WALL - ROOM_BACK_TRIGGER_SIZE[0] / 2.0 - 16.0)
    back_trigger = Box(
        center=(back_x, center[1], floor_z + ROOM_BACK_TRIGGER_SIZE[2] / 2.0),
        size=ROOM_BACK_TRIGGER_SIZE,
    )
    destination = _nudge_destination(
        (center[0], center[1]),
        floor_z,
        interior,
        (Aabb.from_center_size(back_trigger.center, back_trigger.size),),
    )
    return Room(
        interior,
        destination,
        destination_heading,
        back_trigger,
        back_target,
        back_destination,
        back_heading,
    )


@dataclass(frozen=True)
class FinishZone:
    """Finish platform teleport, its destination room and the room back-teleport."""

    platform_index: int
    trigger: Box
    destination_targetname: str
    destination: Tuple[float, float, float]
    destination_heading: float
    room: Room


def _room_row_step(trajectory: Trajectory) -> float:
    """``+1`` when the room row grows towards +Y, ``-1`` towards -Y."""
    return 1.0 if _room_row_origin(trajectory)[1] >= trajectory.bounds.center[1] else -1.0


def _room_row_origin(trajectory: Trajectory) -> Tuple[float, float, float]:
    """``(first room centre X, centre Y, floor Z)`` for the finish/secret room row.

    Bug 3: the rooms no longer sit behind the start on -X.  They are laid out
    in a row along Y on whichever side of the playable bounds (+Y or -Y) has
    more headroom inside ``+-WORLD_SAFE_LIMIT``, starting ``ROOM_CLEARANCE``
    beyond the bounds so they never drag the sun/sky or touch the map; the
    floor sits at the top of the playable bounds.  X is centred on the bounds
    and clamped into the safe perimeter.  Raises ``ValueError`` when the room
    row cannot fit inside the safe world on either side.
    """
    bounds = trajectory.bounds
    room_count = 0
    finish_index = trajectory.finish_platform
    if finish_index is not None and finish_index < len(trajectory.platforms):
        room_count += 1
    room_count += len(trajectory.secrets)
    room_count = max(1, room_count)
    stride = ROOM_SIZE[1] + ROOM_GAP
    row_span = ROOM_SIZE[1] + (room_count - 1) * stride
    half_x = ROOM_SIZE[0] / 2.0
    if half_x > WORLD_SAFE_LIMIT:
        raise ValueError(
            f"room width {ROOM_SIZE[0]:.0f} u does not fit inside +-{WORLD_SAFE_LIMIT:.0f} u X"
        )
    center_x = min(
        max(bounds.center[0], -WORLD_SAFE_LIMIT + half_x),
        WORLD_SAFE_LIMIT - half_x,
    )
    plus_headroom = WORLD_SAFE_LIMIT - (bounds.max[1] + ROOM_CLEARANCE + row_span)
    minus_headroom = (bounds.min[1] - ROOM_CLEARANCE - row_span) + WORLD_SAFE_LIMIT
    if plus_headroom < 0.0 and minus_headroom < 0.0:
        raise ValueError(
            f"{room_count} finish/secret room(s) need {row_span:.0f} u beyond the "
            f"trajectory Y bounds ({bounds.min[1]:.0f}..{bounds.max[1]:.0f}) but the "
            f"world safe perimeter is +-{WORLD_SAFE_LIMIT:.0f} u"
        )
    if plus_headroom >= minus_headroom:
        origin_y = bounds.max[1] + ROOM_CLEARANCE + ROOM_SIZE[1] / 2.0
    else:
        origin_y = (
            bounds.min[1]
            - ROOM_CLEARANCE
            - ROOM_SIZE[1] / 2.0
            - (room_count - 1) * stride
        )
    return (center_x, origin_y, bounds.max[2])


def finish_zone(trajectory: Trajectory) -> FinishZone | None:
    """Finish teleport + room, or ``None`` when the trajectory has no finish.

    The ``trigger_teleport`` volume is centred on the finish platform top and
    sized so it stays inside the platform footprint; the destination room sits
    ``ROOM_CLEARANCE`` beyond the playable bounds on the Y side with more safe
    headroom, its floor level with the top of the playable bounds.  The room
    back-teleport targets the start platform, so a finished run can be restarted.
    """
    index = trajectory.finish_platform
    if index is None or index >= len(trajectory.platforms):
        return None
    trigger = _finish_trigger_box(trajectory)
    assert trigger is not None
    origin_x, origin_y, floor_z = _room_row_origin(trajectory)
    start = trajectory.platforms[0]
    back_destination = _nudge_destination(
        (start.center[0], start.center[1]),
        start.center[2],
        start.aabb,
        _platform_trigger_boxes(trajectory),
    )
    room = _room(
        (origin_x, origin_y),
        floor_z,
        "bh_tp_finish_back",
        0.0,
        back_destination,
        start.heading,
    )
    return FinishZone(
        index,
        trigger,
        "bh_tp_finish",
        room.destination,
        room.destination_heading,
        room,
    )


@dataclass(frozen=True)
class SecretZone:
    """One secret's teleport volume, destination room and room back-teleport."""

    index: int
    source_platform: int
    trigger: Box
    destination_targetname: str
    destination: Tuple[float, float, float]
    destination_heading: float
    room: Room


def secret_zones(trajectory: Trajectory) -> Tuple[SecretZone, ...]:
    """One :class:`SecretZone` per secret, rooms laid out in the finish/secret row.

    Each secret room's back-teleport targets the checkpoint at or after the
    secret's source platform, so finding a secret never skips the run.
    """
    if not trajectory.secrets:
        return ()
    origin_x, origin_y, floor_z = _room_row_origin(trajectory)
    # The finish room, when present, takes the first slot so rooms never overlap.
    slot = 1 if trajectory.finish_platform is not None else 0
    step = _room_row_step(trajectory)
    triggers = _platform_trigger_boxes(trajectory)
    zones: list[SecretZone] = []
    for index, secret in enumerate(trajectory.secrets):
        center_y = origin_y + step * (slot + index) * (ROOM_SIZE[1] + ROOM_GAP)
        checkpoint = trajectory.platforms[secret.checkpoint_platform]
        back_destination = _nudge_destination(
            (checkpoint.center[0], checkpoint.center[1]),
            checkpoint.center[2],
            checkpoint.aabb,
            triggers,
        )
        room = _room(
            (origin_x, center_y),
            floor_z,
            f"bh_tp_secret_back_{index}",
            0.0,
            back_destination,
            checkpoint.heading,
        )
        trigger = Box(
            center=secret.trigger_aabb.center,
            size=secret.trigger_aabb.size,
        )
        zones.append(
            SecretZone(
                index,
                secret.segment_index,
                trigger,
                f"bh_tp_secret_dest_{index}",
                room.destination,
                room.destination_heading,
                room,
            )
        )
    return tuple(zones)


def zone_boxes(trajectory: Trajectory) -> Tuple[Box, ...]:
    """All finish/secret room boxes :func:`trajectory_map` emits as world brushes."""
    boxes: list[Box] = []
    finish = finish_zone(trajectory)
    if finish is not None:
        boxes.extend(room_boxes(finish.room))
    for zone in secret_zones(trajectory):
        boxes.extend(room_boxes(zone.room))
    return tuple(boxes)


def _map_rooms(trajectory: Trajectory) -> Tuple[Room, ...]:
    """Finish room plus every secret room, in emission order."""
    # Late-bound on purpose: tests monkeypatch ``bhop_gen.layouts.<name>``.
    from bhop_gen import layouts  # noqa: PLC0415

    rooms: list[Room] = []
    finish = layouts.finish_zone(trajectory)
    if finish is not None:
        rooms.append(finish.room)
    rooms.extend(zone.room for zone in layouts.secret_zones(trajectory))
    return tuple(rooms)


def room_outer_aabb(room: Room) -> Aabb:
    """AABB of a room's floor and walls (its outer footprint, walls included)."""
    boxes = room_boxes(room)
    outer = Aabb.from_center_size(boxes[0].center, boxes[0].size)
    for box in boxes[1:]:
        outer = outer.union(Aabb.from_center_size(box.center, box.size))
    return outer


def room_supports(
    trajectory: Trajectory, base_top: float | None = None
) -> Tuple[Box, ...]:
    """Four square corner posts under each finish/secret room, down to the base slab.

    Each post is ``ROOM_POST_SIZE`` square, inset ``ROOM_POST_INSET`` inside the
    room's outer footprint corner, and runs from the room floor underside to
    ``base_top``; posts are emitted with the room material.  They belong here
    rather than in :func:`architecture_boxes` because they are sized by a
    :class:`Room` and share the room material, while the base slab and columns
    keep the ``base_alt`` look.

    Rooms stand beyond the playable bounds and the per-tier fall teleport
    volumes stay within ``TELEPORT_MARGIN`` of their tier bounds, so a post
    shares at most a face with a teleport slab and never intersects any
    ``trigger_teleport`` volume (a post that somehow would is dropped).  The
    whole-map safety trigger is not in that check: it spans the base slab up to
    below the lowest platform, so the posts stand inside the invisible volume,
    exactly like the support columns.
    """
    # Late-bound on purpose: tests monkeypatch ``bhop_gen.layouts.<name>``.
    from bhop_gen import layouts  # noqa: PLC0415

    rooms = _map_rooms(trajectory)
    if not rooms:
        return ()
    if base_top is None:
        base = layouts.base_slab(trajectory)
        if base is None:
            return ()
        base_top = base.center[2] + base.size[2] / 2.0
    triggers: list[Aabb] = [
        Aabb.from_center_size(box.center, box.size)
        for volume in layouts.teleport_volumes(trajectory)
        for box in volume.boxes
    ]
    triggers.extend(_platform_trigger_boxes(trajectory))
    triggers.extend(
        Aabb.from_center_size(room.back_trigger.center, room.back_trigger.size)
        for room in rooms
    )
    half = ROOM_POST_SIZE / 2.0
    supports: list[Box] = []
    for room in rooms:
        outer = room_outer_aabb(room)
        top = room.interior.min[2] - ROOM_FLOOR
        bottom = min(base_top, top)
        height = top - bottom
        if height <= 0.0:
            continue
        edge_x = outer.size[0] / 2.0 - ROOM_POST_INSET - half
        edge_y = outer.size[1] / 2.0 - ROOM_POST_INSET - half
        if edge_x <= 0.0 or edge_y <= 0.0:
            continue
        for sign_x in (-1.0, 1.0):
            for sign_y in (-1.0, 1.0):
                center = (
                    outer.center[0] + sign_x * edge_x,
                    outer.center[1] + sign_y * edge_y,
                    (top + bottom) / 2.0,
                )
                box = Box(
                    center=center,
                    size=(ROOM_POST_SIZE, ROOM_POST_SIZE, height),
                )
                post = Aabb.from_center_size(box.center, box.size)
                if any(overlap(post, trigger) for trigger in triggers):
                    continue
                supports.append(box)
    return tuple(supports)
