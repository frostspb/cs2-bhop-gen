"""Ready-made map layouts built on top of :mod:`bhop_gen.kv3.schema`.

The submodules own the pieces (:mod:`push`, :mod:`teleports`, :mod:`geom`,
:mod:`architecture`, :mod:`rooms`, :mod:`linear`); the package re-exports every layout
symbol, so ``bhop_gen.layouts.<name>`` stays the single import path and
the single monkeypatch target for tests.
"""

from __future__ import annotations

from typing import Tuple

from bhop_gen.geometry.aabb import Aabb
from bhop_gen.geometry.ballistics import PUSH_ENGINE_SCALE
from bhop_gen.geometry.mesh import Box, fmt_float
from bhop_gen.geometry.trajectory import Trajectory, spawn_grid_offsets
from bhop_gen.kv3.schema import TRIGGER_PUSH_SPAWNFLAGS_ONCE_ONLY, MapDocument
from bhop_gen.themes import DEFAULT_TIME, ThemePreset, TimePreset

from .architecture import (
    BASE_SLAB_MARGIN,
    BASE_SLAB_SLAB_CLEARANCE,
    BASE_SLAB_THICKNESS,
    COLUMN_MIN_HEIGHT,
    COLUMN_MIN_SIZE,
    COLUMN_SIZE_SCALE,
    SAFETY_TRIGGER_GAP,
    SAFETY_TRIGGER_MIN_THICKNESS,
    SafetyTrigger,
    architecture_boxes,
    base_slab,
    column_at,
    safety_trigger,
    support_columns,
)
from .architecture import _column_blocks_route as _column_blocks_route
from .architecture import _hop_corridor_blocked as _hop_corridor_blocked
from .architecture import _push_ascent_exit_blocked as _push_ascent_exit_blocked
from .architecture import _secret_corridor_blocked as _secret_corridor_blocked
from .beacons import beacon_pieces
from .chutes import emit_chutes
from .decor import (
    DECOR_GLOW,
    DECOR_GLOW_ACCENT,
    DECOR_GLOW_BEAM,
    DECOR_STRUCTURE,
    DecorPiece,
    curb_pieces,
    decor_pieces,
    truss_pieces,
)
from .geom import _EPS as _EPS
from .geom import (
    DESTINATION_EDGE_INSET,
    DESTINATION_HEIGHT,
    TELEPORT_SPLIT_MIN,
)
from .geom import _clipped_grid as _clipped_grid
from .geom import _free_cells as _free_cells
from .geom import _merge_stacked as _merge_stacked
from .geom import _nudge_destination as _nudge_destination
from .geom import _Rect as _Rect
from .geom import _row_strips as _row_strips
from .geom import _split_xy_rectangles as _split_xy_rectangles
from .linear import (
    ALT_PLATFORM_EVERY,
    ALT_PLATFORM_OFFSET,
    SPAWN_HEIGHT,
    linear_map,
)
from .linear import _apply_light as _apply_light
from .linear import _coerce_theme as _coerce_theme
from .linear import _coerce_time as _coerce_time
from .linear import _platform_material as _platform_material
from .ornaments import emit_decor, emit_skyline
from .push import (
    PUSH_HEIGHT_MARGIN,
    PUSH_PAD_MARGIN,
    PUSH_PAD_THICKNESS,
    PUSH_SPEED_MAX,
    PUSH_SPEED_MIN,
    PUSH_TRIGGER_HEIGHT,
    PUSHDIR_UP,
    PushTriggerSpec,
    push_pad_boxes,
    push_solution_for,
    push_trigger_box,
    push_trigger_spec,
)
from .rooms import (
    ROOM_BACK_TRIGGER_SIZE,
    ROOM_CLEARANCE,
    ROOM_FLOOR,
    ROOM_GAP,
    ROOM_MATERIAL,
    ROOM_POST_INSET,
    ROOM_POST_SIZE,
    ROOM_SIZE,
    ROOM_SUPPORT_MARGIN,
    ROOM_WALL,
    FinishZone,
    Room,
    SecretZone,
    finish_zone,
    room_boxes,
    room_outer_aabb,
    room_supports,
    secret_zones,
    zone_boxes,
)
from .rooms import _map_rooms as _map_rooms
from .rooms import _room as _room
from .rooms import _room_row_origin as _room_row_origin
from .rooms import _room_row_step as _room_row_step
from .skyline import (
    SKYLINE_ATTEMPTS,
    SKYLINE_COUNT_MAX,
    SKYLINE_COUNT_MIN,
    SKYLINE_FOOTPRINT_MAX,
    SKYLINE_FOOTPRINT_MIN,
    SKYLINE_HEIGHT_MAX,
    SKYLINE_HEIGHT_MIN,
    SKYLINE_MARGIN,
    SKYLINE_PERIMETER_PER_TOWER,
    SKYLINE_RING_WIDTH,
    SKYLINE_SEED_NAMESPACE,
    SKYLINE_SPACING,
    SKYLINE_TAPER_MAX,
    SKYLINE_TAPER_MIN,
    SKYLINE_TIERS_MAX,
    SKYLINE_VARIANT_COUNT,
    route_box,
    skyline_boxes,
)
from .teleports import (
    FINISH_TRIGGER_SIZE,
    TELEPORT_HIGH_Z,
    TELEPORT_LOW_Z,
    TELEPORT_MARGIN,
    TELEPORT_SLAB_STEP,
    TELEPORT_SLAB_THICKNESSES,
    TEMPLATE_DESTINATION_HEIGHT,
    TeleportVolume,
    teleport_volumes,
)
from .teleports import _finish_trigger_box as _finish_trigger_box
from .teleports import _free_slab as _free_slab
from .teleports import _platform_trigger_boxes as _platform_trigger_boxes
from .teleports import _resolve_volumes as _resolve_volumes
from .teleports import _tier_bounds as _tier_bounds
from .teleports import _tier_checkpoint as _tier_checkpoint
from .teleports import _tier_rectangles as _tier_rectangles
from .teleports import _tier_slabs as _tier_slabs
from .teleports import _volume_tiers as _volume_tiers

