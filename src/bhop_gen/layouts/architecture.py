"""Architectural solids and the safety net: the base slab under the whole map,
centred support columns, and the whole-map safety ``trigger_teleport``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

from bhop_gen.geometry.aabb import Aabb, min_clearance, overlap
from bhop_gen.geometry.mesh import Box
from bhop_gen.geometry.reachability import PUSH_EXIT_CLEARANCE_Z
from bhop_gen.geometry.trajectory import Trajectory, unit_direction

from .push import push_trigger_spec
from .rooms import ROOM_SUPPORT_MARGIN, room_outer_aabb
from .teleports import TeleportVolume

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


def _slab_footprint(trajectory: Trajectory) -> Aabb:
    """XY rectangle under the whole map: playable bounds expanded by
    ``BASE_SLAB_MARGIN`` plus every finish/secret room's outer footprint
    expanded by ``ROOM_SUPPORT_MARGIN``."""
    # Late-bound on purpose: tests monkeypatch ``bhop_gen.layouts.<name>``.
    from bhop_gen import layouts  # noqa: PLC0415

    footprint = trajectory.bounds.expanded(BASE_SLAB_MARGIN)
    for room in layouts._map_rooms(trajectory):
        footprint = footprint.union(room_outer_aabb(room).expanded(ROOM_SUPPORT_MARGIN))
    return footprint


def base_slab(
    trajectory: Trajectory,
    volumes: Tuple[TeleportVolume, ...] | None = None,
) -> Box | None:
    """Wide base slab under the whole map, hiding the black skybox bottom.

    XY is :func:`_slab_footprint`; without rooms this is exactly the
    bounds-expanded rectangle centred on the bounds.  The top sits
    ``BASE_SLAB_SLAB_CLEARANCE`` below the lowest per-tier ``trigger_teleport``
    slab bottom (Bug 1-2: no fall volume may reach the slab) and the slab is
    ``BASE_SLAB_THICKNESS`` thick.
    """
    # Late-bound on purpose: tests monkeypatch ``bhop_gen.layouts.<name>``.
    from bhop_gen import layouts  # noqa: PLC0415

    if not trajectory.platforms:
        return None
    if volumes is None:
        volumes = layouts.teleport_volumes(trajectory)
    if volumes:
        lowest_slab_bottom = min(
            volume.box.center[2] - volume.box.size[2] / 2.0 for volume in volumes
        )
    else:
        lowest_slab_bottom = trajectory.bounds.min[2]
    # The slab must sit under every solid (not just the lowest catcher): when the
    # tier owning the lowest platforms got no free catcher its top is far above
    # them, so clamp the top below the trajectory bounds as well.
    top = min(lowest_slab_bottom, trajectory.bounds.min[2]) - BASE_SLAB_SLAB_CLEARANCE
    footprint = _slab_footprint(trajectory)
    center_x, center_y, _ = footprint.center
    return Box(
        center=(center_x, center_y, top - BASE_SLAB_THICKNESS / 2.0),
        size=(footprint.size[0], footprint.size[1], BASE_SLAB_THICKNESS),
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


def _push_ascent_exit_blocked(column: Aabb, trajectory: Trajectory) -> bool:
    """True when ``column`` pierces a push exit prism or the arc of its launch."""
    from bhop_gen.geometry.ballistics import push_arc_hit  # noqa: PLC0415 - lazy

    entry = ("column", column)
    for ascent in trajectory.ascents:
        if ascent.kind != "push" or ascent.shaft_aabb is None:
            continue
        if not (0 <= ascent.receiving_segment < len(trajectory.segments)):
            continue
        segment = trajectory.segments[ascent.receiving_segment]
        if not (0 <= segment.end < len(trajectory.platforms)):
            continue
        receiver = trajectory.platforms[segment.end]
        shaft = ascent.shaft_aabb
        low_z = shaft.max[2]
        high_z = max(receiver.center[2] + PUSH_EXIT_CLEARANCE_Z, low_z)
        prism = Aabb(
            (shaft.min[0], shaft.min[1], low_z),
            (shaft.max[0], shaft.max[1], high_z),
        )
        if overlap(column, prism):
            return True
        try:
            solution = push_trigger_spec(trajectory, ascent).solution
        except Exception:  # noqa: BLE001 - a malformed push is checked by the validator
            solution = None
        if solution is not None and push_arc_hit(solution, [entry]) is not None:
            return True
    return False


def _hop_corridor_blocked(column: Aabb, trajectory: Trajectory) -> bool:
    """True when the validator's corridor sweep of any ordinary hop hits ``column``."""
    from bhop_gen.geometry import reachability as _reach  # noqa: PLC0415 - lazy

    entry = ("column", column)
    platforms = trajectory.platforms
    for segment in trajectory.segments:
        if segment.is_ramp or segment.is_ascent:
            continue
        if not (0 <= segment.start < len(platforms) and 0 <= segment.end < len(platforms)):
            continue
        departure = platforms[segment.start]
        direction = unit_direction(departure.heading)
        delta_z = departure.center[2] - platforms[segment.end].center[2]
        takeoff = _reach._takeoff(departure, direction)
        if _reach._corridor_hit(takeoff, direction, segment.gap, delta_z, (), (entry,)) is not None:
            return True
    return False


