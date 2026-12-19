"""Rule 3 (surf ramps): ramp landing-point margins."""

from __future__ import annotations

from typing import Dict, List, Set

from ..ballistics import RAMP_LANDING_MARGIN
from ..ramps import landing_point
from ..trajectory import Trajectory
from .constants import _EPS
from .model import Violation


def _edge_margin(point, box) -> float:
    """Smallest horizontal distance from ``point`` to the XY edges of ``box``."""
    return min(
        point[0] - box.min[0],
        box.max[0] - point[0],
        point[1] - box.min[1],
        box.max[1] - point[1],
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
        margin = _edge_margin(point, landing.aabb)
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
