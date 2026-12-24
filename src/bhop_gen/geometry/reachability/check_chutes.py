"""Rule 3 (chute descents): the U trough of three inclined brushes and landing slab.

A chute is not listed in ``Trajectory.ramps``; it owns its own all-``warning``
checks: ``chute_geometry`` (one flat inclined floor of width
``CHUTE_FLOOR_WIDTH`` and two straight side walls of height
``CHUTE_WALL_HEIGHT`` on both floor edges, all sharing the derived pitch
``atan(CHUTE_DROP / CHUTE_LENGTH)`` and outer width ``CHUTE_WIDTH``),
``chute_entry_misaligned`` (entry flush with the departure exit edge and top),
``chute_exit_misaligned`` (receiver top ``CHUTE_EXIT_DROP`` below the exit edge
and its near edge ``CHUTE_EXIT_CLEARANCE`` past the chute far edge),
``chute_exit_speed`` (horizontal exit speed in ``(0, CHUTE_EXIT_SPEED_MAX]``),
``chute_corridor_blocked`` (the entry corridor hits no other solid) and
``chute_landing_margin`` (the ballistic hop from the floor exit edge lands
``RAMP_LANDING_MARGIN`` inside the receiver).
"""

from __future__ import annotations

from math import atan2, degrees, hypot, radians, tan
from typing import Dict, List, Set

from ..aabb import Aabb, overlap
from ..ballistics import PLAYER_SIZE, RAMP_LANDING_MARGIN
from ..chute import (
    CHUTE_DROP,
    CHUTE_EXIT_CLEARANCE,
    CHUTE_EXIT_DROP,
    CHUTE_FLOOR_THICKNESS,
    CHUTE_FLOOR_WIDTH,
    CHUTE_LENGTH,
    CHUTE_PITCH_DEG,
    CHUTE_WALL_HEIGHT,
    CHUTE_WALL_THICKNESS,
    CHUTE_WIDTH,
    Chute,
    ChuteBrush,
)
from ..ramps import landing_point
from ..trajectory import Trajectory
from .check_ramps import _edge_margin
from .constants import _EPS
from .geom import _extra_obstacles
from .model import Violation

#: Validator cap on the chute horizontal exit speed (u/s).  The full-drop U
#: trough gives a noticeable boost: at the ordinary-hop presets (245..315) it
#: exits at ~604..648 u/s, versus ~335 for a single ramp and ~466 for a pair;
#: 660 keeps head room above that boost.
CHUTE_EXIT_SPEED_MAX: float = 660.0

#: Horizontal depth of the entry-mouth corridor swept for obstacles.
_ENTRY_CORRIDOR_RUN: float = 32.0


def _warn(violations, code, index, message, **data) -> None:
    """Append a ``warning`` :class:`Violation` (the chute codes never block)."""
    violations.append(Violation(code, index, message, data, severity="warning"))


def _span_local(vector, d) -> tuple[float, float, float]:
    """Brush span in ``(along, left, z)`` coordinates of the chute frame."""
    left = (-d[1], d[0])
    return (
        vector[0] * d[0] + vector[1] * d[1],
        vector[0] * left[0] + vector[1] * left[1],
        vector[2],
    )


def _point_local(point, origin, d) -> tuple[float, float, float]:
    """Point offset from ``origin`` in ``(along, left, z)`` coordinates."""
    left = (-d[1], d[0])
    ox, oy = point[0] - origin[0], point[1] - origin[1]
    return (ox * d[0] + oy * d[1], ox * left[0] + oy * left[1], point[2] - origin[2])


def _close(a: float, b: float, tol: float = 1e-6) -> bool:
    return abs(a - b) <= tol