def _secret_corridor_blocked(column: Aabb, trajectory: Trajectory) -> bool:
    """True when the validator's corridor sweep from a platform to its secret hits ``column``."""
    from bhop_gen.geometry import reachability as _reach  # noqa: PLC0415 - lazy

    entry = ("column", column)
    for secret in trajectory.secrets:
        source_index = secret.segment_index
        if not (0 <= source_index < len(trajectory.platforms)):
            continue
        source = trajectory.platforms[source_index]
        direction = unit_direction(source.heading)
        perpendicular = (-direction[1], direction[0])
        offset = (
            secret.box.center[0] - source.center[0],
            secret.box.center[1] - source.center[1],
        )
        along = offset[0] * perpendicular[0] + offset[1] * perpendicular[1]
        lateral = (
            perpendicular if along >= 0.0 else (-perpendicular[0], -perpendicular[1])
        )
        gap = (
            abs(along)
            - _reach._support(source.size, lateral)
            - _reach._support(secret.box.size, lateral)
        )
        delta_z = source.center[2] - secret.box.max[2]
        takeoff = _reach._takeoff(source, lateral)
        if _reach._corridor_hit(takeoff, lateral, gap, delta_z, (), (entry,)) is not None:
            return True
    return False


def _pair_corridor_blocked(column: Aabb, trajectory: Trajectory) -> bool:
    """True when ``column`` sits closer than ``params.clearance`` to a ramp pair
    crossover corridor (the validator's own ``ramp_pair_crossover`` test)."""
    clearance = trajectory.params.clearance
    entry_speed = trajectory.params.ramp_entry_speed
    return any(
        min_clearance(pair.corridor_aabb(entry_speed, launch), (column,)) < clearance
        for _, pair in trajectory.ramp_pairs
        for launch in ("mid", "late")
    )


def _chute_corridor_blocked(column: Aabb, trajectory: Trajectory) -> bool:
    """True when ``column`` sits inside a chute entry corridor (the validator's
    own ``chute_corridor_blocked`` test)."""
    from bhop_gen.geometry.reachability.check_chutes import (  # noqa: PLC0415 - lazy
        _entry_corridor,
    )

    platforms = trajectory.platforms
    for index, chute in trajectory.chutes:
        start = trajectory.segments[index].start
        if not 0 <= start < len(platforms):
            continue
        if overlap(_entry_corridor(chute, platforms[start].center[2]), column):
            return True
    return False


def _column_blocks_route(column: Aabb, trajectory: Trajectory) -> bool:
    """True when a support column obstructs a hop corridor or a push exit.

    Reuses the validator's own corridor sweep (:mod:`bhop_gen.geometry.reachability`)
    so a column is rejected exactly when the validator would flag the hop running
    through it (``corridor_blocked`` / ``push_corridor_blocked`` / the secret
    ``secret_corridor_blocked`` / ``chute_corridor_blocked``), when it stands inside a push exit prism
    (``push_exit_blocked``) or when it violates the ramp-pair crossover
    (``ramp_pair_crossover``).  Columns are decorative solids, so one that would
    block a route is simply not emitted.
    """
    return (
        _push_ascent_exit_blocked(column, trajectory)
        or _hop_corridor_blocked(column, trajectory)
        or _secret_corridor_blocked(column, trajectory)
        or _pair_corridor_blocked(column, trajectory)
        or _chute_corridor_blocked(column, trajectory)
    )


