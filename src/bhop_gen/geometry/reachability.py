"""Automatic reachability validator for generated trajectories (Stage 3.3b).

Pure diagnostics: :func:`check_trajectory` reads a generated
:class:`~bhop_gen.geometry.trajectory.Trajectory` and never changes geometry.
It models the player as a point mass launched with ``sv_gravity`` 800 u/s^2 and
a 302 u/s vertical jump speed, sweeps the 32x32x72 player AABB along each hop's
parabola and walks the route graph built from hops, surf ramps, push ascents and
teleports.

Severity
--------
``"error"`` findings break the route: an unreachable finish, a teleport whose
destination is missing, a softlock, a hop above the jump apex and a flight
corridor blocked by a solid.  ``"warning"`` findings are reachability margins
(the 0.72 ballistic gap margin, the 24 u ramp landing margin and the 15% push
margin).  The generator now respects every margin, so a clean trajectory has no
finding at all; the CLI blocks on any violation (warnings included) and
:attr:`ReachabilityReport.ok` is ``False`` as soon as one exists.

Data the validator reads: ``trajectory.platforms`` (top ``center`` and AABB),
``segments`` (``gap`` / ``drop`` / ``is_ramp``), ``ramps``, ``ascents``,
``tiers``, ``checkpoints``, ``secrets``, ``finish_platform`` plus the
``layouts`` helpers ``teleport_volumes`` / ``finish_zone`` / ``secret_zones`` /
``architecture_boxes`` / ``push_trigger_spec`` for the emitted teleports, rooms
and support structures.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import hypot, sqrt
from typing import Dict, List, Mapping, Sequence, Set, Tuple

from .aabb import Aabb, Vec2, Vec3, overlap
from .ballistics import (
    CORRIDOR_SAMPLES,
    FIRST_HOP_V_ENTRY,
    JUMP_VZ,
    PLAYER_SIZE,
    PUSH_LANDING_EDGE_MARGIN,
    PUSH_OVERSHOOT_MAX,
    PUSH_REACH_MARGIN,
    RAMP_LANDING_MARGIN,
    REACH_MARGIN,
    SV_GRAVITY,
    V_ENTRY,
    apex_height,
    edge_gap_2d,
    flight_time,
    push_arc_hit,
    reach_limit,
    v_entry_for,
)
from .ramps import landing_point
from .trajectory import (
    Difficulty,
    Trajectory,
    ray_exit,
    unit_direction,
)

_EPS: float = 1e-6

#: Rule 4 layout clearance specs (Stage 3.3b validation).
TELEPORT_TOP_CLEARANCE_MIN: float = 160.0
PUSH_EXIT_CLEARANCE_Z: float = 96.0
PUSH_EXIT_GAP_MAX: float = 256.0
DESTINATION_HEIGHT_MIN: float = 16.0
DESTINATION_HEIGHT_MAX: float = 32.0
WORLD_SAFE_LIMIT: float = 16000.0

#: Samples along a segment's XY line for the catcher (fall trigger) rule.
CATCHER_SAMPLES: int = 16

__all__ = [
    "CATCHER_SAMPLES",
    "FIRST_HOP_V_ENTRY",
    "JUMP_VZ",
    "PUSH_LANDING_EDGE_MARGIN",
    "PUSH_OVERSHOOT_MAX",
    "PUSH_REACH_MARGIN",
    "RAMP_LANDING_MARGIN",
    "REACH_MARGIN",
    "SV_GRAVITY",
    "V_ENTRY",
    "WORLD_SAFE_LIMIT",
    "apex_height",
    "flight_time",
    "reach_limit",
    "v_entry_for",
]


# --- report -----------------------------------------------------------------


@dataclass(frozen=True)
class Violation:
    """One reachability finding.

    ``segment_index`` is the offending segment (or source platform for a secret)
    and ``None`` for route-level findings; ``data`` carries the numbers behind
    the message for the diagnostic table.
    """

    code: str
    segment_index: int | None
    message: str
    data: Dict[str, object] = field(default_factory=dict)
    severity: str = "error"


@dataclass(frozen=True)
class ReachabilityReport:
    """All findings of one :func:`check_trajectory` run."""

    violations: Tuple[Violation, ...] = ()

    @property
    def ok(self) -> bool:
        """True when the trajectory has no violation at all."""
        return not self.violations

    @property
    def errors(self) -> Tuple[Violation, ...]:
        """Findings that break the route and must block a compile."""
        return tuple(violation for violation in self.violations if violation.severity == "error")

    @property
    def warnings(self) -> Tuple[Violation, ...]:
        """Advisory reachability-margin findings."""
        return tuple(violation for violation in self.violations if violation.severity != "error")

    @property
    def blocks_compile(self) -> bool:
        """True when at least one error was found."""
        return bool(self.errors)

    def lines(self) -> Tuple[str, ...]:
        """Compact one-line-per-violation summary (``reachability: OK`` when clean)."""
        if self.ok:
            return ("reachability: OK",)
        return tuple(
            f"reachability: {violation.severity} [{violation.code}] {violation.message}"
            for violation in self.violations
        )


# --- helpers ----------------------------------------------------------------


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


def _check_destinations(
    trajectory: Trajectory,
    volumes: Sequence,
    finish,
    zones: Sequence,
    platforms: Sequence,
    violations: List[Violation],
) -> None:
    """Rule 4: teleport destinations sit 16..32 u above their floor, in XY, outside triggers."""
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
    room_list = []
    if finish is not None and getattr(finish, "room", None) is not None:
        room_list.append(finish.room)
    for zone in zones:
        room = getattr(zone, "room", None)
        if room is not None:
            room_list.append(room)
    for room in room_list:
        back_trigger = getattr(room, "back_trigger", None)
        if back_trigger is not None:
            trigger_boxes.append(_box_aabb(back_trigger))

    def check_point(
        point: Tuple[float, float, float],
        floor_z: float,
        floor_aabb: Aabb,
        label: str,
        data: Dict[str, object],
    ) -> None:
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

    for volume in volumes:
        checkpoint = volume.checkpoint_platform
        if not (0 <= checkpoint < len(platforms)):
            continue
        platform = platforms[checkpoint]
        check_point(
            volume.destination,
            platform.center[2],
            platform.aabb,
            f"tier {volume.tier_index} teleport destination",
            {"kind": "tier", "tier": volume.tier_index, "platform": checkpoint},
        )

    if finish is not None and getattr(finish, "room", None) is not None:
        room = finish.room
        check_point(
            finish.destination,
            room.interior.min[2],
            room.interior,
            "finish room destination",
            {"kind": "finish_room"},
        )
        if platforms:
            check_point(
                room.back_destination,
                platforms[0].center[2],
                platforms[0].aabb,
                "finish room back destination",
                {"kind": "finish_back", "platform": 0},
            )

    for zone in zones:
        room = getattr(zone, "room", None)
        if room is None:
            continue
        check_point(
            zone.destination,
            room.interior.min[2],
            room.interior,
            f"secret {zone.index} room destination",
            {"kind": "secret_room", "secret": zone.index},
        )
        target_index: int | None = None
        if 0 <= zone.index < len(trajectory.secrets):
            target_index = trajectory.secrets[zone.index].checkpoint_platform
        if target_index is not None and 0 <= target_index < len(platforms):
            platform = platforms[target_index]
            check_point(
                room.back_destination,
                platform.center[2],
                platform.aabb,
                f"secret {zone.index} room back destination",
                {"kind": "secret_back", "secret": zone.index, "platform": target_index},
            )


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


# --- validator --------------------------------------------------------------


def check_trajectory(
    trajectory: Trajectory,
    preset: str | Difficulty | None = None,
    v_entry: float | None = None,
) -> ReachabilityReport:
    """Validate ``trajectory`` and return a :class:`ReachabilityReport`.

    ``v_entry`` overrides the ordinary-hop entry speed; otherwise it comes from
    ``preset`` (:func:`v_entry_for`).  ``preset`` may be omitted when the caller
    has no preset at hand (Medium is assumed).
    """
    platforms = trajectory.platforms
    segments = trajectory.segments
    if not platforms:
        return ReachabilityReport()
    entry_speed = v_entry if v_entry is not None else v_entry_for(preset)

    violations: List[Violation] = []
    edges: Dict[int, Set[int]] = {index: set() for index in range(len(platforms))}
    platform_boxes = [platform.aabb for platform in platforms]
    extra_boxes = _extra_obstacles(trajectory)
    ramp_segments = {index for index, _ in trajectory.ramps}
    push_segments = _push_segments(trajectory)

    # --- rules 1-2: ordinary hops and stepped ascents ----------------------
    for index, segment in enumerate(segments):
        if index in ramp_segments or index in push_segments:
            continue  # rule 3 covers surf ramps and push ascents
        departure = platforms[segment.start]
        landing = platforms[segment.end]
        delta_z = departure.center[2] - landing.center[2]
        speed = FIRST_HOP_V_ENTRY if index == 0 else entry_speed
        t = flight_time(delta_z)
        direction = unit_direction(departure.heading)
        if t is None:
            violations.append(
                Violation(
                    "hop_above_apex",
                    index,
                    (
                        f"segment {index}: target {delta_z:.1f} u above the takeoff "
                        f"exceeds the {apex_height():.1f} u jump apex"
                    ),
                    {"delta_z": delta_z, "apex": apex_height(), "v_entry": speed},
                    severity="error",
                )
            )
            continue
        limit = speed * t * REACH_MARGIN
        if segment.gap > limit + _EPS:
            violations.append(
                Violation(
                    "hop_unreachable",
                    index,
                    (
                        f"segment {index}: gap {segment.gap:.1f} > reach "
                        f"{limit:.1f} (v_entry {speed:.0f} * t {t:.3f} * {REACH_MARGIN})"
                    ),
                    {
                        "gap": segment.gap,
                        "t": t,
                        "limit": limit,
                        "delta_z": delta_z,
                        "v_entry": speed,
                    },
                    severity="warning",
                )
            )
        hit = _corridor_hit(
            _takeoff(departure, direction),
            direction,
            segment.gap,
            delta_z,
            platform_boxes,
            extra_boxes,
            ignore=(segment.start, segment.end),
        )
        if hit is not None:
            sample_index, label, box = hit
            violations.append(
                Violation(
                    "corridor_blocked",
                    index,
                    (
                        f"segment {index}: player AABB hits {label} at sample "
                        f"{sample_index}/{CORRIDOR_SAMPLES - 1}"
                    ),
                    {
                        "sample": sample_index,
                        "obstacle": label,
                        "box": box,
                        "gap": segment.gap,
                        "delta_z": delta_z,
                    },
                    severity="error",
                )
            )
        else:
            edges[segment.start].add(segment.end)
        # Bug 6: diagonal transitions are limited by the real nearest-edge
        # distance between the two AABBs (hypotenuse), not by one axis.
        gap_2d = edge_gap_2d(departure.aabb, landing.aabb)
        if segment.gap <= limit + _EPS and gap_2d > limit + _EPS:
            violations.append(
                Violation(
                    "hop_diagonal_unreachable",
                    index,
                    (
                        f"segment {index}: 2D edge gap {gap_2d:.1f} > reach "
                        f"{limit:.1f} (axis gap {segment.gap:.1f})"
                    ),
                    {"gap": gap_2d, "limit": limit, "axis_gap": segment.gap},
                    severity="error",
                )
            )

    # --- rule 3: surf ramp landing points ----------------------------------
    for index, ramp in trajectory.ramps:
        segment = segments[index]
        departure = platforms[segment.start]
        landing = platforms[segment.end]
        target_z = departure.center[2] - segment.drop
        exit_x, exit_y, _ = ramp.exit_point()
        point = landing_point(
            (exit_x, exit_y, departure.center[2]),
            ramp.exit_velocity(trajectory.params.ramp_entry_speed),
            target_z=target_z,
        )
        margin = min(
            point[0] - landing.aabb.min[0],
            landing.aabb.max[0] - point[0],
            point[1] - landing.aabb.min[1],
            landing.aabb.max[1] - point[1],
        )
        if margin < RAMP_LANDING_MARGIN - _EPS:
            violations.append(
                Violation(
                    "ramp_landing_margin",
                    index,
                    (
                        f"segment {index}: ramp landing point has {margin:.1f} u edge "
                        f"margin (< {RAMP_LANDING_MARGIN:.0f})"
                    ),
                    {
                        "margin": margin,
                        "landing": point,
                        "platform": landing.index,
                        "drop": segment.drop,
                    },
                    severity="warning",
                )
            )
        edges[segment.start].add(segment.end)

    # --- rule 3: push ascents ---------------------------------------------
    for ascent in trajectory.ascents:
        if ascent.kind != "push" or ascent.shaft_aabb is None:
            continue
        segment = segments[ascent.receiving_segment]
        entry = platforms[segment.start]
        receiver = platforms[segment.end]
        height = receiver.center[2] - entry.center[2]
        # Bug 5: check the real push arc (analytic speed, tick factor 1.0).  The
        # launch sits on the entry platform top under the shaft centre; the
        # integer speed emitted on the entity is divided by 0.88 for the tick
        # impulse and is never used here.
        from .ballistics import push_solution  # noqa: PLC0415 - flat import list above

        shaft = ascent.shaft_aabb
        solution = None
        try:
            from bhop_gen.layouts import push_trigger_spec  # noqa: PLC0415

            solution = getattr(push_trigger_spec(trajectory, ascent), "solution", None)
        except Exception:  # noqa: BLE001 - diagnostics must not crash on a layout quirk
            solution = None
        if solution is None:
            solution = push_solution(
                (shaft.center[0], shaft.center[1], entry.center[2]),
                receiver.center[2],
                (receiver.center[0], receiver.center[1]),
            )
        landing_x, landing_y = solution.landing_xy
        edge_margin = min(
            landing_x - receiver.aabb.min[0],
            receiver.aabb.max[0] - landing_x,
            landing_y - receiver.aabb.min[1],
            receiver.aabb.max[1] - landing_y,
        )
        if edge_margin < PUSH_LANDING_EDGE_MARGIN - _EPS:
            violations.append(
                Violation(
                    "push_landing_off_receiver",
                    ascent.receiving_segment,
                    (
                        f"segment {ascent.receiving_segment}: push landing point has "
                        f"{edge_margin:.1f} u edge margin (< {PUSH_LANDING_EDGE_MARGIN:.0f})"
                    ),
                    {
                        "margin": edge_margin,
                        "landing": (landing_x, landing_y),
                        "receiver": receiver.index,
                    },
                    severity="error",
                )
            )
        overshoot = abs(
            solution.run
            - hypot(
                receiver.center[0] - solution.launch[0],
                receiver.center[1] - solution.launch[1],
            )
        )
        if overshoot > PUSH_OVERSHOOT_MAX + _EPS:
            violations.append(
                Violation(
                    "push_overshoot",
                    ascent.receiving_segment,
                    (
                        f"segment {ascent.receiving_segment}: push overshoot {overshoot:.1f} u "
                        f"exceeds {PUSH_OVERSHOOT_MAX:.0f}"
                    ),
                    {"overshoot": overshoot, "max": PUSH_OVERSHOOT_MAX},
                    severity="error",
                )
            )
        # 32x32x72 player AABB swept along the arc; the receiver itself counts
        # as an obstacle so an arc that clips its near edge is rejected.
        hit = push_arc_hit(
            solution,
                [(f"platform {i}", p.aabb) for i, p in enumerate(platforms) if i != segment.start]
                + list(extra_boxes),
        )
        if hit is not None:
            sample_index, hit_label, hit_box = hit
            violations.append(
                Violation(
                    "push_corridor_blocked",
                    ascent.receiving_segment,
                    (
                        f"segment {ascent.receiving_segment}: push arc player AABB hits "
                        f"{hit_label} at sample {sample_index}/{CORRIDOR_SAMPLES - 2}"
                    ),
                    {
                        "sample": sample_index,
                        "obstacle": hit_label,
                        "box": hit_box,
                    },
                    severity="error",
                )
            )
        edges[segment.start].add(segment.end)

    # --- rule 4: route graph (teleports, rooms, secrets) -------------------
    finish_node = len(platforms)
    next_node = finish_node + 1
    tier_platforms = {tier.index: tuple(tier.platforms) for tier in trajectory.tiers}
    all_platforms = tuple(range(len(platforms)))

    volumes = _teleport_volumes(trajectory)
    for volume in volumes:
        if volume.checkpoint_platform >= len(platforms):
            violations.append(
                Violation(
                    "teleport_target_missing",
                    None,
                    (
                        f"tier {volume.tier_index} teleport targets platform "
                        f"{volume.checkpoint_platform}, which does not exist"
                    ),
                    {"tier": volume.tier_index, "target": volume.checkpoint_platform},
                    severity="error",
                )
            )
            continue
        for source in tier_platforms.get(volume.tier_index, all_platforms):
            if source < len(platforms):
                edges[source].add(volume.checkpoint_platform)

    finish = _finish_zone(trajectory)
    if finish is not None:
        edges[finish.platform_index].add(finish_node)
        target_node = finish_node
    else:
        target_node = len(platforms) - 1

    secret_destinations: List[Tuple[int, int]] = []
    zones = _secret_zones(trajectory)
    for zone in zones:
        node = next_node
        next_node += 1
        secret = (
            trajectory.secrets[zone.index] if zone.index < len(trajectory.secrets) else None
        )
        source_index = zone.source_platform
        if secret is not None and 0 <= source_index < len(platforms):
            source = platforms[source_index]
            direction = unit_direction(source.heading)
            perp: Vec2 = (-direction[1], direction[0])
            offset = (
                secret.box.center[0] - source.center[0],
                secret.box.center[1] - source.center[1],
            )
            along = offset[0] * perp[0] + offset[1] * perp[1]
            lateral: Vec2 = perp if along >= 0.0 else (-perp[0], -perp[1])
            gap = (
                abs(along)
                - _support(source.size, lateral)
                - _support(secret.box.size, lateral)
            )
            delta_z = source.center[2] - secret.box.max[2]
            t = flight_time(delta_z)
            limit = None if t is None else entry_speed * t * REACH_MARGIN
            if limit is None or gap > limit + _EPS:
                violations.append(
                    Violation(
                        "secret_hop_unreachable",
                        source_index,
                        (
                            f"secret off platform {source_index}: lateral gap {gap:.1f} "
                            f"vs reach {'n/a' if limit is None else f'{limit:.1f}'}"
                        ),
                        {
                            "gap": gap,
                            "limit": limit,
                            "delta_z": delta_z,
                            "v_entry": entry_speed,
                        },
                        severity="error",
                    )
                )
            hit = _corridor_hit(
                _takeoff(source, lateral),
                lateral,
                gap,
                delta_z,
                platform_boxes,
                extra_boxes,
                ignore=(source_index,),
            )
            if hit is None:
                edges[source_index].add(node)
            else:
                sample_index, label, box = hit
                violations.append(
                    Violation(
                        "secret_corridor_blocked",
                        source_index,
                        (
                            f"secret off platform {source_index}: player AABB hits "
                            f"{label} at sample {sample_index}"
                        ),
                        {"sample": sample_index, "obstacle": label, "box": box},
                        severity="error",
                    )
                )
        checkpoint = secret.checkpoint_platform if secret is not None else 0
        secret_destinations.append((node, checkpoint))
        if 0 <= checkpoint < len(platforms):
            edges.setdefault(node, set()).add(checkpoint)

    # --- rule 4: requirements ---------------------------------------------
    reachable_from_start = _reachable(edges, 0)
    if target_node not in reachable_from_start:
        violations.append(
            Violation(
                "finish_unreachable",
                None,
                f"the finish (node {target_node}) is not reachable from the start platform",
                {"target": target_node, "reachable": sorted(reachable_from_start)},
                severity="error",
            )
        )
    for volume in volumes:
        destination = volume.checkpoint_platform
        if destination >= len(platforms):
            continue  # already reported as teleport_target_missing
        if target_node not in _reachable(edges, destination):
            violations.append(
                Violation(
                    "softlock",
                    None,
                    (
                        f"tier {volume.tier_index} teleport destination platform "
                        f"{destination} cannot reach the finish"
                    ),
                    {"tier": volume.tier_index, "destination": destination},
                    severity="error",
                )
            )
    for node, destination in secret_destinations:
        if destination >= len(platforms):
            violations.append(
                Violation(
                    "teleport_target_missing",
                    None,
                    f"secret room {node} targets platform {destination}, which does not exist",
                    {"node": node, "target": destination},
                    severity="error",
                )
            )
            continue
        if target_node not in _reachable(edges, destination):
            violations.append(
                Violation(
                    "secret_softlock",
                    None,
                    f"secret room {node} destination platform {destination} cannot reach the finish",
                    {"node": node, "destination": destination},
                    severity="error",
                )
            )

    # --- rule 4: layout clearances and destinations ------------------------
    _check_push_exit(trajectory, platforms, extra_boxes, violations)
    _check_teleport_layout(
        trajectory, volumes, platforms, tier_platforms, violations
    )
    _check_destinations(
        trajectory, volumes, finish, zones, platforms, violations
    )
    _check_room_perimeter(trajectory, finish, zones, violations)
    _check_catcher(trajectory, volumes, platforms, violations)

    return ReachabilityReport(tuple(violations))


def _safety_trigger(trajectory: Trajectory, volumes: Sequence):
    """Whole-map fall catcher from :mod:`bhop_gen.layouts` (``None`` when absent)."""
    try:
        from bhop_gen.layouts import safety_trigger

        return safety_trigger(trajectory, volumes)
    except Exception:  # noqa: BLE001 - diagnostics must not crash on a layout quirk
        return None


def _base_top(trajectory: Trajectory, volumes: Sequence) -> float | None:
    """Top Z of the base slab (``None`` when the layout emits no slab)."""
    try:
        from bhop_gen.layouts import base_slab

        base = base_slab(trajectory, volumes)
    except Exception:  # noqa: BLE001
        return None
    if base is None:
        return None
    return _box_top(base)


def _check_catcher(
    trajectory: Trajectory,
    volumes: Sequence,
    platforms: Sequence,
    violations: List[Violation],
) -> None:
    """Rule 5: a fall trigger strictly above the base slab lies under every segment.

    Per-tier catcher slabs plus the whole-map safety trigger must cover the XY
    line from every take-off point to its landing centre; a catcher whose top
    is not above the base slab cannot catch anything.
    """
    base_top = _base_top(trajectory, volumes)
    if base_top is None:
        return
    catchers: List[Tuple[str, Aabb]] = []
    for volume in volumes:
        for box in _volume_boxes(volume):
            catchers.append(
                (f"tier {getattr(volume, 'tier_index', '?')} catcher", Aabb.from_box(box))
            )
    safety = _safety_trigger(trajectory, volumes)
    if safety is not None and getattr(safety, "box", None) is not None:
        catchers.append(("safety trigger", Aabb.from_box(safety.box)))
    for label, catcher in catchers:
        if catcher.max[2] <= base_top + _EPS:
            violations.append(
                Violation(
                    "catcher_below_base",
                    None,
                    (
                        f"{label} top {catcher.max[2]:.1f} is not above the base slab "
                        f"top {base_top:.1f}"
                    ),
                    {"item": label, "top": catcher.max[2], "base_top": base_top},
                    severity="error",
                )
            )
    for index, segment in enumerate(trajectory.segments):
        if not (0 <= segment.start < len(platforms) and 0 <= segment.end < len(platforms)):
            continue
        departure = platforms[segment.start]
        landing = platforms[segment.end]
        start = _takeoff(departure, unit_direction(departure.heading))
        finish_point = (landing.center[0], landing.center[1])
        for sample_index in range(CATCHER_SAMPLES):
            frac = sample_index / (CATCHER_SAMPLES - 1)
            x = start[0] + (finish_point[0] - start[0]) * frac
            y = start[1] + (finish_point[1] - start[1]) * frac
            covered = any(
                catcher.min[0] - _EPS <= x <= catcher.max[0] + _EPS
                and catcher.min[1] - _EPS <= y <= catcher.max[1] + _EPS
                and catcher.max[2] > base_top + _EPS
                and catcher.max[2] < departure.center[2]
                for _, catcher in catchers
            )
            if not covered:
                violations.append(
                    Violation(
                        "segment_without_catcher",
                        index,
                        (
                            f"segment {index}: no fall trigger above the base slab "
                            f"under sample {sample_index}/{CATCHER_SAMPLES - 1} "
                            f"({x:.0f}, {y:.0f})"
                        ),
                        {
                            "sample": sample_index,
                            "point": (x, y),
                            "base_top": base_top,
                        },
                        severity="error",
                    )
                )
                break


# --- lazy layout accessors (layouts imports trajectory; keep this local) ----


def _teleport_volumes(trajectory: Trajectory):
    """Per-tier fall teleports from :mod:`bhop_gen.layouts` (empty on failure)."""
    try:
        from bhop_gen.layouts import teleport_volumes

        return teleport_volumes(trajectory)
    except Exception:  # noqa: BLE001 - diagnostics must not crash on a layout quirk
        return ()


def _finish_zone(trajectory: Trajectory):
    """Finish zone from :mod:`bhop_gen.layouts` (``None`` when absent)."""
    try:
        from bhop_gen.layouts import finish_zone

        return finish_zone(trajectory)
    except Exception:  # noqa: BLE001 - diagnostics must not crash on a layout quirk
        return None


def _secret_zones(trajectory: Trajectory):
    """Secret zones from :mod:`bhop_gen.layouts` (empty when absent)."""
    try:
        from bhop_gen.layouts import secret_zones

        return secret_zones(trajectory)
    except Exception:  # noqa: BLE001 - diagnostics must not crash on a layout quirk
        return ()


def _push_speed(trajectory: Trajectory, ascent) -> int:
    """Emitted ``trigger_push`` speed for ``ascent`` (layouts, with a local fallback)."""
    try:
        from bhop_gen.layouts import push_trigger_spec

        return push_trigger_spec(trajectory, ascent).speed
    except Exception:  # noqa: BLE001 - fall back to the documented formula
        from math import ceil

        segment = trajectory.segments[ascent.receiving_segment]
        height = (
            trajectory.platforms[segment.end].center[2]
            - trajectory.platforms[segment.start].center[2]
        )
        return int(ceil(sqrt(2.0 * SV_GRAVITY * height * PUSH_REACH_MARGIN)))
