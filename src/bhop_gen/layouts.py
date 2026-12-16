"""Ready-made map layouts built on top of :mod:`bhop_gen.kv3.schema`."""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil, sqrt
from typing import Tuple

from bhop_gen.geometry.aabb import Aabb, overlap
from bhop_gen.geometry.ballistics import PUSH_REACH_MARGIN
from bhop_gen.geometry.mesh import Box, fmt_float
from bhop_gen.geometry.ramps import GRAVITY
from bhop_gen.geometry.trajectory import (
    ASCENT_RECEIVER_MARGIN,
    Ascent,
    Tier,
    Trajectory,
    spawn_grid_offsets,
)
from bhop_gen.kv3.schema import MapDocument

SPAWN_HEIGHT: float = 0.4147644043  # player origin above the platform top
DESTINATION_HEIGHT: float = 0.0000305176  # teleport destination above the top
TELEPORT_MARGIN: float = 1024.0
TELEPORT_LOW_Z: float = -1024.0
TELEPORT_HIGH_Z: float = -64.0

#: ``trigger_push`` launch margin above the required ascent height (Stage 3.2b).
PUSH_HEIGHT_MARGIN: float = 64.0
PUSH_SPEED_MIN: int = 1
PUSH_SPEED_MAX: int = 2048

#: Source pitch/yaw/roll for a straight-up launch (pitch +90 = +Z).
PUSHDIR_UP: Tuple[float, float, float] = (90.0, 0.0, 0.0)

#: Per-tier fall teleport catcher slabs (Stage 3.2b).  The strict spec range
#: ``[tier_bottom - 512, lowest_top - 16]`` overlaps other tiers/solids for
#: stacked waves, so each volume is a thin Z-slab starting in that range that
#: avoids every solid, shaft and previously placed volume, dropping deeper
#: when the preferred band is fully blocked.
TELEPORT_SLAB_STEP: float = 8.0
TELEPORT_SLAB_THICKNESSES: Tuple[float, ...] = (32.0, 24.0, 16.0, 8.0)

#: Architectural support structures (Stage 3.3): a centred support column under
#: the start platform and every checkpoint platform, and one wide base slab
#: under the whole map hiding the skybox void.  Both are solids built with the
#: platform box builder (same material as the platforms until role materials
#: arrive in Stage 3.5).
#:
#: A column runs from the underside of its platform down to the top of the base
#: slab, but it may pass through an invisible per-tier ``trigger_teleport`` slab
#: (the player is teleported at the slab before reaching the base).  It must
#: never intersect a solid platform, surf ramp or push shaft, so a column is
#: truncated at the top of the first such obstacle below its platform and is
#: skipped when that leaves less than ``COLUMN_MIN_HEIGHT`` (e.g. a push-ascent
#: receiver sits directly above its push shaft).  The finish platform (Stage
#: 3.3) can request a column through :func:`column_at`.
COLUMN_SIZE_SCALE: float = 0.5
COLUMN_MIN_SIZE: float = 96.0
COLUMN_MIN_HEIGHT: float = 16.0
BASE_SLAB_MARGIN: float = 512.0
BASE_SLAB_THICKNESS: float = 64.0
BASE_SLAB_SLAB_CLEARANCE: float = 64.0

#: Finish zone (Stage 3.3).  The finish ``trigger_teleport`` stands on the
#: finish platform top; the destination lives in a small open-top room placed
#: ``ROOM_CLEARANCE`` sideways of the playable bounds so it never drags the
#: sun/sky or collides with the map.  Rooms are laid out in a row along +X.
FINISH_TRIGGER_SIZE: Tuple[float, float, float] = (128.0, 128.0, 128.0)
ROOM_SIZE: Tuple[float, float, float] = (512.0, 512.0, 256.0)
ROOM_WALL: float = 32.0
ROOM_FLOOR: float = 64.0
ROOM_CLEARANCE: float = 1024.0
ROOM_GAP: float = 256.0
ROOM_BACK_TRIGGER_SIZE: Tuple[float, float, float] = (128.0, 128.0, 128.0)