def _floor_error(brush: ChuteBrush, lateral, vertical, center) -> str | None:
    """First broken invariant of the floor brush (local frame), or ``None``."""
    if abs(lateral[0]) > _EPS or not _close(abs(lateral[1]), CHUTE_FLOOR_WIDTH):
        return f"floor width {abs(lateral[1]):.3f} != {CHUTE_FLOOR_WIDTH:.0f}"
    if not _close(vertical[2], CHUTE_FLOOR_THICKNESS):
        return f"floor thickness {vertical[2]:.3f} != {CHUTE_FLOOR_THICKNESS:.0f}"
    mid_top_z = -CHUTE_DROP / 2.0
    if not _close(center[1], 0.0) or not _close(center[2], mid_top_z - CHUTE_FLOOR_THICKNESS / 2.0):
        return "floor is not centred below the entry-to-exit top line"
    # The top face entry/exit corners sit flush on the required line.
    top_z = center[2] + vertical[2] / 2.0
    if not _close(top_z - brush.along[2] / 2.0, 0.0):
        return "floor entry edge is not flush with the chute entry"
    if not _close(top_z + brush.along[2] / 2.0, -CHUTE_DROP):
        return "floor exit edge does not sit CHUTE_DROP below the entry"
    return None


def _wall_error(role: str, lateral, vertical, center) -> str | None:
    """First broken invariant of a side wall brush (local frame), or ``None``."""
    if abs(lateral[0]) > _EPS or not _close(abs(lateral[1]), CHUTE_WALL_THICKNESS):
        return f"{role} lateral span {abs(lateral[1]):.3f} != {CHUTE_WALL_THICKNESS:.0f}"
    if not _close(vertical[2], CHUTE_WALL_HEIGHT):
        return f"{role} height {vertical[2]:.3f} != {CHUTE_WALL_HEIGHT:.0f}"
    sign = 1.0 if role == "wall_left" else -1.0
    offset = sign * (CHUTE_FLOOR_WIDTH + CHUTE_WALL_THICKNESS) / 2.0
    if not _close(center[1], offset):
        return f"{role} sits at lateral {center[1]:.3f} (expected {offset:.3f})"
    if not _close(center[2], -CHUTE_DROP / 2.0 + CHUTE_WALL_HEIGHT / 2.0):
        return f"{role} does not start on the floor top edge"
    return None


def _brush_geometry_error(brush: ChuteBrush, role: str, entry, d) -> str | None:
    """First broken invariant of one chute brush, or ``None``."""
    if brush.role != role:
        return f"brush role {brush.role!r} (expected {role!r})"
    along = _span_local(brush.along, d)
    lateral = _span_local(brush.lateral, d)
    vertical = _span_local(brush.vertical, d)
    center = _point_local(brush.center, entry, d)
    if not (_close(along[0], CHUTE_LENGTH) and _close(along[1], 0.0)
            and _close(along[2], -CHUTE_DROP)):
        return f"{role} along span {along!r} does not run {CHUTE_LENGTH:.0f} u, -{CHUTE_DROP:.0f} u"
    if not _close(along[2] / along[0], -tan(radians(CHUTE_PITCH_DEG))):
        return f"{role} pitch deviates from {CHUTE_PITCH_DEG:.4f} deg"
    if not (_close(lateral[2], 0.0) and _close(vertical[0], 0.0)
            and _close(vertical[1], 0.0) and vertical[2] > 0.0):
        return f"{role} frame is not upright"
    if not _close(center[0], CHUTE_LENGTH / 2.0):
        return f"{role} does not span the chute entry edge to exit edge"
    if role == "floor":
        return _floor_error(brush, lateral, vertical, center)
    return _wall_error(role, lateral, vertical, center)


