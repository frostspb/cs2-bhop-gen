"""Ready-made map layouts built on top of :mod:`bhop_gen.kv3.schema`."""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil, sqrt
from typing import Tuple

from bhop_gen.geometry.aabb import Aabb, overlap
from bhop_gen.geometry.ballistics import (
    PUSH_APEX_EXTRA,
    PUSH_REACH_MARGIN,
    PUSH_ENGINE_SCALE,
    PushSolution,
    emitted_push_speed,
    push_solution,
    solve_push,
)
from bhop_gen.geometry.mesh import Box, fmt_float
from bhop_gen.geometry.ramps import GRAVITY
from bhop_gen.geometry.reachability import (
    PUSH_EXIT_CLEARANCE_Z,
    TELEPORT_TOP_CLEARANCE_MIN,
    WORLD_SAFE_LIMIT,
)
from bhop_gen.geometry.trajectory import (
    ASCENT_RECEIVER_MARGIN,
    Ascent,
    Tier,
    Trajectory,
    spawn_grid_offsets,
    unit_direction,
)
from bhop_gen.kv3.schema import MapDocument
from bhop_gen.themes import (
    DEFAULT_THEME,
    DEFAULT_TIME,
    ThemePreset,
    TimePreset,
    get_theme,
    get_time,
)

SPAWN_HEIGHT: float = 0.4147644043  # player origin above the platform top
#: Teleport destinations sit this far above their floor (16..32 u is the
#: validator's accepted band; 32 is the top of it).
DESTINATION_HEIGHT: float = 32.0
#: Offset of the destination in the unmodified Hammer template (documentation
#: only: the generator now uses :data:`DESTINATION_HEIGHT`).
TEMPLATE_DESTINATION_HEIGHT: float = 0.0000305176
TELEPORT_MARGIN: float = 1024.0
TELEPORT_LOW_Z: float = -1024.0
TELEPORT_HIGH_Z: float = -64.0

#: ``trigger_push`` launch margin above the required ascent height (Stage 3.2b).
PUSH_HEIGHT_MARGIN: float = 64.0
PUSH_SPEED_MIN: int = 1
PUSH_SPEED_MAX: int = 2048

#: Source pitch/yaw/roll for a straight-up launch: positive pitch looks down
#: in Source QAngle, so straight up is pitch -90.
PUSHDIR_UP: Tuple[float, float, float] = (-90.0, 0.0, 0.0)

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

#: Padding the base slab keeps around every room's outer footprint, so a room
#: support block always stands inset on the slab instead of on its edge.
ROOM_SUPPORT_MARGIN: float = 256.0
#: Room support posts: four square corner posts per room, inset from the room's
#: outer footprint and running from the floor underside down to the base slab.
ROOM_POST_SIZE: float = 96.0
ROOM_POST_INSET: float = 32.0

#: Legacy room material override; Stage 3.5 themes supply ``theme.room``.
ROOM_MATERIAL: str | None = None

#: Every Nth ordinary platform uses the theme's ``base_alt`` material so the
#: base look is not uniform (seed-stable, purely a function of the index).
ALT_PLATFORM_EVERY: int = 3
ALT_PLATFORM_OFFSET: int = 2

#: Push pad (Stage 3.5): an 8 u plate on the entry platform top under each
#: ``trigger_push`` shaft, footprint = shaft XY expanded by 32 u on each side.
PUSH_PAD_THICKNESS: float = 8.0
PUSH_PAD_MARGIN: float = 32.0

#: ``trigger_push`` volume (calibrated in CS2): a thin zone sitting on the push
#: pad under the shaft footprint instead of the whole analytic shaft.  The shaft
#: AABB itself stays untouched: the validator checks the analytic arc with it.
PUSH_TRIGGER_HEIGHT: float = 24.0


def _coerce_theme(theme: ThemePreset | str | None) -> ThemePreset:
    if isinstance(theme, ThemePreset):
        return theme
    if theme is None:
        return get_theme(DEFAULT_THEME)
    return get_theme(theme)


def _platform_material(
    index: int,
    theme: ThemePreset,
    checkpoints: set[int],
    finish_platform: int | None,
) -> str:
    """Role material for trajectory platform ``index`` (finish > checkpoint > base)."""
    if finish_platform is not None and index == finish_platform:
        return theme.finish
    if index in checkpoints:
        return theme.checkpoint
    if index % ALT_PLATFORM_EVERY == ALT_PLATFORM_OFFSET:
        return theme.base_alt
    return theme.base


