"""Fall-catcher layout: per-tier ``trigger_teleport`` volumes with their
destination entities and the trigger boxes standing on platform tops (the
rectangle-splitting and destination-nudging helpers live in :mod:`.geom`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

from bhop_gen.geometry.aabb import Aabb, overlap
from bhop_gen.geometry.mesh import Box
from bhop_gen.geometry.reachability import TELEPORT_TOP_CLEARANCE_MIN
from bhop_gen.geometry.trajectory import Tier, Trajectory

from .geom import _nudge_destination, _Rect, _split_xy_rectangles

#: Offset of the destination in the unmodified Hammer template (documentation
#: only: the generator now uses :data:`DESTINATION_HEIGHT`).
TEMPLATE_DESTINATION_HEIGHT: float = 0.0000305176


TELEPORT_MARGIN: float = 1024.0


TELEPORT_LOW_Z: float = -1024.0


TELEPORT_HIGH_Z: float = -64.0


#: Per-tier fall teleport catcher slabs (Stage 3.2b).  The strict spec range
#: ``[tier_bottom - 512, lowest_top - 16]`` overlaps other tiers/solids for
#: stacked waves, so each volume is a thin Z-slab starting in that range that
#: avoids every solid, shaft and previously placed volume, dropping deeper
#: when the preferred band is fully blocked.
TELEPORT_SLAB_STEP: float = 8.0


TELEPORT_SLAB_THICKNESSES: Tuple[float, ...] = (32.0, 24.0, 16.0, 8.0)


#: Finish zone (Stage 3.3).  The finish ``trigger_teleport`` stands on the
#: finish platform top; the destination lives in a small open-top room placed
#: ``ROOM_CLEARANCE`` sideways of the playable bounds so it never drags the
#: sun/sky or collides with the map.  Rooms are laid out in a row along +X.
FINISH_TRIGGER_SIZE: Tuple[float, float, float] = (128.0, 128.0, 128.0)


def _volume_tiers(trajectory: Trajectory) -> Tuple[Tier, ...]:
    """Tiers used for fall catchers (one whole-map tier when untiered)."""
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


@dataclass(frozen=True)
class TeleportVolume:
    """Per-tier fall teleport volumes wired to one destination entity.

    ``boxes`` are the emitted ``trigger_teleport`` brushes (one per free
    axis-aligned rectangle of the tier's margin-expanded footprint). ``box``
    is their union AABB and exists for reporting only; emission must iterate
    ``boxes``.
    """

    tier_index: int
    targetname: str
    checkpoint_platform: int
    heading: float
    destination: Tuple[float, float, float]
    boxes: Tuple[Box, ...]

    @property
    def box(self) -> Box:
        """Union AABB of :attr:`boxes` (reporting only)."""
        union = Aabb.from_center_size(self.boxes[0].center, self.boxes[0].size)
        for item in self.boxes[1:]:
            union = union.union(Aabb.from_center_size(item.center, item.size))
        return Box(center=union.center, size=union.size)


def _finish_trigger_box(trajectory: Trajectory) -> Box | None:
    """The finish ``trigger_teleport`` brush, or ``None`` without a finish."""
    index = trajectory.finish_platform
    if index is None or index >= len(trajectory.platforms):
        return None
    platform = trajectory.platforms[index]
    size = (
        min(FINISH_TRIGGER_SIZE[0], platform.size[0]),
        min(FINISH_TRIGGER_SIZE[1], platform.size[1]),
        FINISH_TRIGGER_SIZE[2],
    )
    return Box(
        center=(
            platform.center[0],
            platform.center[1],
            platform.center[2] + size[2] / 2.0,
        ),
        size=size,
    )


def _platform_trigger_boxes(trajectory: Trajectory) -> Tuple[Aabb, ...]:
    """Triggers standing on platform tops (finish + secret source volumes)."""
    boxes: list[Aabb] = []
    finish = _finish_trigger_box(trajectory)
    if finish is not None:
        boxes.append(Aabb.from_center_size(finish.center, finish.size))
    boxes.extend(secret.trigger_aabb for secret in trajectory.secrets)
    return tuple(boxes)


def _tier_bounds(trajectory: Trajectory) -> list[Tuple[Tier, Aabb]]:
    """``(tier, union AABB of its platforms and ramps)`` for every fall-catcher tier."""
    tier_geometry: list[Tuple[Tier, Aabb]] = []
    for tier in _volume_tiers(trajectory):
        segment_set = set(tier.segments)
        tier_boxes = [trajectory.platforms[index].aabb for index in tier.platforms]
        tier_boxes.extend(
            ramp.aabb for segment, ramp in trajectory.ramp_solids if segment in segment_set
        )
        if not tier_boxes or not tier.platforms:
            raise ValueError(f"tier {tier.index} has no platforms")
        bounds = tier_boxes[0]
        for item in tier_boxes[1:]:
            bounds = bounds.union(item)
        tier_geometry.append((tier, bounds))
    return tier_geometry


def _tier_rectangles(
    tier: Tier, bounds: Aabb, tier_geometry: list[Tuple[Tier, Aabb]]
) -> Tuple[_Rect, ...]:
    """Free XY rectangles of the tier's catcher footprint (other tiers cut out)."""
    other_footprints = tuple(
        (
            other_bounds.min[0] - TELEPORT_MARGIN,
            other_bounds.min[1] - TELEPORT_MARGIN,
            other_bounds.max[0] + TELEPORT_MARGIN,
            other_bounds.max[1] + TELEPORT_MARGIN,
        )
        for other_tier, other_bounds in tier_geometry
        if other_tier.index != tier.index
    )
    container = (
        bounds.min[0] - TELEPORT_MARGIN,
        bounds.min[1] - TELEPORT_MARGIN,
        bounds.max[0] + TELEPORT_MARGIN,
        bounds.max[1] + TELEPORT_MARGIN,
    )
    return _split_xy_rectangles(container, other_footprints)


def _free_slab(
    rectangle: _Rect,
    upper_z: float,
    deep_floor: float,
    obstacles: list[Aabb],
    placed: list[Aabb],
) -> Aabb | None:
    """Highest free Z-slab over ``rectangle``, scanning down to ``deep_floor``.

    A candidate must miss every solid obstacle and stay below every already
    placed catcher that shares its XY column.
    """
    low_x, low_y, high_x, high_y = rectangle
    min_thickness = min(TELEPORT_SLAB_THICKNESSES)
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
            return candidate
        z -= TELEPORT_SLAB_STEP
    return None


def _tier_slabs(
    trajectory: Trajectory,
    tier: Tier,
    bounds: Aabb,
    tier_geometry: list[Tuple[Tier, Aabb]],
    obstacles: list[Aabb],
    placed: list[Aabb],
) -> Tuple[Box, ...]:
    """Catcher slabs of ``tier``; each one is appended to ``obstacles`` and ``placed``."""
    lowest_top = min(trajectory.platforms[index].center[2] for index in tier.platforms)
    upper_z = min(lowest_top, bounds.min[2]) - TELEPORT_TOP_CLEARANCE_MIN
    # Scan downward from the preferred band until below every obstacle; a
    # rectangle whose column is fully blocked is dropped.
    deep_floor = (
        min(upper_z, min(item.min[2] for item in obstacles))
        - max(TELEPORT_SLAB_THICKNESSES)
        - TELEPORT_SLAB_STEP
    )
    tier_boxes: list[Box] = []
    for rectangle in _tier_rectangles(tier, bounds, tier_geometry):
        chosen = _free_slab(rectangle, upper_z, deep_floor, obstacles, placed)
        if chosen is None:
            continue
        obstacles.append(chosen)
        placed.append(chosen)
        tier_boxes.append(Box(center=chosen.center, size=chosen.size))
    return tuple(tier_boxes)


def _tier_checkpoint(trajectory: Trajectory, tier: Tier) -> int:
    """First checkpoint platform owned by ``tier``, else its first platform."""
    owned = set(tier.platforms)
    checkpoint_platform = next(
        (index for index in trajectory.checkpoints if index in owned),
        tier.platforms[0],
    )
    if checkpoint_platform not in trajectory.checkpoints and trajectory.checkpoints:
        checkpoint_platform = tier.platforms[0]
    return checkpoint_platform


def _resolve_volumes(
    trajectory: Trajectory,
    provisional: dict[int, Tuple[Tuple[Box, ...], int]],
    trigger_boxes: list[Aabb],
) -> Tuple[TeleportVolume, ...]:
    """Volumes in tier order, every destination nudged off all ``trigger_boxes``."""
    volumes: dict[int, TeleportVolume] = {}
    for tier_index in sorted(provisional):
        tier_boxes, checkpoint_platform = provisional[tier_index]
        checkpoint = trajectory.platforms[checkpoint_platform]
        destination = _nudge_destination(
            (checkpoint.center[0], checkpoint.center[1]),
            checkpoint.center[2],
            checkpoint.aabb,
            trigger_boxes,
        )
        volumes[tier_index] = TeleportVolume(
            tier_index=tier_index,
            targetname=f"bh_tp_tier_{tier_index}",
            checkpoint_platform=checkpoint_platform,
            heading=checkpoint.heading,
            destination=destination,
            boxes=tier_boxes,
        )
    return tuple(volumes[index] for index in sorted(volumes))


def teleport_volumes(trajectory: Trajectory) -> Tuple[TeleportVolume, ...]:
    """One fall teleport volume + destination target per tier.

    XY of each volume is the tier AABB expanded by ``TELEPORT_MARGIN`` minus the
    margin-expanded XY footprints of every *other* tier, split into a few
    non-overlapping axis-aligned rectangles. In Z every rectangle takes the
    highest free slab (32 u, falling back to thinner slabs) whose top sits
    ``TELEPORT_TOP_CLEARANCE_MIN`` below both the tier bottom and its lowest
    platform top, and that intersects no platform, ramp, push-trigger shaft or
    previously placed teleport volume; deeper space is used when the preferred
    band is blocked. The destination sits ``DESTINATION_HEIGHT`` above the first
    checkpoint platform owned by the tier (platform 0 for tier 0), facing that
    platform's leaving-segment heading and nudged off any triggering volume.
    """
    if not trajectory.platforms:
        raise ValueError("trajectory must contain at least one platform")
    solids: list[Aabb] = [platform.aabb for platform in trajectory.platforms]
    solids.extend(ramp.aabb for _, ramp in trajectory.ramp_solids)
    solids.extend(secret.box for secret in trajectory.secrets)
    solids.extend(
        ascent.shaft_aabb
        for ascent in trajectory.ascents
        if ascent.shaft_aabb is not None
    )
    obstacles = list(solids)
    placed: list[Aabb] = []
    tier_geometry = _tier_bounds(trajectory)

    # Placement order is highest tier solids first so that where tier footprints
    # overlap in XY a higher tier's catcher stays above a lower tier's catcher,
    # never the other way round.
    provisional: dict[int, Tuple[Tuple[Box, ...], int]] = {}
    ordered = sorted(tier_geometry, key=lambda item: (-item[1].min[2], item[0].index))
    for tier, bounds in ordered:
        tier_boxes = _tier_slabs(trajectory, tier, bounds, tier_geometry, obstacles, placed)
        if not tier_boxes:
            # Folded (Z-shaped) courses overlap tier footprints in XY; when a
            # tier has no free slab its falls are caught by a lower tier's
            # catcher or by the whole-map safety trigger instead of failing.
            continue
        provisional[tier.index] = (tier_boxes, _tier_checkpoint(trajectory, tier))

    # Destinations are resolved last so they can dodge every emitted trigger.
    trigger_boxes: list[Aabb] = [
        Aabb.from_center_size(box.center, box.size)
        for boxes, _ in provisional.values()
        for box in boxes
    ]
    trigger_boxes.extend(_platform_trigger_boxes(trajectory))
    return _resolve_volumes(trajectory, provisional, trigger_boxes)