#: Optional material override for the finish/secret room brushes, a
#: ``materials/...`` path.  ``None`` keeps the platform template material; set
#: it to recolour the rooms once a theme material exists (Stage 3.5).
ROOM_MATERIAL: str | None = None


def linear_map(
    count: int = 5,
    size: tuple[float, float, float] = (512, 512, 64),
    gap: float = 128.0,
) -> MapDocument:
    """``count`` platforms in a row along +X, tops at Z = 0, with a fell-off teleport.

    Platform ``i`` is centred at ``(i * (size_x + gap), 0, -size_z / 2)`` so that
    every top surface sits on the Z = 0 plane; the single ``trigger_teleport``
    spans the whole XY footprint (plus a margin) below the platforms.
    """
    if count < 1:
        raise ValueError(f"count must be at least 1, got {count!r}")
    size_x, size_y, size_z = (float(value) for value in size)
    if size_x <= 0 or size_y <= 0 or size_z <= 0:
        raise ValueError(f"size must be positive, got {size!r}")

    document = MapDocument.from_template()
    document.clear_world()

    stride = size_x + float(gap)
    for index in range(count):
        document.platform(
            Box(
                center=(index * stride, 0.0, -size_z / 2),
                size=(size_x, size_y, size_z),
            )
        )

    document.spawn_point((0.0, 0.0, SPAWN_HEIGHT))
    document.sun((0.0, 0.0, 256.0), "45 45 0")
    document.sky((0.0, 4096.0, 0.0))
    document.teleport_destination((0.0, 0.0, DESTINATION_HEIGHT), "tp_startB")

    low_x = -size_x / 2 - TELEPORT_MARGIN
    high_x = (count - 1) * stride + size_x / 2 + TELEPORT_MARGIN
    low_y = -size_y / 2 - TELEPORT_MARGIN
    high_y = size_y / 2 + TELEPORT_MARGIN
    document.trigger_teleport(
        Box(
            center=((low_x + high_x) / 2, (low_y + high_y) / 2, (TELEPORT_LOW_Z + TELEPORT_HIGH_Z) / 2),
            size=(high_x - low_x, high_y - low_y, TELEPORT_HIGH_Z - TELEPORT_LOW_Z),
        ),
        "tp_startB",
    )
    return document


TELEPORT_FLOOR_DROP: float = 512.0  # trigger bottom sits this far below the trajectory bounds
TELEPORT_TOP_OFFSET: float = 16.0  # trigger top sits this far below the lowest platform top


def _angles_string(heading: float) -> str:
    """``"pitch yaw roll"`` qangle facing ``heading`` (degrees, 0 = +X)."""
    return f"0 {fmt_float(heading)} 0"


@dataclass(frozen=True)
class PushTriggerSpec:
    """``trigger_push`` launch direction (pitch, yaw, roll) and integer speed."""

    direction: Tuple[float, float, float]
    speed: int