def _coerce_time(time: TimePreset | str) -> TimePreset:
    if isinstance(time, TimePreset):
        return time
    return get_time(time)


def _apply_light(
    document: MapDocument,
    theme: ThemePreset,
    sun_origin: Tuple[float, float, float],
    sky_origin: Tuple[float, float, float],
    time: TimePreset | str = DEFAULT_TIME,
) -> None:
    """Sun and sky entities for ``time`` (day = theme values, night = preset overrides)."""
    preset = _coerce_time(time)
    document.sun(
        sun_origin,
        "45 45 0",
        color=preset.color if preset.color is not None else theme.light.color,
        brightness=preset.brightness if preset.brightness is not None else theme.light.brightness,
        skyintensity=(
            preset.skyintensity if preset.skyintensity is not None else theme.light.skyintensity
        ),
        skycolor=preset.skycolor,
        skytexture=preset.sky_targetname,
        skytexturescale=preset.skytexturescale,
    )
    document.sky(
        sky_origin,
        preset.skyname if preset.skyname is not None else theme.skyname,
        targetname=preset.sky_targetname,
        tint_color=preset.tint_color,
        brightnessscale=preset.brightnessscale,
    )


def linear_map(
    count: int = 5,
    size: tuple[float, float, float] = (512, 512, 64),
    gap: float = 128.0,
    theme: ThemePreset | str | None = None,
    time: TimePreset | str = DEFAULT_TIME,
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

    preset = _coerce_theme(theme)
    document = MapDocument.from_template()
    document.clear_world()

    stride = size_x + float(gap)
    for index in range(count):
        material = (
            preset.base_alt
            if index % ALT_PLATFORM_EVERY == ALT_PLATFORM_OFFSET
            else preset.base
        )
        document.platform(
            Box(
                center=(index * stride, 0.0, -size_z / 2),
                size=(size_x, size_y, size_z),
            ),
            material,
        )

    document.spawn_point((0.0, 0.0, SPAWN_HEIGHT))
    _apply_light(
        document,
        preset,
        (0.0, 0.0, 256.0),
        (0.0, 4096.0, 0.0),
        time,
    )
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





def _angles_string(heading: float) -> str:
    """``"pitch yaw roll"`` qangle facing ``heading`` (degrees, 0 = +X)."""
    return f"0 {fmt_float(heading)} 0"


@dataclass(frozen=True)
class PushTriggerSpec:
    """``trigger_push`` launch direction (pitch, yaw, roll), integer entity speed
    and the analytic ``PushSolution`` the validator checks (tick factor 1.0)."""

    direction: Tuple[float, float, float]
    speed: int
    solution: PushSolution


def push_solution_for(trajectory: Trajectory, ascent: Ascent) -> PushSolution:
    """Analytic push arc: entry top under the shaft centre -> receiver centre."""
    segment = trajectory.segments[ascent.receiving_segment]
    entry = trajectory.platforms[segment.start]
    receiver = trajectory.platforms[segment.end]
    shaft = ascent.shaft_aabb
    launch = (shaft.center[0], shaft.center[1], entry.center[2])
    solution = solve_push(launch, receiver.aabb)
    if solution is None:
        solution = push_solution(launch, receiver.center[2], receiver.center[:2])
    return solution


def push_trigger_spec(trajectory: Trajectory, ascent: Ascent) -> PushTriggerSpec:
    """Directed ballistic push for a ``push`` :class:`Ascent` (Bug 5).

    The launch point is the entry platform top under the shaft centre and the
    arc is solved to land on the receiver centre with ``PUSH_APEX_EXTRA`` of
    apex clearance above it.  ``direction`` is the Source 2 ``pushdir`` (pitch
    negative = up, yaw towards the receiver); ``speed`` is the analytic speed
    scaled by ``PUSH_ENGINE_SCALE`` (Source 2 applies the push as discrete tick
    impulses) and clamped to ``PUSH_SPEED_MIN..PUSH_SPEED_MAX``.  The shaft
    footprint must not be covered by the receiver and the axis-wise gap must
    stay within ``PUSH_EXIT_GAP_MAX``.
    """
    from bhop_gen.geometry.reachability import PUSH_EXIT_GAP_MAX  # noqa: PLC0415 - validator owns the bound

    if ascent.kind != "push" or ascent.shaft_aabb is None:
        raise ValueError("push_trigger_spec requires a push ascent with a shaft_aabb")
    segment = trajectory.segments[ascent.receiving_segment]
    entry = trajectory.platforms[segment.start]
    receiver = trajectory.platforms[segment.end]
    shaft = ascent.shaft_aabb
    height = receiver.center[2] - entry.center[2]
    if height <= 0:
        raise ValueError(f"push ascent height must be > 0, got {height!r}")
    if receiver.aabb.min[2] < shaft.max[2] - 1e-9:
        raise ValueError(
            "push receiver must sit above the shaft exit: receiver bottom "
            f"{receiver.aabb.min[2]} is below shaft top {shaft.max[2]}"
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
    if gap <= 1e-6:
        raise ValueError(
            "push receiver must not cover the shaft exit footprint (gap 0)"
        )
    if gap > PUSH_EXIT_GAP_MAX + 1e-9:
        raise ValueError(
            f"push shaft-to-receiver gap {gap:.1f} u exceeds PUSH_EXIT_GAP_MAX "
            f"{PUSH_EXIT_GAP_MAX:.0f} u"
        )
    solution = push_solution_for(trajectory, ascent)
    speed = min(
        PUSH_SPEED_MAX,
        max(PUSH_SPEED_MIN, emitted_push_speed(solution, PUSH_ENGINE_SCALE)),
    )
    return PushTriggerSpec(
        direction=(solution.pitch, solution.yaw, 0.0), speed=speed, solution=solution
    )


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


#: Smallest leftover rectangle kept when splitting a tier's catcher footprint.
TELEPORT_SPLIT_MIN: float = 64.0
#: A nudged destination stays at least this far inside its platform edge.
DESTINATION_EDGE_INSET: float = 16.0

_EPS: float = 1e-6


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


def _nudge_destination(
    center: Tuple[float, float],
    floor_z: float,
    floor_aabb: Aabb,
    triggers: Tuple[Aabb, ...] | list[Aabb],
) -> Tuple[float, float, float]:
    """Destination point inside ``floor_aabb`` XY and outside every trigger.

    Starts at ``center`` and, when that point lies inside a
    ``trigger_teleport``, walks a small grid toward the platform edges (staying
    ``DESTINATION_EDGE_INSET`` inside) until a free point is found.
    """
    z = floor_z + DESTINATION_HEIGHT
    half_x = floor_aabb.size[0] / 2.0
    half_y = floor_aabb.size[1] / 2.0
    inset_x = min(DESTINATION_EDGE_INSET, half_x / 2.0)
    inset_y = min(DESTINATION_EDGE_INSET, half_y / 2.0)
    step_x = half_x - inset_x
    step_y = half_y - inset_y
    candidates = [(center[0], center[1])]
    for fraction in (0.5, 1.0):
        for fx, fy in (
            (1.0, 0.0),
            (-1.0, 0.0),
            (0.0, 1.0),
            (0.0, -1.0),
            (1.0, 1.0),
            (1.0, -1.0),
            (-1.0, 1.0),
            (-1.0, -1.0),
        ):
            candidates.append(
                (center[0] + fx * fraction * step_x, center[1] + fy * fraction * step_y)
            )
    for x, y in candidates:
        if not (
            floor_aabb.min[0] - _EPS <= x <= floor_aabb.max[0] + _EPS
            and floor_aabb.min[1] - _EPS <= y <= floor_aabb.max[1] + _EPS
        ):
            continue
        point = (x, y, z)
        if any(trigger.contains_point(point, _EPS) for trigger in triggers):
            continue
        return point
    return (center[0], center[1], z)


def _split_xy_rectangles(
    container: Tuple[float, float, float, float],
    obstacles: Tuple[Tuple[float, float, float, float], ...],
) -> Tuple[Tuple[float, float, float, float], ...]:
    """Split ``container`` (x0, y0, x1, y1) minus ``obstacles`` into rectangles.

    Uses a coordinate grid through every obstacle edge, keeps the free cells
    and greedily merges them along rows and then columns. Rectangles may touch
    an obstacle edge but never overlap one.
    """
    low_x, low_y, high_x, high_y = container
    xs = {low_x, high_x}
    ys = {low_y, high_y}
    clipped: list[Tuple[float, float, float, float]] = []
    for obs_x0, obs_y0, obs_x1, obs_y1 in obstacles:
        x0 = max(obs_x0, low_x)
        x1 = min(obs_x1, high_x)
        y0 = max(obs_y0, low_y)
        y1 = min(obs_y1, high_y)
        if x1 - x0 <= _EPS or y1 - y0 <= _EPS:
            continue
        clipped.append((x0, y0, x1, y1))
        xs.update((x0, x1))
        ys.update((y0, y1))
    xs_sorted = sorted(xs)
    ys_sorted = sorted(ys)
    cells: set[Tuple[int, int]] = set()
    for i in range(len(xs_sorted) - 1):
        for j in range(len(ys_sorted) - 1):
            mid_x = (xs_sorted[i] + xs_sorted[i + 1]) / 2.0
            mid_y = (ys_sorted[j] + ys_sorted[j + 1]) / 2.0
            if any(
                x0 + _EPS < mid_x < x1 - _EPS and y0 + _EPS < mid_y < y1 - _EPS
                for x0, y0, x1, y1 in clipped
            ):
                continue
            cells.add((i, j))
    rects: list[list[float]] = []
    for j in range(len(ys_sorted) - 1):
        i = 0
        while i < len(xs_sorted) - 1:
            if (i, j) not in cells:
                i += 1
                continue
            k = i
            while (k + 1, j) in cells:
                k += 1
            rects.append(
                [xs_sorted[i], ys_sorted[j], xs_sorted[k + 1], ys_sorted[j + 1]]
            )
            i = k + 1
    merged = True
    while merged:
        merged = False
        for a in range(len(rects)):
            for b in range(a + 1, len(rects)):
                first, second = rects[a], rects[b]
                if first[0] != second[0] or first[2] != second[2]:
                    continue
                if abs(first[3] - second[1]) <= _EPS:
                    first[3] = second[3]
                elif abs(second[3] - first[1]) <= _EPS:
                    first[1] = second[1]
                else:
                    continue
                rects.pop(b)
                merged = True
                break
            if merged:
                break
    kept = [
        rect
        for rect in rects
        if rect[2] - rect[0] >= TELEPORT_SPLIT_MIN - _EPS
        and rect[3] - rect[1] >= TELEPORT_SPLIT_MIN - _EPS
    ]
    return tuple(tuple(rect) for rect in (kept or rects))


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
    solids.extend(ramp.aabb for _, ramp in trajectory.ramps)
    solids.extend(secret.box for secret in trajectory.secrets)
    for ascent in trajectory.ascents:
        if ascent.shaft_aabb is not None:
            solids.append(ascent.shaft_aabb)
    obstacles = list(solids)
    placed: list[Aabb] = []
    checkpoints = set(trajectory.checkpoints)
    max_thickness = max(TELEPORT_SLAB_THICKNESSES)
    min_thickness = min(TELEPORT_SLAB_THICKNESSES)

    # Tier geometry first; placement order is highest tier solids first so that
    # where tier footprints overlap in XY a higher tier's catcher stays above a
    # lower tier's catcher, never the other way round.
    tier_geometry: list[Tuple[Tier, Aabb]] = []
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
        tier_geometry.append((tier, bounds))

    provisional: dict[int, Tuple[Tuple[Box, ...], int]] = {}
    for tier, bounds in sorted(tier_geometry, key=lambda item: (-item[1].min[2], item[0].index)):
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
        rectangles = _split_xy_rectangles(container, other_footprints)

        lowest_top = min(trajectory.platforms[index].center[2] for index in tier.platforms)
        upper_z = min(lowest_top, bounds.min[2]) - TELEPORT_TOP_CLEARANCE_MIN
        # Scan downward from the preferred band until below every obstacle; a
        # rectangle whose column is fully blocked is dropped, and a tier with no
        # usable rectangle at all is an error.
        deep_floor = (
            min(upper_z, min(item.min[2] for item in obstacles))
            - max_thickness
            - TELEPORT_SLAB_STEP
        )
        tier_boxes_out: list[Box] = []
        for low_x, low_y, high_x, high_y in rectangles:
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
                continue
            obstacles.append(chosen)
            placed.append(chosen)
            tier_boxes_out.append(Box(center=chosen.center, size=chosen.size))
        if not tier_boxes_out:
            # Folded (Z-shaped) courses overlap tier footprints in XY; when a
            # tier has no free slab its falls are caught by a lower tier's
            # catcher or by the whole-map safety trigger instead of failing.
            continue

        owned = set(tier.platforms)
        checkpoint_platform = next(
            (index for index in trajectory.checkpoints if index in owned),
            tier.platforms[0],
        )
        if checkpoint_platform not in checkpoints and trajectory.checkpoints:
            checkpoint_platform = tier.platforms[0]
        provisional[tier.index] = (tuple(tier_boxes_out), checkpoint_platform)

    # Destinations are resolved last so they can dodge every emitted trigger.
    trigger_boxes: list[Aabb] = [
        Aabb.from_center_size(box.center, box.size)
        for boxes, _ in provisional.values()
        for box in boxes
    ]
    trigger_boxes.extend(_platform_trigger_boxes(trajectory))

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


def base_slab(
    trajectory: Trajectory,
    volumes: Tuple[TeleportVolume, ...] | None = None,
) -> Box | None:
    """Wide base slab under the whole map, hiding the black skybox bottom.

    XY is the bounding rectangle of the trajectory bounds expanded by
    ``BASE_SLAB_MARGIN`` and every finish/secret room's outer footprint (floor
    and walls) expanded by ``ROOM_SUPPORT_MARGIN``; without rooms this is
    exactly the bounds-expanded rectangle centred on the bounds.  The top sits
    ``BASE_SLAB_SLAB_CLEARANCE`` below the lowest per-tier ``trigger_teleport``
    slab bottom (Bug 1-2: no fall volume may reach the slab) and the slab is
    ``BASE_SLAB_THICKNESS`` thick.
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
    # The slab must sit under every solid (not just the lowest catcher): when the
    # tier owning the lowest platforms got no free catcher its top is far above
    # them, so clamp the top below the trajectory bounds as well.
    top = min(lowest_slab_bottom, trajectory.bounds.min[2]) - BASE_SLAB_SLAB_CLEARANCE
    footprint = trajectory.bounds.expanded(BASE_SLAB_MARGIN)
    for room in _map_rooms(trajectory):
        footprint = footprint.union(room_outer_aabb(room).expanded(ROOM_SUPPORT_MARGIN))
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


def _column_blocks_route(column: Aabb, trajectory: Trajectory) -> bool:
    """True when a support column obstructs a hop corridor or a push exit.

    Reuses the validator's own corridor sweep (:mod:`bhop_gen.geometry.reachability`)
    so a column is rejected exactly when the validator would flag the hop running
    through it (``corridor_blocked`` / ``push_corridor_blocked`` / the secret
    ``secret_corridor_blocked``) or when it stands inside a push exit prism
    (``push_exit_blocked``).  Columns are decorative solids, so one that would
    block a route is simply not emitted.
    """
    from bhop_gen.geometry import reachability as _reach  # noqa: PLC0415 - lazy
    from bhop_gen.geometry.ballistics import push_arc_hit  # noqa: PLC0415 - lazy

    entry = ("column", column)
    platforms = trajectory.platforms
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
    for secret in trajectory.secrets:
        source_index = secret.segment_index
        if not (0 <= source_index < len(platforms)):
            continue
        source = platforms[source_index]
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
    volumes = teleport_volumes(trajectory)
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

    One brush spans the playable bounds (expanded by ``BASE_SLAB_MARGIN``) from
    the slab top up to
    ``SAFETY_TRIGGER_GAP`` below the lowest per-tier catcher slab, so any fall
    that misses a tier catcher is still teleported to ``targetname`` (the tier
    0 destination) instead of landing on the base slab.
    """

    box: Box
    targetname: str
    checkpoint_platform: int


def safety_trigger(
    trajectory: Trajectory,
    volumes: Tuple[TeleportVolume, ...] | None = None,
) -> SafetyTrigger | None:
    """Safety ``trigger_teleport`` under the whole map, or ``None`` when impossible."""
    if not trajectory.platforms:
        return None
    if volumes is None:
        volumes = teleport_volumes(trajectory)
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
    # Footprint: playable bounds only (rooms stand ROOM_CLEARANCE beyond, so
    # their support posts never pierce the safety trigger).
    footprint = trajectory.bounds.expanded(BASE_SLAB_MARGIN)
    return SafetyTrigger(
        box=Box(
            center=(footprint.center[0], footprint.center[1], (base_top + top) / 2.0),
            size=(footprint.size[0], footprint.size[1], top - base_top),
        ),
        targetname=first.targetname,
        checkpoint_platform=first.checkpoint_platform,
    )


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
    rooms: list[Room] = []
    finish = finish_zone(trajectory)
    if finish is not None:
        rooms.append(finish.room)
    rooms.extend(zone.room for zone in secret_zones(trajectory))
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
    ``trigger_teleport`` volume (a post that somehow would is dropped).
    """
    rooms = _map_rooms(trajectory)
    if not rooms:
        return ()
    if base_top is None:
        base = base_slab(trajectory)
        if base is None:
            return ()
        base_top = base.center[2] + base.size[2] / 2.0
    triggers: list[Aabb] = [
        Aabb.from_center_size(box.center, box.size)
        for volume in teleport_volumes(trajectory)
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


def push_trigger_box(trajectory: Trajectory, ascent: Ascent) -> Box:
    """Thin ``trigger_push`` zone on the pad under a ``push`` ascent's shaft."""
    if ascent.kind != "push" or ascent.shaft_aabb is None:
        raise ValueError("push_trigger_box requires a push ascent with a shaft_aabb")
    shaft = ascent.shaft_aabb
    segment = trajectory.segments[ascent.receiving_segment]
    entry = trajectory.platforms[segment.start]
    bottom = entry.center[2] + PUSH_PAD_THICKNESS
    return Box(
        center=(shaft.center[0], shaft.center[1], bottom + PUSH_TRIGGER_HEIGHT / 2.0),
        size=(shaft.size[0], shaft.size[1], PUSH_TRIGGER_HEIGHT),
    )


def push_pad_boxes(trajectory: Trajectory) -> Tuple[Box, ...]:
    """Thematic push pads: one plate per ``push`` ascent, in ascent order.

    Each pad is ``PUSH_PAD_THICKNESS`` thick and sits directly on the entry
    platform top under its ``trigger_push`` shaft, centred on the shaft XY and
    widened by ``PUSH_PAD_MARGIN`` on every side.
    """
    pads: list[Box] = []
    for ascent in trajectory.ascents:
        if ascent.kind != "push" or ascent.shaft_aabb is None:
            continue
        shaft = ascent.shaft_aabb
        segment = trajectory.segments[ascent.receiving_segment]
        entry = trajectory.platforms[segment.start]
        top_z = entry.center[2]
        pads.append(
            Box(
                center=(shaft.center[0], shaft.center[1], top_z + PUSH_PAD_THICKNESS / 2.0),
                size=(
                    shaft.size[0] + 2.0 * PUSH_PAD_MARGIN,
                    shaft.size[1] + 2.0 * PUSH_PAD_MARGIN,
                    PUSH_PAD_THICKNESS,
                ),
            )
        )
    return tuple(pads)


def trajectory_map(
    trajectory: Trajectory,
    theme: ThemePreset | str | None = None,
    time: TimePreset | str = DEFAULT_TIME,
) -> MapDocument:
    """Map for ``trajectory``: platforms, ramps, support structures, spawns, per-tier teleports and pushes."""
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

    volumes = teleport_volumes(trajectory)
    architecture = architecture_boxes(trajectory)
    for box in architecture:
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

    for volume in volumes:
        document.teleport_destination(
            volume.destination, volume.targetname, _angles_string(volume.heading)
        )
        for box in volume.boxes:
            document.trigger_teleport(box, volume.targetname)
    safety = safety_trigger(trajectory, volumes)
    if safety is not None:
        document.trigger_teleport(safety.box, safety.targetname)

    for ascent in trajectory.ascents:
        if ascent.kind == "push" and ascent.shaft_aabb is not None:
            spec = push_trigger_spec(trajectory, ascent)
            document.trigger_push(
                push_trigger_box(trajectory, ascent), spec.direction, spec.speed
            )

    finish = finish_zone(trajectory)
    if finish is not None:
        for box in room_boxes(finish.room):
            document.platform(box, preset.room)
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
            document.platform(box, preset.room)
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

    # Room supports stand on the base slab and reuse the room material.
    for box in room_supports(trajectory, base_top):
        document.platform(box, preset.room)

    for box in push_pad_boxes(trajectory):
        document.platform(box, preset.push)

    return document