def _u_geometry(chute: Chute) -> str | None:
    """First broken U-trough invariant, or ``None`` when clean."""
    if not 22.0 <= CHUTE_PITCH_DEG <= 25.0:
        return f"pitch {CHUTE_PITCH_DEG:.3f} deg outside 22..25"
    if not _close(degrees(atan2(CHUTE_DROP, CHUTE_LENGTH)), CHUTE_PITCH_DEG):
        return "CHUTE_PITCH_DEG is not atan(CHUTE_DROP / CHUTE_LENGTH)"
    if not _close(CHUTE_LENGTH * tan(radians(CHUTE_PITCH_DEG)), CHUTE_DROP):
        return "pitch does not reproduce CHUTE_DROP"
    if not _close(CHUTE_WIDTH, CHUTE_FLOOR_WIDTH + 2.0 * CHUTE_WALL_THICKNESS):
        return "outer width is not floor width plus two wall thicknesses"
    if not _close(chute.entry[2] - chute.exit_point()[2], CHUTE_DROP):
        return f"trough drop {chute.entry[2] - chute.exit_point()[2]:.3f} != {CHUTE_DROP:.0f}"
    brushes = chute.brushes
    if len(brushes) != 3 or tuple(b.role for b in brushes) != ("floor", "wall_left", "wall_right"):
        return "chute must consist of exactly the floor and two side walls"
    entry, d = chute.entry, chute.travel
    for brush in brushes:
        error = _brush_geometry_error(brush, brush.role, entry, d)
        if error is not None:
            return error
    # Walls run parallel to the floor and have no wedge: outer footprint width.
    if not _close(hypot(*(chute.footprint[0][i] - chute.footprint[1][i] for i in (0, 1))), CHUTE_WIDTH):
        return f"footprint width deviates from {CHUTE_WIDTH:.0f}"
    return None


def _in_xy(box: Aabb, point) -> bool:
    """True when ``point`` falls inside ``box``'s XY projection (inclusive)."""
    return (box.min[0] - _EPS <= point[0] <= box.max[0] + _EPS
            and box.min[1] - _EPS <= point[1] <= box.max[1] + _EPS)


def _entry_misaligned(chute: Chute, departure) -> str | None:
    """First entry-misalignment, or ``None`` when the chute starts at the exit edge."""
    if abs(departure.center[2] - chute.entry[2]) > _EPS:
        return f"departure top {departure.center[2]:.1f} != chute entry {chute.entry[2]:.1f}"
    d, entry = chute.travel, chute.entry
    ahead = (entry[0] + d[0], entry[1] + d[1])
    behind = (entry[0] - d[0], entry[1] - d[1])
    if not _in_xy(departure.aabb, behind) or _in_xy(departure.aabb, ahead):
        return "chute entry does not start on the departure exit edge"
    return None


def _exit_misaligned(chute: Chute, receiver) -> str | None:
    """First exit-misalignment, or ``None`` when aligned."""
    exit_point, d = chute.exit_point(), chute.travel
    expected_top = exit_point[2] - CHUTE_EXIT_DROP
    if abs(receiver.center[2] - expected_top) > _EPS:
        return (f"receiver top {receiver.center[2]:.1f} != chute exit edge "
                f"{exit_point[2]:.1f} - {CHUTE_EXIT_DROP:.0f}")
    half = (receiver.size[0] / 2.0, receiver.size[1] / 2.0)
    support = abs(d[0]) * half[0] + abs(d[1]) * half[1]
    along = ((receiver.center[0] - chute.entry[0]) * d[0]
             + (receiver.center[1] - chute.entry[1]) * d[1])
    gap = along - support - chute.extent
    if abs(gap - CHUTE_EXIT_CLEARANCE) > 1e-3:
        return (f"receiver near edge {gap:.1f} u past the chute far edge "
                f"(expected {CHUTE_EXIT_CLEARANCE:.0f})")
    return None


def _entry_corridor(chute: Chute, prev_top: float) -> Aabb:
    """AABB of the entry mouth corridor: entry edge forward ``_ENTRY_CORRIDOR_RUN``."""
    entry, d = chute.entry, chute.travel
    left = (-d[1], d[0])
    half = CHUTE_WIDTH / 2.0
    run = _ENTRY_CORRIDOR_RUN
    corners = []
    for base in (entry, (entry[0] + d[0] * run, entry[1] + d[1] * run)):
        for sign in (-1.0, 1.0):
            corners.append((base[0] + left[0] * half * sign, base[1] + left[1] * half * sign))
    xs = [corner[0] for corner in corners]
    ys = [corner[1] for corner in corners]
    return Aabb((min(xs), min(ys), entry[2]), (max(xs), max(ys), prev_top + PLAYER_SIZE[2]))


