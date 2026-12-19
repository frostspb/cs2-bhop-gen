"""Rule 3 (chute descents): the sloped slab, its curbs and the abutting receiver.

A chute is not listed in ``Trajectory.ramps``; it owns its own all-``warning``
checks: ``chute_curb_geometry`` (curb faces stay ``CHUTE_CURB_HEIGHT`` above the
slab face at the start/mid/end travel offsets and their inner edges sit
``CHUTE_WIDTH / 2`` from the slab centre line), ``chute_exit_misaligned``
(receiver top matches the exit height and its AABB starts at the exit point along
``travel``), ``chute_exit_speed`` (horizontal exit speed in
``(0, CHUTE_EXIT_SPEED_MAX]``) and ``chute_corridor_blocked`` (the entry corridor
from the departure edge to the ridge line hits no other solid).
"""

from __future__ import annotations

from math import hypot
from typing import Dict, List, Set

from ..aabb import Aabb, Vec3, overlap
from ..ballistics import PLAYER_SIZE
from ..chute import CHUTE_CURB_HEIGHT, CHUTE_CURB_WIDTH, CHUTE_ENTRY_GAP, CHUTE_WIDTH, Chute
from ..trajectory import Trajectory
from .constants import _EPS
from .geom import _extra_obstacles
from .model import Violation

#: Validator cap on the chute horizontal exit speed (u/s); a 50 deg chute at the
#: hard entry speed leaves the lip at ~243 u/s, so 320 keeps real head room.
CHUTE_EXIT_SPEED_MAX: float = 320.0


def _warn(violations, code, index, message, **data) -> None:
    """Append a ``warning`` :class:`Violation` (the chute codes never block)."""
    violations.append(Violation(code, index, message, data, severity="warning"))


def _face_z(ramp, point_xy) -> float:
    """z of ``ramp``'s surf plane above the world XY point ``point_xy``."""
    ridge = ramp.vertices()[0]
    bx, by = ramp.base_dir
    along = (point_xy[0] - ridge[0]) * bx + (point_xy[1] - ridge[1]) * by
    return ridge[2] - (along / ramp.base_width) * ramp.height


def _curb_geometry(chute: Chute) -> str | None:
    """First broken curb invariant, or ``None`` when clean."""
    slab, travel = chute.slab, chute.travel
    for offset in (0.0, slab.base_width / 2.0, slab.base_width):
        point = (chute.entry[0] + travel[0] * offset, chute.entry[1] + travel[1] * offset)
        slab_z = _face_z(slab, point)
        for curb in chute.curbs:
            rise = _face_z(curb, point) - slab_z
            if abs(rise - CHUTE_CURB_HEIGHT) > _EPS:
                return (f"curb face {rise:.3f} u above the slab (expected "
                        f"{CHUTE_CURB_HEIGHT:.0f}) at travel offset {offset:.1f}")
    rx, ry = slab.ridge_dir
    for curb in chute.curbs:
        lateral = (curb.center[0] - chute.entry[0]) * rx + (curb.center[1] - chute.entry[1]) * ry
        inner = abs(lateral) - CHUTE_CURB_WIDTH / 2.0
        if abs(inner - CHUTE_WIDTH / 2.0) > _EPS:
            return (f"curb inner edge {inner:.3f} u from the slab centre line "
                    f"(expected {CHUTE_WIDTH / 2.0:.0f})")
    return None


def _in_xy(box: Aabb, point: Vec3) -> bool:
    """True when ``point`` falls inside ``box``'s XY projection (inclusive)."""
    return (box.min[0] - _EPS <= point[0] <= box.max[0] + _EPS
            and box.min[1] - _EPS <= point[1] <= box.max[1] + _EPS)


def _exit_misaligned(chute: Chute, receiver) -> str | None:
    """First exit-misalignment, or ``None`` when aligned."""
    exit_point, travel = chute.exit_point(), chute.travel
    if abs(receiver.center[2] - exit_point[2]) > _EPS:
        return f"receiver top {receiver.center[2]:.1f} != chute exit {exit_point[2]:.1f}"
    ahead = (exit_point[0] + travel[0], exit_point[1] + travel[1])
    behind = (exit_point[0] - travel[0], exit_point[1] - travel[1])
    if not _in_xy(receiver.aabb, ahead) or _in_xy(receiver.aabb, behind):
        return "receiver AABB does not start at the exit point along travel"
    return None


def _entry_corridor(chute: Chute, prev_top: float) -> Aabb:
    """AABB from the departure edge to the ridge line: gap long, width wide."""
    entry, travel = chute.entry, chute.travel
    rx, ry = chute.slab.ridge_dir
    half = CHUTE_WIDTH / 2.0
    start = (entry[0] - travel[0] * CHUTE_ENTRY_GAP, entry[1] - travel[1] * CHUTE_ENTRY_GAP)
    pairs = (start, (entry[0], entry[1]))
    xs = [x + rx * half * sign for x, _ in pairs for sign in (1.0, -1.0)]
    ys = [y + ry * half * sign for _, y in pairs for sign in (1.0, -1.0)]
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
        if solid is chute:  # the chute's own wedges are listed as clearance solids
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
    """Rule 3 (chute descents): curb geometry, exit alignment/speed and corridor."""
    params = trajectory.params
    for index, chute in trajectory.chutes:
        segment = trajectory.segments[index]
        edges[segment.start].add(segment.end)  # rule 3 owns the gap; the hop rule skips it
        departure = trajectory.platforms[segment.start]
        receiver = trajectory.platforms[segment.end]

        geometry = _curb_geometry(chute)
        if geometry is not None:
            _warn(violations, "chute_curb_geometry", index,
                  f"segment {index}: chute {geometry}", chute=chute)
        misaligned = _exit_misaligned(chute, receiver)
        if misaligned is not None:
            _warn(violations, "chute_exit_misaligned", index,
                  f"segment {index}: chute {misaligned}",
                  exit=chute.exit_point(), receiver=receiver.index)
        velocity = chute.exit_velocity(params.ramp_entry_speed)
        speed = hypot(velocity[0], velocity[1])
        if speed <= 0.0 or speed > CHUTE_EXIT_SPEED_MAX + _EPS:
            _warn(violations, "chute_exit_speed", index,
                  f"segment {index}: chute horizontal exit speed {speed:.1f} "
                  f"outside (0, {CHUTE_EXIT_SPEED_MAX:.0f}]",
                  speed=speed, max=CHUTE_EXIT_SPEED_MAX)
        corridor = _entry_corridor(chute, departure.center[2])
        hit = _corridor_obstacle(
            trajectory, corridor, index, chute, (segment.start, segment.end)
        )
        if hit is not None:
            _warn(violations, "chute_corridor_blocked", index,
                  f"segment {index}: chute entry corridor overlaps {hit}",
                  obstacle=hit, corridor=corridor)
