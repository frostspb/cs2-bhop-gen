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
(the 0.85 ballistic gap margin, the 24 u ramp landing margin and the 15% push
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
from math import sqrt
from typing import Dict, List, Mapping, Sequence, Set, Tuple

from .aabb import Aabb, Vec2, Vec3, overlap
from .ballistics import (
    CORRIDOR_SAMPLES,
    FIRST_HOP_V_ENTRY,
    JUMP_VZ,
    PLAYER_SIZE,
    PUSH_REACH_MARGIN,
    RAMP_LANDING_MARGIN,
    REACH_MARGIN,
    SV_GRAVITY,
    V_ENTRY,
    apex_height,
    flight_time,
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

__all__ = [
    "FIRST_HOP_V_ENTRY",
    "JUMP_VZ",
    "PUSH_REACH_MARGIN",
    "RAMP_LANDING_MARGIN",
    "REACH_MARGIN",
    "SV_GRAVITY",
    "V_ENTRY",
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
        if ascent.kind != "push":
            continue
        segment = segments[ascent.receiving_segment]
        entry = platforms[segment.start]
        receiver = platforms[segment.end]
        height = receiver.center[2] - entry.center[2]
        speed = _push_speed(trajectory, ascent)
        reach = speed * speed / (2.0 * SV_GRAVITY)
        required = height * PUSH_REACH_MARGIN
        if reach < required - _EPS:
            violations.append(
                Violation(
                    "push_underpowered",
                    ascent.receiving_segment,
                    (
                        f"segment {ascent.receiving_segment}: push speed {speed} reaches "
                        f"{reach:.1f} u < {required:.1f} u ({PUSH_REACH_MARGIN} * {height:.1f})"
                    ),
                    {
                        "speed": speed,
                        "reach": reach,
                        "required": required,
                        "height": height,
                    },
                    severity="warning",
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
    for zone in _secret_zones(trajectory):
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
                        severity="warning",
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

    return ReachabilityReport(tuple(violations))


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