def _corridor_obstacle(
    trajectory: Trajectory, corridor: Aabb, index: int, chute: Chute, ignored
) -> str | None:
    """Label of the first solid overlapping the entry corridor, or ``None``."""
    for platform in trajectory.platforms:
        if platform.index in ignored:
            continue
        if overlap(corridor, platform.aabb):
            return f"platform {platform.index}"
    for seg_index, solid in trajectory.ramp_solids:
        if solid is chute:  # the chute's own three brushes are clearance solids
            continue
        if overlap(corridor, solid.aabb):
            return f"ramp on segment {seg_index}"
    for other_index, other in trajectory.chutes:
        if other_index != index and overlap(corridor, other.aabb):
            return f"chute on segment {other_index}"
    for label, box in _extra_obstacles(trajectory):
        if label != "ramp" and overlap(corridor, box):
            return label
    return None


def _check_chutes(trajectory: Trajectory, violations: List[Violation], edges: Dict[int, Set[int]]) -> None:
    """Rule 3 (chute descents): U geometry, entry/exit, speed, landing and corridor."""
    params = trajectory.params
    for index, chute in trajectory.chutes:
        segment = trajectory.segments[index]
        edges[segment.start].add(segment.end)  # rule 3 owns the gap; the hop rule skips it
        departure = trajectory.platforms[segment.start]
        receiver = trajectory.platforms[segment.end]

        geometry = _u_geometry(chute)
        if geometry is not None:
            _warn(violations, "chute_geometry", index,
                  f"segment {index}: chute {geometry}", chute=chute)
        entry = _entry_misaligned(chute, departure)
        if entry is not None:
            _warn(violations, "chute_entry_misaligned", index,
                  f"segment {index}: chute {entry}", entry=chute.entry, departure=departure.index)
        misaligned = _exit_misaligned(chute, receiver)
        if misaligned is not None:
            _warn(violations, "chute_exit_misaligned", index,
                  f"segment {index}: chute {misaligned}",
                  exit=chute.exit_point(), receiver=receiver.index)
        velocity = chute.exit_velocity(params.v_entry)
        speed = hypot(velocity[0], velocity[1])
        if speed <= 0.0 or speed > CHUTE_EXIT_SPEED_MAX + _EPS:
            _warn(violations, "chute_exit_speed", index,
                  f"segment {index}: chute horizontal exit speed {speed:.1f} "
                  f"outside (0, {CHUTE_EXIT_SPEED_MAX:.0f}]",
                  speed=speed, max=CHUTE_EXIT_SPEED_MAX)
        target_z = chute.exit_point()[2] - CHUTE_EXIT_DROP
        landing = landing_point(chute.exit_origin(), velocity, target_z=target_z)
        margin = _edge_margin(landing, receiver.aabb)
        if margin < RAMP_LANDING_MARGIN - _EPS:
            _warn(violations, "chute_landing_margin", index,
                  f"segment {index}: chute landing point has {margin:.1f} u edge margin "
                  f"(< {RAMP_LANDING_MARGIN:.0f})",
                  margin=margin, landing=landing, platform=receiver.index, drop=segment.drop)
        corridor = _entry_corridor(chute, departure.center[2])
        hit = _corridor_obstacle(
            trajectory, corridor, index, chute, (segment.start, segment.end)
        )
        if hit is not None:
            _warn(violations, "chute_corridor_blocked", index,
                  f"segment {index}: chute entry corridor overlaps {hit}",
                  obstacle=hit, corridor=corridor)
