"""Rule 3 (ramp pairs): the mirrored crossover and the pair hop landing.

A pair is not listed in ``Trajectory.ramps``: it owns its own checks, all
reported as ``warning`` findings:

* ``ramp_pair_lateral_speed``: the crossover lateral speed stays under
  ``PAIR_LATERAL_SPEED_MAX``.
* ``ramp_pair_face_margin``: the crossover landing point keeps
  ``RAMP_LANDING_MARGIN`` from B's ridge line, its base edge and both ridge ends.
* ``ramp_pair_crossover``: the corridor AABB between the launch point on A's
  ridge top and the crossover point keeps ``params.clearance`` from every platform other than
  the departure and landing platforms, from every other wedge (single ramps and
  both wedges of the other pairs) and from every other solid reported by
  :func:`_extra_obstacles`.  ``_extra_obstacles`` returns only real solids today
  (single ramps, the architecture base slab and support columns, never teleport
  trigger volumes), so every entry is enforced at the full ``params.clearance``
  (single ramps are already covered by the wedge loop and skipped by label).
* ``ramp_pair_landing_margin``: the ballistic hop from B's ridge-top far end
  lands at least ``RAMP_LANDING_MARGIN`` inside the landing platform edges.
* ``pair_exit_height``: the landing platform top sits exactly
  ``PAIR_EXIT_HEIGHT`` below the pair's actual exit z.
"""

from __future__ import annotations

from typing import Dict, List, Set

from ..aabb import min_clearance
from ..ballistics import RAMP_LANDING_MARGIN
from ..ramp_pair import PAIR_EXIT_HEIGHT, PAIR_LATERAL_SPEED_MAX, RampPair
from ..ramps import landing_point
from ..trajectory import Trajectory, pair_exit_origin
from .check_ramps import _edge_margin
from .constants import _EPS
from .geom import _extra_obstacles
from .model import Violation


def _face_margin(pair: RampPair, point) -> float:
    """Smallest distance (u) from ``point`` to B's ridge line, base edge or ridge ends."""
    wedge = pair.second
    rx, ry = wedge.ridge_dir
    bx, by = wedge.base_dir
    half_w = wedge.base_width / 2.0
    half_l = wedge.length / 2.0
    start_x = wedge.center[0] - bx * half_w - rx * half_l
    start_y = wedge.center[1] - by * half_w - ry * half_l
    dx, dy = point[0] - start_x, point[1] - start_y
    lateral = dx * bx + dy * by
    along = dx * rx + dy * ry
    return min(lateral, wedge.base_width - lateral, along, wedge.length - along)


def _crossover_obstacle(
    pair: RampPair,
    trajectory: Trajectory,
    ignored_platforms: tuple[int, ...],
    launch: str,
) -> str | None:
    """Label of the first solid closer than ``params.clearance`` to the corridor, or None."""
    clearance = trajectory.params.clearance
    corridor = pair.corridor_aabb(trajectory.params.ramp_entry_speed, launch)
    for platform in trajectory.platforms:
        if platform.index in ignored_platforms:
            continue
        if min_clearance(corridor, [platform.aabb]) < clearance:
            return f"platform {platform.index}"
    for index, wedge in trajectory.ramp_solids:
        if wedge in pair.ramps:
            continue  # the pair's own two wedges
        if min_clearance(corridor, [wedge.aabb]) < clearance:
            return f"ramp on segment {index}"
    for label, box in _extra_obstacles(trajectory):
        if label == "ramp":
            continue  # single ramps are covered by the wedge loop above
        if min_clearance(corridor, [box]) < clearance:
            return label
    return None


def _check_ramp_pairs(
    trajectory: Trajectory,
    segments,
    platforms,
    violations: List[Violation],
    edges: Dict[int, Set[int]],
) -> None:
    """Rule 3 (ramp pairs): crossover speed, face/corridor margins and the hop landing."""
    # --- rule 3: mirrored surf ramp pairs ----------------------------------
    params = trajectory.params
    for index, pair in trajectory.ramp_pairs:
        segment = segments[index]
        departure = platforms[segment.start]
        landing = platforms[segment.end]
        # Sweep both launches: the middle of A (the intended crossover) and A's
        # far end (a late rider must still land on B's face, not fall off).
        for launch in ("mid", "late"):
            cross = pair.crossover(params.ramp_entry_speed, launch)
            if cross.lateral_speed > PAIR_LATERAL_SPEED_MAX + _EPS:
                violations.append(
                    Violation(
                        "ramp_pair_lateral_speed",
                        index,
                        (
                            f"segment {index}: ramp pair {launch} crossover lateral speed "
                            f"{cross.lateral_speed:.1f} > {PAIR_LATERAL_SPEED_MAX:.0f}"
                        ),
                        {
                            "lateral_speed": cross.lateral_speed,
                            "max": PAIR_LATERAL_SPEED_MAX,
                            "launch": launch,
                        },
                        severity="warning",
                    )
                )
            face_margin = _face_margin(pair, cross.point)
            if face_margin < RAMP_LANDING_MARGIN - _EPS:
                violations.append(
                    Violation(
                        "ramp_pair_face_margin",
                        index,
                        (
                            f"segment {index}: ramp pair {launch} crossover point has "
                            f"{face_margin:.1f} u face margin (< {RAMP_LANDING_MARGIN:.0f})"
                        ),
                        {
                            "margin": face_margin,
                            "point": cross.point,
                            "second": pair.second,
                            "launch": launch,
                        },
                        severity="warning",
                    )
                )
            hit = _crossover_obstacle(
                pair,
                trajectory,
                (segment.start, segment.end),
                launch,
            )
            if hit is not None:
                violations.append(
                    Violation(
                        "ramp_pair_crossover",
                        index,
                        (
                            f"segment {index}: ramp pair {launch} crossover corridor hits {hit} "
                            f"closer than clearance {params.clearance:.0f}"
                        ),
                        {
                            "obstacle": hit,
                            "clearance": params.clearance,
                            "point": cross.point,
                            "launch": launch,
                        },
                        severity="warning",
                    )
                )
        exit_z = pair.exit_point()[2]
        exit_height = exit_z - landing.center[2]
        if abs(exit_height - PAIR_EXIT_HEIGHT) > _EPS:
            violations.append(
                Violation(
                    "pair_exit_height",
                    index,
                    (
                        f"segment {index}: landing top is {exit_height:.1f} u below the "
                        f"pair exit z (expected {PAIR_EXIT_HEIGHT:.0f})"
                    ),
                    {
                        "exit_z": exit_z,
                        "landing_top": landing.center[2],
                        "actual": exit_height,
                        "expected": PAIR_EXIT_HEIGHT,
                    },
                    severity="warning",
                )
            )
        target_z = departure.center[2] - segment.drop
        hop = landing_point(
            pair_exit_origin(pair),
            pair.exit_velocity(params.ramp_entry_speed),
            target_z=target_z,
        )
        hop_margin = _edge_margin(hop, landing.aabb)
        if hop_margin < RAMP_LANDING_MARGIN - _EPS:
            violations.append(
                Violation(
                    "ramp_pair_landing_margin",
                    index,
                    (
                        f"segment {index}: ramp pair landing point has {hop_margin:.1f} u edge "
                        f"margin (< {RAMP_LANDING_MARGIN:.0f})"
                    ),
                    {
                        "margin": hop_margin,
                        "landing": hop,
                        "platform": landing.index,
                        "drop": segment.drop,
                    },
                    severity="warning",
                )
            )
        edges[segment.start].add(segment.end)