__all__ = [
    "ALT_PLATFORM_EVERY",
    "ALT_PLATFORM_OFFSET",
    "architecture_boxes",
    "base_slab",
    "BASE_SLAB_MARGIN",
    "BASE_SLAB_SLAB_CLEARANCE",
    "BASE_SLAB_THICKNESS",
    "column_at",
    "COLUMN_MIN_HEIGHT",
    "COLUMN_MIN_SIZE",
    "COLUMN_SIZE_SCALE",
    "DESTINATION_EDGE_INSET",
    "DESTINATION_HEIGHT",
    "FINISH_TRIGGER_SIZE",
    "finish_zone",
    "FinishZone",
    "linear_map",
    "PUSH_ENGINE_SCALE",
    "PUSH_HEIGHT_MARGIN",
    "push_pad_boxes",
    "PUSH_PAD_MARGIN",
    "PUSH_PAD_THICKNESS",
    "push_solution_for",
    "PUSH_SPEED_MAX",
    "PUSH_SPEED_MIN",
    "push_trigger_box",
    "PUSH_TRIGGER_HEIGHT",
    "push_trigger_spec",
    "PUSHDIR_UP",
    "PushTriggerSpec",
    "Room",
    "ROOM_BACK_TRIGGER_SIZE",
    "room_boxes",
    "ROOM_CLEARANCE",
    "ROOM_FLOOR",
    "ROOM_GAP",
    "ROOM_MATERIAL",
    "room_outer_aabb",
    "ROOM_POST_INSET",
    "ROOM_POST_SIZE",
    "ROOM_SIZE",
    "ROOM_SUPPORT_MARGIN",
    "room_supports",
    "ROOM_WALL",
    "safety_trigger",
    "SAFETY_TRIGGER_GAP",
    "SAFETY_TRIGGER_MIN_THICKNESS",
    "SafetyTrigger",
    "secret_zones",
    "SecretZone",
    "SPAWN_HEIGHT",
    "support_columns",
    "TELEPORT_HIGH_Z",
    "TELEPORT_LOW_Z",
    "TELEPORT_MARGIN",
    "TELEPORT_SLAB_STEP",
    "TELEPORT_SLAB_THICKNESSES",
    "TELEPORT_SPLIT_MIN",
    "teleport_volumes",
    "TeleportVolume",
    "TEMPLATE_DESTINATION_HEIGHT",
    "zone_boxes",
    "beacon_pieces",
    "curb_pieces",
    "DECOR_GLOW",
    "DECOR_GLOW_ACCENT",
    "DECOR_GLOW_BEAM",
    "DECOR_STRUCTURE",
    "DecorPiece",
    "decor_pieces",
    "emit_decor",
    "emit_skyline",
    "route_box",
    "SKYLINE_ATTEMPTS",
    "SKYLINE_COUNT_MAX",
    "SKYLINE_COUNT_MIN",
    "SKYLINE_FOOTPRINT_MAX",
    "SKYLINE_FOOTPRINT_MIN",
    "SKYLINE_HEIGHT_MAX",
    "SKYLINE_HEIGHT_MIN",
    "SKYLINE_MARGIN",
    "SKYLINE_PERIMETER_PER_TOWER",
    "SKYLINE_RING_WIDTH",
    "SKYLINE_SEED_NAMESPACE",
    "SKYLINE_SPACING",
    "SKYLINE_TAPER_MAX",
    "SKYLINE_TAPER_MIN",
    "SKYLINE_TIERS_MAX",
    "SKYLINE_VARIANT_COUNT",
    "skyline_boxes",
    "truss_pieces",
]


def _angles_string(heading: float) -> str:
    """``"pitch yaw roll"`` qangle facing ``heading`` (degrees, 0 = +X)."""
    return f"0 {fmt_float(heading)} 0"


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