def support_columns(
    trajectory: Trajectory, base_top: float
) -> Tuple[Tuple[int, Box], ...]:
    """``(platform_index, column box)`` for platform 0 and every checkpoint.

    Ramps, push shafts and every other platform are obstacles; the owning
    platform is excluded so the column starts at its underside.
    """
    platforms = [platform.aabb for platform in trajectory.platforms]
    other_solids: list[Aabb] = [ramp.aabb for _, ramp in trajectory.ramp_solids]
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
        if column is not None and not _column_blocks_route(
            Aabb.from_box(column), trajectory
        ):
            columns.append((index, column))
    return tuple(columns)


def architecture_boxes(trajectory: Trajectory) -> Tuple[Box, ...]:
    """Base slab plus support columns, in emission order (base slab first).

    Shared by :func:`trajectory_map` and the tests so the document always
    carries exactly these architectural solids.
    """
    # Late-bound on purpose: tests monkeypatch ``bhop_gen.layouts.<name>``.
    from bhop_gen import layouts  # noqa: PLC0415

    volumes = layouts.teleport_volumes(trajectory)
    base = base_slab(trajectory, volumes)
    if base is None:
        return ()
    base_top = base.center[2] + base.size[2] / 2.0
    return (base,) + tuple(column for _, column in support_columns(trajectory, base_top))


#: Gap between the safety trigger top and the lowest per-tier catcher slab.
SAFETY_TRIGGER_GAP: float = 32.0


#: Minimum thickness of the whole-map safety trigger.
SAFETY_TRIGGER_MIN_THICKNESS: float = 16.0


@dataclass(frozen=True)
class SafetyTrigger:
    """Whole-map ``trigger_teleport`` under every fall (Bug 1-2).

    One brush spans the base slab footprint (:func:`_slab_footprint`: playable
    bounds expanded by ``BASE_SLAB_MARGIN`` plus the finish/secret rooms) from
    the slab top up to
    ``SAFETY_TRIGGER_GAP`` below the lowest per-tier catcher slab, so any fall
    that misses a tier catcher is still teleported to ``targetname`` (the tier
    0 destination) instead of landing on the base slab.  Room support posts
    pierce it (an invisible volume, as with columns) and are kept.
    """

    box: Box
    targetname: str
    checkpoint_platform: int


def safety_trigger(
    trajectory: Trajectory,
    volumes: Tuple[TeleportVolume, ...] | None = None,
) -> SafetyTrigger | None:
    """Safety ``trigger_teleport`` under the whole map, or ``None`` when impossible."""
    # Late-bound on purpose: tests monkeypatch ``bhop_gen.layouts.<name>``.
    from bhop_gen import layouts  # noqa: PLC0415

    if not trajectory.platforms:
        return None
    if volumes is None:
        volumes = layouts.teleport_volumes(trajectory)
    if not volumes:
        return None
    base = base_slab(trajectory, volumes)
    if base is None:
        return None
    base_top = base.center[2] + base.size[2] / 2.0
    # The safety net must sit below every platform top: when the lowest tier got
    # no free catcher the lowest catcher slab can be *above* the deepest
    # platforms, so falls from them would start below a catcher top set from the
    # slabs alone.  Taking the lower of the two keeps every fall caught.
    lowest_platform_top = min(platform.center[2] for platform in trajectory.platforms)
    top = (
        min(
            min(volume.box.center[2] - volume.box.size[2] / 2.0 for volume in volumes),
            lowest_platform_top,
        )
        - SAFETY_TRIGGER_GAP
    )
    if top - base_top < SAFETY_TRIGGER_MIN_THICKNESS:
        return None
    first = min(volumes, key=lambda volume: volume.tier_index)
    # Footprint: the whole base slab, so the strip beside the rooms is covered.
    footprint = Aabb.from_box(base)
    return SafetyTrigger(
        box=Box(
            center=(footprint.center[0], footprint.center[1], (base_top + top) / 2.0),
            size=(footprint.size[0], footprint.size[1], top - base_top),
        ),
        targetname=first.targetname,
        checkpoint_platform=first.checkpoint_platform,
    )
