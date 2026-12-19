"""``check_trajectory``: the validator entry point."""

from __future__ import annotations

from math import hypot
from typing import Dict, List, Set

from ..ballistics import (
    CORRIDOR_SAMPLES,
    FIRST_HOP_V_ENTRY,
    PUSH_LANDING_EDGE_MARGIN,
    PUSH_OVERSHOOT_MAX,
    RAMP_LANDING_MARGIN,
    REACH_MARGIN,
    apex_height,
    edge_gap_2d,
    flight_time,
    push_arc_hit,
    v_entry_for,
)
from ..ramps import landing_point
from ..trajectory import (
    Difficulty,
    Trajectory,
    unit_direction,
)
from .catcher import _check_catcher
from .constants import _EPS
from .destinations import _check_destinations
from .geom import _corridor_hit, _extra_obstacles, _push_segments, _takeoff
from .model import ReachabilityReport, Violation
from .route import build_route, check_route_requirements
from .rules import _check_push_exit, _check_room_perimeter, _check_teleport_layout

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

    _check_hops(
        platforms,
        segments,
        entry_speed,
        ramp_segments,
        push_segments,
        violations,
        edges,
        platform_boxes,
        extra_boxes,
    )
    _check_ramp_landings(trajectory, segments, platforms, violations, edges)
    _check_push_arcs(trajectory, segments, platforms, extra_boxes, violations, edges)
    volumes, finish, target_node, secret_destinations, zones, tier_platforms = build_route(
        trajectory, platforms, entry_speed, platform_boxes, extra_boxes, violations, edges
    )
    check_route_requirements(platforms, volumes, target_node, secret_destinations, violations, edges)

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


def _check_hops(
    platforms,
    segments,
    entry_speed,
    ramp_segments,
    push_segments,
    violations: List[Violation],
    edges: Dict[int, Set[int]],
    platform_boxes,
    extra_boxes,
) -> None:
    """Rules 1-2: ordinary hops and stepped ascents (reach, corridor, diagonal gap)."""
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


def _check_ramp_landings(
    trajectory: Trajectory,
    segments,
    platforms,
    violations: List[Violation],
    edges: Dict[int, Set[int]],
) -> None:
    """Rule 3 (surf ramps): the landing point keeps ``RAMP_LANDING_MARGIN`` from every edge."""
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


def _check_push_arcs(
    trajectory: Trajectory,
    segments,
    platforms,
    extra_boxes,
    violations: List[Violation],
    edges: Dict[int, Set[int]],
) -> None:
    """Rule 3 (push ascents): the analytic arc lands on the receiver and clears every solid."""
    # --- rule 3: push ascents ---------------------------------------------
    for ascent in trajectory.ascents:
        if ascent.kind != "push" or ascent.shaft_aabb is None:
            continue
        segment = segments[ascent.receiving_segment]
        entry = platforms[segment.start]
        receiver = platforms[segment.end]
        # Bug 5: check the real push arc (analytic speed, tick factor 1.0).  The
        # launch sits on the entry platform top under the shaft centre; the
        # integer speed emitted on the entity (analytic speed times the engine
        # launch margin) is never used here.
        from ..ballistics import push_solution  # noqa: PLC0415 - flat import list above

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