def _emit_teleports(
    document: MapDocument, trajectory: Trajectory, volumes: Tuple[TeleportVolume, ...]
) -> None:
    """Per-tier fall catchers with their destinations, then the whole-map safety net."""
    for volume in volumes:
        document.teleport_destination(
            volume.destination, volume.targetname, _angles_string(volume.heading)
        )
        for box in volume.boxes:
            document.trigger_teleport(box, volume.targetname)
    safety = safety_trigger(trajectory, volumes)
    if safety is not None:
        document.trigger_teleport(safety.box, safety.targetname)


def _emit_pushes(document: MapDocument, trajectory: Trajectory) -> None:
    """One thin ``trigger_push`` zone per push ascent."""
    for ascent in trajectory.ascents:
        if ascent.kind == "push" and ascent.shaft_aabb is not None:
            spec = push_trigger_spec(trajectory, ascent)
            document.trigger_push(
                push_trigger_box(trajectory, ascent),
                spec.direction,
                spec.speed,
                spawnflags=TRIGGER_PUSH_SPAWNFLAGS_ONCE_ONLY,
                triggeronstarttouch=True,
            )


def _emit_room(
    document: MapDocument,
    room: Room,
    destination: Tuple[float, float, float],
    destination_targetname: str,
    destination_heading: float,
    trigger: Box,
    material: str | None,
) -> None:
    """Room brushes, its destination, the warp into it and the warp back out."""
    for box in room_boxes(room):
        document.platform(box, material)
    document.teleport_destination(
        destination, destination_targetname, _angles_string(destination_heading)
    )
    document.trigger_teleport(trigger, destination_targetname)
    document.teleport_destination(
        room.back_destination, room.back_target, _angles_string(room.back_heading)
    )
    document.trigger_teleport(room.back_trigger, room.back_target)


def _emit_zones(
    document: MapDocument, trajectory: Trajectory, preset: ThemePreset
) -> None:
    """Finish room, every secret room and their support posts."""
    finish = finish_zone(trajectory)
    if finish is not None:
        _emit_room(
            document,
            finish.room,
            finish.destination,
            finish.destination_targetname,
            finish.destination_heading,
            finish.trigger,
            preset.room,
        )
    for zone in secret_zones(trajectory):
        _emit_room(
            document,
            zone.room,
            zone.destination,
            zone.destination_targetname,
            zone.destination_heading,
            zone.trigger,
            preset.room,
        )


def _emit_room_supports(
    document: MapDocument, trajectory: Trajectory, preset: ThemePreset, base_top: float
) -> None:
    """Room support posts: they stand on the base slab and reuse the room material."""
    for box in room_supports(trajectory, base_top):
        document.platform(box, preset.room)


def trajectory_map(
    trajectory: Trajectory,
    theme: ThemePreset | str | None = None,
    time: TimePreset | str = DEFAULT_TIME,
    seed: int = 0,
    cvars: bool = True,
) -> MapDocument:
    """Map for ``trajectory``: platforms, ramps, support structures, spawns, per-tier teleports and pushes.

    ``seed`` only selects the base-slab material variant (``theme.ground``); the
    geometry never depends on it.  ``cvars`` attaches the bhop cvar chain.
    """
    if not trajectory.platforms:
        raise ValueError("trajectory must contain at least one platform")

    preset = _coerce_theme(theme)
    checkpoints = set(trajectory.checkpoints)
    finish_index = trajectory.finish_platform

    document = MapDocument.from_template()
    document.clear_world()

    for index, platform in enumerate(trajectory.platforms):
        cx, cy, top_z = platform.center
        size_x, size_y, size_z = platform.size
        document.platform(
            Box(center=(cx, cy, top_z - size_z / 2), size=(size_x, size_y, size_z)),
            _platform_material(index, preset, checkpoints, finish_index),
        )
    for _, ramp in trajectory.ramps:
        document.ramp(ramp, preset.ramp)
    for _, pair in trajectory.ramp_pairs:
        for wedge in pair.ramps:
            document.ramp(wedge, preset.ramp)
    emit_chutes(document, trajectory, preset)

    volumes = teleport_volumes(trajectory)
    architecture = architecture_boxes(trajectory)
    # The base slab is architecture[0] (emission order, see ``architecture_boxes``).
    if architecture:
        document.platform(architecture[0], preset.ground_material(seed))
    for box in architecture[1:]:
        document.platform(box, preset.base_alt)
    base_top = architecture[0].center[2] + architecture[0].size[2] / 2.0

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
    _apply_light(
        document,
        preset,
        (center_x, center_y, bounds.max[2] + 256.0),
        (center_x, center_y, bounds.max[2]),
        time,
    )

    _emit_teleports(document, trajectory, volumes)
    _emit_pushes(document, trajectory)
    _emit_zones(document, trajectory, preset)
    _emit_room_supports(document, trajectory, preset, base_top)
    emit_decor(document, trajectory, preset, base_top)
    emit_skyline(
        document, trajectory, architecture[0] if architecture else None, seed, preset
    )

    for box in push_pad_boxes(trajectory):
        document.platform(box, preset.push)

    if cvars:
        document.multiplayer_cvars()
    return document
    return document