def push_trigger_spec(trajectory: Trajectory, ascent: Ascent) -> PushTriggerSpec:
    """Vertical ballistic push settings for a ``push`` :class:`Ascent`.

    A push shaft is always vertical: the receiving platform is centred directly
    above the entry/shaft footprint with ``ASCENT_RECEIVER_MARGIN`` clearance on
    every side, so the launch direction is always :data:`PUSHDIR_UP`.  The
    required vertical speed makes the ballistic reach cover the rise with the
    validator's margin: ``reach = speed^2 / (2 g) >= ascent_height *
    PUSH_REACH_MARGIN`` with CS2 gravity ``g = 800 u/s^2``, so
    ``speed = ceil(sqrt(2 * g * ascent_height * PUSH_REACH_MARGIN))``; the
    integer speed is clamped to ``PUSH_SPEED_MIN..PUSH_SPEED_MAX``.
    """
    if ascent.kind != "push" or ascent.shaft_aabb is None:
        raise ValueError("push_trigger_spec requires a push ascent with a shaft_aabb")
    segment = trajectory.segments[ascent.receiving_segment]
    entry = trajectory.platforms[segment.start]
    receiver = trajectory.platforms[segment.end]
    shaft = ascent.shaft_aabb
    height = receiver.center[2] - entry.center[2]
    if height <= 0:
        raise ValueError(f"push ascent height must be > 0, got {height!r}")
    margin = ASCENT_RECEIVER_MARGIN
    covered = (
        receiver.center[0] - receiver.size[0] / 2.0 + margin <= shaft.min[0]
        and shaft.max[0] <= receiver.center[0] + receiver.size[0] / 2.0 - margin
        and receiver.center[1] - receiver.size[1] / 2.0 + margin <= shaft.min[1]
        and shaft.max[1] <= receiver.center[1] + receiver.size[1] / 2.0 - margin
    )
    if not covered:
        raise ValueError(
            "push shaft footprint must be inside the receiving platform with "
            f"{margin} margin"
        )
    required = sqrt(2.0 * GRAVITY * height * PUSH_REACH_MARGIN)
    speed = min(PUSH_SPEED_MAX, max(PUSH_SPEED_MIN, int(ceil(required - 1e-9))))
    return PushTriggerSpec(direction=PUSHDIR_UP, speed=speed)


@dataclass(frozen=True)
class TeleportVolume:
    """Per-tier fall teleport volume wired to one destination entity."""

    tier_index: int
    targetname: str
    checkpoint_platform: int
    heading: float
    destination: Tuple[float, float, float]
    box: Box


def _volume_tiers(trajectory: Trajectory) -> Tuple[Tier, ...]:
    if trajectory.tiers:
        return trajectory.tiers
    return (
        Tier(
            0,
            tuple(range(len(trajectory.segments))),
            tuple(range(len(trajectory.platforms))),
            None,
        ),
    )


