"""Geometry helpers: player box, corridor sweep, obstacle lists."""

from __future__ import annotations

from typing import List, Mapping, Sequence, Set, Tuple

from ..aabb import Aabb, Vec2, Vec3, overlap
from ..ballistics import (
    CORRIDOR_SAMPLES,
    JUMP_VZ,
    PLAYER_SIZE,
    SV_GRAVITY,
    flight_time,
)
from ..trajectory import (
    Trajectory,
    ray_exit,
)

# --- helpers ----------------------------------------------------------------
from .constants import _EPS


def _support(size: Vec3, direction: Vec2) -> float:
    """Half-extent of a box of ``size`` projected onto the unit ``direction``."""
    return abs(direction[0]) * size[0] / 2.0 + abs(direction[1]) * size[1] / 2.0


def _player_box(point: Vec3) -> Aabb:
    """Player AABB with its feet at ``point`` (32x32 footprint, 72 u tall)."""
    half_x = PLAYER_SIZE[0] / 2.0
    half_y = PLAYER_SIZE[1] / 2.0
    return Aabb(
        (point[0] - half_x, point[1] - half_y, point[2]),
        (point[0] + half_x, point[1] + half_y, point[2] + PLAYER_SIZE[2]),
    )


def _corridor_points(
    takeoff: Vec3,
    direction: Vec2,
    gap: float,
    delta_z: float,
    samples: int = CORRIDOR_SAMPLES,
) -> Tuple[Vec3, ...]:
    """``samples`` points of the hop parabola, both endpoints included.

    The horizontal axis advances linearly from the takeoff edge to the landing
    edge (``gap`` units) while the vertical axis follows
    ``z0 + vz * t - 0.5 * g * t^2`` over the same fraction of the flight time,
    so the last sample sits exactly on the landing platform top.
    """
    t = flight_time(delta_z)
    if t is None or samples < 2:
        return ()
    points: List[Vec3] = []
    for step in range(samples):
        fraction = step / (samples - 1)
        elapsed = t * fraction
        points.append(
            (
                takeoff[0] + direction[0] * gap * fraction,
                takeoff[1] + direction[1] * gap * fraction,
                takeoff[2] + JUMP_VZ * elapsed - 0.5 * SV_GRAVITY * elapsed * elapsed,
            )
        )
    return tuple(points)


def _corridor_hit(
    takeoff: Vec3,
    direction: Vec2,
    gap: float,
    delta_z: float,
    platform_boxes: Sequence[Aabb],
    extra_boxes: Sequence[Tuple[str, Aabb]],
    ignore: Sequence[int] = (),
) -> Tuple[int, str, Aabb] | None:
    """First ``(sample_index, label, box)`` the swept player AABB hits, or ``None``."""
    ignored = set(ignore)
    for sample_index, point in enumerate(_corridor_points(takeoff, direction, gap, delta_z)):
        player = _player_box(point)
        for index, box in enumerate(platform_boxes):
            if index in ignored:
                continue
            if overlap(player, box):
                return sample_index, f"platform {index}", box
        for label, box in extra_boxes:
            if overlap(player, box):
                return sample_index, label, box
    return None


def _extra_obstacles(trajectory: Trajectory) -> Tuple[Tuple[str, Aabb], ...]:
    """Non-platform solids of the flight corridor: surf ramps and architecture."""
    items: List[Tuple[str, Aabb]] = [
        ("ramp", ramp.aabb) for _, ramp in trajectory.ramps
    ]
    try:
        from bhop_gen.layouts import architecture_boxes

        boxes = architecture_boxes(trajectory)
    except Exception:  # noqa: BLE001 - diagnostics must not crash on a layout quirk
        boxes = ()
    for position, box in enumerate(boxes):
        label = "base_slab" if position == 0 else "column"
        items.append((label, Aabb.from_center_size(box.center, box.size)))
    return tuple(items)


def _push_segments(trajectory: Trajectory) -> Set[int]:
    """Segment indices driven by a vertical ``trigger_push`` ascent."""
    segments: Set[int] = set()
    for ascent in trajectory.ascents:
        if ascent.kind == "push":
            segments.update(range(ascent.entry_segment, ascent.receiving_segment + 1))
    return segments


def _reachable(edges: Mapping[int, Set[int]], start: int) -> Set[int]:
    """Nodes reachable from ``start`` in the directed route graph."""
    seen = {start}
    stack = [start]
    while stack:
        node = stack.pop()
        for nxt in edges.get(node, ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def _takeoff(platform, direction: Vec2) -> Vec3:
    """Platform-top point at the edge the player leaves along ``direction``."""
    distance = ray_exit((platform.size[0] / 2.0, platform.size[1] / 2.0), direction)
    return (
        platform.center[0] + direction[0] * distance,
        platform.center[1] + direction[1] * distance,
        platform.center[2],
    )


def _box_aabb(box) -> Aabb:
    """AABB of a duck-typed ``Box`` (``center`` / ``size``)."""
    return Aabb.from_center_size(box.center, box.size)


def _box_top(box) -> float:
    return box.center[2] + box.size[2] / 2.0


def _volume_boxes(volume) -> Tuple[object, ...]:
    """Trigger boxes of a teleport volume: ``boxes`` when present, else ``box``."""
    boxes = getattr(volume, "boxes", None)
    if boxes is not None:
        return tuple(boxes)
    box = getattr(volume, "box", None)
    return (box,) if box is not None else ()


def _xy_overlap(a: Aabb, b: Aabb) -> bool:
    """Strict overlap of the XY projections of two AABBs."""
    return (
        a.min[0] < b.max[0] - _EPS
        and b.min[0] < a.max[0] - _EPS
        and a.min[1] < b.max[1] - _EPS
        and b.min[1] < a.max[1] - _EPS
    )


def _owned_platforms(
    trajectory: Trajectory,
    tier_index: int,
    tier_platforms: Mapping[int, Tuple[int, ...]],
) -> Tuple[int, ...]:
    """Platform indices owned by ``tier_index`` (all platforms for an untiered map)."""
    owned = tier_platforms.get(tier_index)
    if owned is not None:
        return tuple(owned)
    if not trajectory.tiers and tier_index == 0:
        return tuple(range(len(trajectory.platforms)))
    return ()
