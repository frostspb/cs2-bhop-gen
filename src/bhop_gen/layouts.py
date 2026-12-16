"""Ready-made map layouts built on top of :mod:`bhop_gen.kv3.schema`."""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil, sqrt
from typing import Tuple

from bhop_gen.geometry.aabb import Aabb, overlap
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
    required vertical speed is ``sqrt(2 * g * (ascent_height + margin))`` with
    CS2 gravity ``g = 800 u/s^2`` and a 64 u launch margin; the integer speed is
    ``ceil(required)`` clamped to ``PUSH_SPEED_MIN..PUSH_SPEED_MAX``.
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
    rise = height + PUSH_HEIGHT_MARGIN
    required = sqrt(2.0 * GRAVITY * rise)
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
    """Map for ``trajectory``: platforms, ramps, spawns, per-tier teleports and pushes."""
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

    first = trajectory.platforms[0]
    heading = first.heading
    for origin in spawn_points(trajectory):
        document.spawn_point(origin, _angles_string(heading))

    bounds = trajectory.bounds
    center_x, center_y, _ = bounds.center
    document.sun((center_x, center_y, bounds.max[2] + 256.0), "45 45 0")
    document.sky((center_x, center_y, bounds.max[2]))

    for volume in teleport_volumes(trajectory):
        document.teleport_destination(
            volume.destination, volume.targetname, _angles_string(volume.heading)
        )
        document.trigger_teleport(volume.box, volume.targetname)

    for ascent in trajectory.ascents:
        if ascent.kind == "push" and ascent.shaft_aabb is not None:
            spec = push_trigger_spec(trajectory, ascent)
            document.trigger_push(ascent.shaft_aabb, spec.direction, spec.speed)

    return document