def teleport_volumes(trajectory: Trajectory) -> Tuple[TeleportVolume, ...]:
    """One fall teleport volume + destination target per tier.

    XY of each volume is the tier AABB expanded by ``TELEPORT_MARGIN`` so a
    fall from any tier platform is caught.  In Z the volume is the highest
    free slab (32 u, falling back to thinner slabs) below the tier's solids
    that intersects no platform, ramp, push-trigger shaft or previously
    placed teleport volume; the preferred band starts at
    ``tier_bottom - TELEPORT_FLOOR_DROP`` and deeper space is used when
    stacked tiers block it.  Tiers are placed highest-solids first and a
    later slab must stay strictly below any already placed slab whose XY it
    overlaps, so a higher tier's catcher is always hit before a lower tier's.
    The destination sits on the first checkpoint platform owned by the tier
    (platform 0 for tier 0) facing that platform's leaving-segment heading.
    """
    if not trajectory.platforms:
        raise ValueError("trajectory must contain at least one platform")
    solids: list[Aabb] = [platform.aabb for platform in trajectory.platforms]
    solids.extend(ramp.aabb for _, ramp in trajectory.ramps)
    solids.extend(secret.box for secret in trajectory.secrets)
    for ascent in trajectory.ascents:
        if ascent.shaft_aabb is not None:
            solids.append(ascent.shaft_aabb)
    obstacles = list(solids)
    placed: list[Aabb] = []
    volumes: dict[int, TeleportVolume] = {}
    checkpoints = set(trajectory.checkpoints)
    max_thickness = max(TELEPORT_SLAB_THICKNESSES)
    min_thickness = min(TELEPORT_SLAB_THICKNESSES)

    # Tier geometry first; placement order is highest tier solids first so that
    # where tier footprints overlap in XY a higher tier's catcher stays above a
    # lower tier's catcher, never the other way round.
    tier_bounds: list[Tuple[Tier, float, float, float, float, float, float]] = []
    for tier in _volume_tiers(trajectory):
        segment_set = set(tier.segments)
        tier_boxes = [trajectory.platforms[index].aabb for index in tier.platforms]
        tier_boxes.extend(
            ramp.aabb for segment, ramp in trajectory.ramps if segment in segment_set
        )
        if not tier_boxes or not tier.platforms:
            raise ValueError(f"tier {tier.index} has no platforms")
        bounds = tier_boxes[0]
        for item in tier_boxes[1:]:
            bounds = bounds.union(item)
        low_x = bounds.min[0] - TELEPORT_MARGIN
        high_x = bounds.max[0] + TELEPORT_MARGIN
        low_y = bounds.min[1] - TELEPORT_MARGIN
        high_y = bounds.max[1] + TELEPORT_MARGIN
        tier_bottom = min(item.min[2] for item in tier_boxes)
        lowest_top = min(trajectory.platforms[index].center[2] for index in tier.platforms)
        tier_bounds.append((tier, low_x, high_x, low_y, high_y, tier_bottom, lowest_top))

    for tier, low_x, high_x, low_y, high_y, tier_bottom, lowest_top in sorted(
        tier_bounds, key=lambda item: (-item[5], item[0].index)
    ):
        upper_z = min(
            lowest_top - TELEPORT_TOP_OFFSET,
            tier_bottom - TELEPORT_TOP_OFFSET,
        )
        # The preferred band is [tier_bottom - 512, tier_bottom - 16]; stacked
        # waves can occupy all of it in overlapping XY, so scan further down
        # until below every obstacle if necessary.
        deep_floor = min(item.min[2] for item in obstacles) - max_thickness - TELEPORT_SLAB_STEP

        chosen: Aabb | None = None
        z = upper_z
        while z - min_thickness >= deep_floor - 1e-9:
            for thickness in TELEPORT_SLAB_THICKNESSES:
                if z - thickness < deep_floor - 1e-9:
                    continue
                candidate = Aabb((low_x, low_y, z - thickness), (high_x, high_y, z))
                if any(overlap(candidate, item) for item in obstacles):
                    continue
                if any(
                    candidate.max[2] > other.min[2] + 1e-9
                    for other in placed
                    if candidate.min[0] < other.max[0]
                    and other.min[0] < candidate.max[0]
                    and candidate.min[1] < other.max[1]
                    and other.min[1] < candidate.max[1]
                ):
                    continue
                chosen = candidate
                break
            if chosen is not None:
                break
            z -= TELEPORT_SLAB_STEP
        if chosen is None:
            raise ValueError(
                f"no free teleport slab for tier {tier.index} below Z {upper_z:.1f}"
            )
        obstacles.append(chosen)
        placed.append(chosen)

        owned = set(tier.platforms)
        checkpoint_platform = next(
            (index for index in trajectory.checkpoints if index in owned),
            tier.platforms[0],
        )
        if checkpoint_platform not in checkpoints and trajectory.checkpoints:
            checkpoint_platform = tier.platforms[0]
        checkpoint = trajectory.platforms[checkpoint_platform]
        destination = (
            checkpoint.center[0],
            checkpoint.center[1],
            checkpoint.center[2] + DESTINATION_HEIGHT,
        )
        targetname = f"bh_tp_tier_{tier.index}"
        volumes[tier.index] = TeleportVolume(
            tier_index=tier.index,
            targetname=targetname,
            checkpoint_platform=checkpoint_platform,
            heading=checkpoint.heading,
            destination=destination,
            box=Box(center=chosen.center, size=chosen.size),
        )
    return tuple(volumes[index] for index in sorted(volumes))


