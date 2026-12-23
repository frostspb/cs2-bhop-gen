"""Rule 3 (chute descents): the two opposed pitched wedges and the landing slab.

A chute is not listed in ``Trajectory.ramps``; it owns its own all-``warning``
checks: ``chute_wedge_geometry`` (two V wedges with ridges at
``+/- CHUTE_WIDTH / 2``, base edges meeting on the axis at the entry and exit,
ridge tops flush with the entry and the valley exit ``CHUTE_DROP`` below it),
``chute_entry_misaligned`` (entry sits on the departure exit edge and top),
``chute_exit_misaligned`` (receiver top matches the valley exit and its near
edge sits ``CHUTE_EXIT_CLEARANCE`` past the chute far edge), ``chute_exit_speed``
(horizontal exit speed in ``(0, CHUTE_EXIT_SPEED_MAX]``) and
``chute_corridor_blocked`` (the entry corridor hits no other solid),
``chute_landing_margin`` (the ballistic hop from the ridge-top far end lands
``RAMP_LANDING_MARGIN`` inside the receiver).
"""

from __future__ import annotations

from math import cos, hypot, radians, tan
from typing import Dict, List, Set

from ..aabb import Aabb, overlap
from ..ballistics import PLAYER_SIZE, RAMP_LANDING_MARGIN
from ..chute import (
    CHUTE_DROP,
    CHUTE_EXIT_CLEARANCE,
    CHUTE_WEDGE_WIDTH,
    CHUTE_WIDTH,
    Chute,
)
from ..ramps import landing_point
from ..trajectory import Trajectory
from .check_ramps import _edge_margin
from .constants import _EPS
from .geom import _extra_obstacles
from .model import Violation

#: Validator cap on the chute horizontal exit speed (u/s).  The V chute is
#: meant to give a noticeable boost above a normal ramp: the ridge-drop model
#: exits at ~547 u/s at the 50 deg presets (entry 380), versus ~335 for a single
#: ramp and ~466 for a pair; 600 keeps head room above that boost.
CHUTE_EXIT_SPEED_MAX: float = 600.0


def _warn(violations, code, index, message, **data) -> None:
    """Append a ``warning`` :class:`Violation` (the chute codes never block)."""
    violations.append(Violation(code, index, message, data, severity="warning"))


def _face_z(ramp, point_xy) -> float:
    """z of ``ramp``'s surf plane (ridge top to base edge) above the XY ``point_xy``."""
    r0, r1, b0 = ramp.vertices()[:3]
    ux, uy, uz = r1[0] - r0[0], r1[1] - r0[1], r1[2] - r0[2]
    vx, vy, vz = b0[0] - r0[0], b0[1] - r0[1], b0[2] - r0[2]
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    return r0[2] - (nx * (point_xy[0] - r0[0]) + ny * (point_xy[1] - r0[1])) / nz


def _v_geometry(chute: Chute) -> str | None:
    """First broken V-wedge invariant, or ``None`` when clean."""
    entry, exit_point, d = chute.entry, chute.exit_point(), chute.travel
    right = (d[1], -d[0])
    half = CHUTE_WIDTH / 2.0
    entry_run = chute.entry_run
    ridge_mid_z = entry[2]
    for side, ramp in zip((-1, 1), chute.ramps):
        if ramp.side != side:
            return f"wedge side {ramp.side} (expected {side})"
        if abs(ramp.base_width - CHUTE_WEDGE_WIDTH) > _EPS:
            return f"wedge base width {ramp.base_width:.3f} != {CHUTE_WEDGE_WIDTH:.0f}"
        if abs(ramp.length - chute.ridge_length) > 1e-6:
            return f"wedge length {ramp.length:.3f} != {chute.ridge_length:.3f}"
        if abs(ramp.pitch_deg - chute.pitch_deg) > 1e-6:
            return f"wedge pitch {ramp.pitch_deg:.3f} != {chute.pitch_deg:.3f}"
        height = CHUTE_WEDGE_WIDTH * tan(radians(chute.slope_deg))
        ridge_start, _, base_start, base_end = ramp.vertices()[:4]
        for label, got, want in (
            ("ridge start", ridge_start,
             (entry[0] + d[0] * entry_run + right[0] * side * half,
              entry[1] + d[1] * entry_run + right[1] * side * half, ridge_mid_z)),
            ("base start", base_start, (entry[0], entry[1], entry[2] - height * cos(radians(chute.pitch_deg)))),
            ("base end", base_end, exit_point),
        ):
            if any(abs(got[i] - want[i]) > 1e-6 for i in range(3)):
                return f"{label} {tuple(round(v, 3) for v in got)} != expected"
    if abs((chute.entry[2] - chute.exit_point()[2]) - CHUTE_DROP) > 1e-6:
        return f"valley drop {chute.entry[2] - chute.exit_point()[2]:.3f} != {CHUTE_DROP:.0f}"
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
    if abs(receiver.center[2] - exit_point[2]) > _EPS:
        return f"receiver top {receiver.center[2]:.1f} != chute exit {exit_point[2]:.1f}"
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
    """AABB of the entry corridor: entry edge to the near ridge-top ends."""
    entry, d = chute.entry, chute.travel
    left = (-d[1], d[0])
    half = CHUTE_WIDTH / 2.0
    run = chute.entry_run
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
    """Rule 3 (chute descents): V geometry, entry/exit, speed, landing and corridor."""
    params = trajectory.params
    for index, chute in trajectory.chutes:
        segment = trajectory.segments[index]
        edges[segment.start].add(segment.end)  # rule 3 owns the gap; the hop rule skips it
        departure = trajectory.platforms[segment.start]
        receiver = trajectory.platforms[segment.end]

        geometry = _v_geometry(chute)
        if geometry is not None:
            _warn(violations, "chute_wedge_geometry", index,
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
        velocity = chute.exit_velocity(params.ramp_entry_speed)
        speed = hypot(velocity[0], velocity[1])
        if speed <= 0.0 or speed > CHUTE_EXIT_SPEED_MAX + _EPS:
            _warn(violations, "chute_exit_speed", index,
                  f"segment {index}: chute horizontal exit speed {speed:.1f} "
                  f"outside (0, {CHUTE_EXIT_SPEED_MAX:.0f}]",
                  speed=speed, max=CHUTE_EXIT_SPEED_MAX)
        target_z = departure.center[2] - segment.drop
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