def base_slab(
    trajectory: Trajectory,
    volumes: Tuple[TeleportVolume, ...] | None = None,
) -> Box | None:
    """Wide base slab under the whole map, hiding the black skybox bottom.

    XY covers the trajectory bounds plus ``BASE_SLAB_MARGIN`` on every side so
    its centre matches the trajectory bounds centre; the top sits
    ``BASE_SLAB_SLAB_CLEARANCE`` below the lowest per-tier ``trigger_teleport``
    slab bottom and the slab is ``BASE_SLAB_THICKNESS`` thick.
    """
    if not trajectory.platforms:
        return None
    if volumes is None:
        volumes = teleport_volumes(trajectory)
    if volumes:
        lowest_slab_bottom = min(
            volume.box.center[2] - volume.box.size[2] / 2.0 for volume in volumes
        )
    else:
        lowest_slab_bottom = trajectory.bounds.min[2]
    top = lowest_slab_bottom - BASE_SLAB_SLAB_CLEARANCE
    bounds = trajectory.bounds
    center_x, center_y, _ = bounds.center
    return Box(
        center=(center_x, center_y, top - BASE_SLAB_THICKNESS / 2.0),
        size=(
            bounds.size[0] + 2.0 * BASE_SLAB_MARGIN,
            bounds.size[1] + 2.0 * BASE_SLAB_MARGIN,
            BASE_SLAB_THICKNESS,
        ),
    )


def column_at(
    platform_box: Aabb,
    base_top: float,
    obstacles: Tuple[Aabb, ...] | list[Aabb] = (),
) -> Box | None:
    """Centred support column under ``platform_box`` (also usable by the finish).

    The footprint is a centred square of side
    ``max(COLUMN_MIN_SIZE, min(x, y) * COLUMN_SIZE_SCALE)``.  The column runs
    from the platform underside down to ``base_top`` unless an ``obstacles``
    AABB (solids and push shafts; the platform itself must not be included)
    shares its XY footprint from below, in which case it stops on that
    obstacle's top face.  Returns ``None`` when the remaining height is below
    ``COLUMN_MIN_HEIGHT``.  Teleport slabs are intentionally not obstacles: a
    column may pierce an invisible trigger.
    """
    size = max(
        COLUMN_MIN_SIZE,
        min(platform_box.size[0], platform_box.size[1]) * COLUMN_SIZE_SCALE,
    )
    cx, cy = platform_box.center[0], platform_box.center[1]
    top = platform_box.min[2]
    bottom = min(base_top, top)
    low_x, high_x = cx - size / 2.0, cx + size / 2.0
    low_y, high_y = cy - size / 2.0, cy + size / 2.0
    for obstacle in obstacles:
        if obstacle.min[0] >= high_x - 1e-6 or obstacle.max[0] <= low_x + 1e-6:
            continue
        if obstacle.min[1] >= high_y - 1e-6 or obstacle.max[1] <= low_y + 1e-6:
            continue
        if obstacle.max[2] <= top + 1e-6 and obstacle.max[2] > bottom:
            bottom = obstacle.max[2]
    height = top - bottom
    if height < COLUMN_MIN_HEIGHT:
        return None
    return Box(center=(cx, cy, (top + bottom) / 2.0), size=(size, size, height))


def support_columns(
    trajectory: Trajectory, base_top: float
) -> Tuple[Tuple[int, Box], ...]:
    """``(platform_index, column box)`` for platform 0 and every checkpoint.

    Ramps, push shafts and every other platform are obstacles; the owning
    platform is excluded so the column starts at its underside.
    """
    platforms = [platform.aabb for platform in trajectory.platforms]
    other_solids: list[Aabb] = [ramp.aabb for _, ramp in trajectory.ramps]
    other_solids.extend(
        ascent.shaft_aabb
        for ascent in trajectory.ascents
        if ascent.shaft_aabb is not None
    )
    other_solids.extend(secret.box for secret in trajectory.secrets)
    columns: list[Tuple[int, Box]] = []
    indices = set(trajectory.checkpoints) | {0}
    if trajectory.finish_platform is not None:
        indices.add(trajectory.finish_platform)
    for index in sorted(indices):
        if index >= len(platforms):
            continue
        obstacles = other_solids + [
            box for other_index, box in enumerate(platforms) if other_index != index
        ]
        column = column_at(platforms[index], base_top, obstacles)
        if column is not None:
            columns.append((index, column))
    return tuple(columns)


def architecture_boxes(trajectory: Trajectory) -> Tuple[Box, ...]:
    """Base slab plus support columns, in emission order (base slab first).

    Shared by :func:`trajectory_map` and the tests so the document always
    carries exactly these architectural solids.
    """
    volumes = teleport_volumes(trajectory)
    base = base_slab(trajectory, volumes)
    if base is None:
        return ()
    base_top = base.center[2] + base.size[2] / 2.0
    return (base,) + tuple(column for _, column in support_columns(trajectory, base_top))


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
    destination = (center[0], center[1], floor_z + DESTINATION_HEIGHT)
    back_x = center[0] - (ROOM_SIZE[0] / 2.0 - ROOM_WALL - ROOM_BACK_TRIGGER_SIZE[0] / 2.0 - 16.0)
    back_trigger = Box(
        center=(back_x, center[1], floor_z + ROOM_BACK_TRIGGER_SIZE[2] / 2.0),
        size=ROOM_BACK_TRIGGER_SIZE,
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


def _room_row_origin(trajectory: Trajectory) -> Tuple[float, float, float]:
    """``(first room centre X, centre Y, floor Z)`` for the finish/secret room row.

    Rooms are laid out along +X, ``ROOM_CLEARANCE`` beyond the playable bounds so
    they never drag the sun/sky or touch the map; the floor sits at the top of the
    playable bounds.  The finish room, when present, occupies the first slot.
    """
    bounds = trajectory.bounds
    return (
        bounds.max[0] + ROOM_CLEARANCE + ROOM_SIZE[0] / 2.0,
        bounds.center[1],
        bounds.max[2],
    )


def finish_zone(trajectory: Trajectory) -> FinishZone | None:
    """Finish teleport + room, or ``None`` when the trajectory has no finish.

    The ``trigger_teleport`` volume is centred on the finish platform top and
    sized so it stays inside the platform footprint; the destination room sits
    ``ROOM_CLEARANCE`` to the +X side of the playable bounds, its floor level
    with the top of the playable bounds.  The room back-teleport targets the
    start platform, so a finished run can be restarted.
    """
    index = trajectory.finish_platform
    if index is None or index >= len(trajectory.platforms):
        return None
    platform = trajectory.platforms[index]
    size = (
        min(FINISH_TRIGGER_SIZE[0], platform.size[0]),
        min(FINISH_TRIGGER_SIZE[1], platform.size[1]),
        FINISH_TRIGGER_SIZE[2],
    )
    trigger = Box(
        center=(
            platform.center[0],
            platform.center[1],
            platform.center[2] + size[2] / 2.0,
        ),
        size=size,
    )
    origin_x, origin_y, floor_z = _room_row_origin(trajectory)
    start = trajectory.platforms[0]
    back_destination = (
        start.center[0],
        start.center[1],
        start.center[2] + DESTINATION_HEIGHT,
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
    """One :class:`SecretZone` per secret, rooms laid out in a row along +X.

    Each secret room's back-teleport targets the checkpoint at or after the
    secret's source platform, so finding a secret never skips the run.
    """
    if not trajectory.secrets:
        return ()
    origin_x, origin_y, floor_z = _room_row_origin(trajectory)
    # The finish room, when present, takes the first slot so rooms never overlap.
    slot = 1 if trajectory.finish_platform is not None else 0
    zones: list[SecretZone] = []
    for index, secret in enumerate(trajectory.secrets):
        center_x = origin_x + (slot + index) * (ROOM_SIZE[0] + ROOM_GAP)
        checkpoint = trajectory.platforms[secret.checkpoint_platform]
        back_destination = (
            checkpoint.center[0],
            checkpoint.center[1],
            checkpoint.center[2] + DESTINATION_HEIGHT,
        )
        room = _room(
            (center_x, origin_y),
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


def spawn_points(trajectory: Trajectory) -> Tuple[Tuple[float, float, float], ...]:
    """World origins of ``info_player_terrorist`` spawns on platform 0.

    The grid is centred on platform 0 with ``SPAWN_SPACING`` between neighbours;
    Z sits ``SPAWN_HEIGHT`` above the platform top.
    """
    if not trajectory.platforms:
        raise ValueError("trajectory must contain at least one platform")
    platform = trajectory.platforms[0]
    z = platform.center[2] + SPAWN_HEIGHT
    return tuple(
        (platform.center[0] + dx, platform.center[1] + dy, z)
        for dx, dy in spawn_grid_offsets(max(1, trajectory.spawn_count))
    )


def trajectory_map(trajectory: Trajectory) -> MapDocument:
    """Map for ``trajectory``: platforms, ramps, support structures, spawns, per-tier teleports and pushes."""
    if not trajectory.platforms:
        raise ValueError("trajectory must contain at least one platform")

    document = MapDocument.from_template()
    document.clear_world()

    for platform in trajectory.platforms:
        cx, cy, top_z = platform.center
        size_x, size_y, size_z = platform.size
        document.platform(
            Box(center=(cx, cy, top_z - size_z / 2), size=(size_x, size_y, size_z))
        )
    for _, ramp in trajectory.ramps:
        document.ramp(ramp)

    volumes = teleport_volumes(trajectory)
    architecture = architecture_boxes(trajectory)
    for box in architecture:
        document.platform(box)

    first = trajectory.platforms[0]
    heading = first.heading
    for origin in spawn_points(trajectory):
        document.spawn_point(origin, _angles_string(heading))

    bounds = trajectory.bounds
    if architecture:
        # The base slab is concentric with the trajectory bounds and sits below
        # every solid, so the union keeps the same X/Y centre and top Z.
        base = architecture[0]
        bounds = bounds.union(Aabb.from_center_size(base.center, base.size))
    center_x, center_y, _ = bounds.center
    document.sun((center_x, center_y, bounds.max[2] + 256.0), "45 45 0")
    document.sky((center_x, center_y, bounds.max[2]))

    for volume in volumes:
        document.teleport_destination(
            volume.destination, volume.targetname, _angles_string(volume.heading)
        )
        document.trigger_teleport(volume.box, volume.targetname)

    for ascent in trajectory.ascents:
        if ascent.kind == "push" and ascent.shaft_aabb is not None:
            spec = push_trigger_spec(trajectory, ascent)
            document.trigger_push(ascent.shaft_aabb, spec.direction, spec.speed)

    finish = finish_zone(trajectory)
    if finish is not None:
        for box in room_boxes(finish.room):
            document.platform(box, ROOM_MATERIAL)
        document.teleport_destination(
            finish.destination,
            finish.destination_targetname,
            _angles_string(finish.destination_heading),
        )
        document.trigger_teleport(finish.trigger, finish.destination_targetname)
        document.teleport_destination(
            finish.room.back_destination,
            finish.room.back_target,
            _angles_string(finish.room.back_heading),
        )
        document.trigger_teleport(finish.room.back_trigger, finish.room.back_target)

    for zone in secret_zones(trajectory):
        for box in room_boxes(zone.room):
            document.platform(box, ROOM_MATERIAL)
        document.teleport_destination(
            zone.destination,
            zone.destination_targetname,
            _angles_string(zone.destination_heading),
        )
        document.trigger_teleport(zone.trigger, zone.destination_targetname)
        document.teleport_destination(
            zone.room.back_destination,
            zone.room.back_target,
            _angles_string(zone.room.back_heading),
        )
        document.trigger_teleport(zone.room.back_trigger, zone.room.back_target)

    return document
