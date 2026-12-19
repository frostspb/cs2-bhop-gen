"""Route graph of the validator (rule 4): edges from teleports, the finish and secret rooms."""

from __future__ import annotations

from typing import Dict, List, Set, Tuple

from ..aabb import Vec2
from ..ballistics import REACH_MARGIN, flight_time
from ..trajectory import Trajectory, unit_direction
from .catcher import _EPS, Violation, _finish_zone, _secret_zones, _takeoff, _teleport_volumes
from .check import _corridor_hit
from .geom import _reachable, _support


def build_route(
    trajectory: Trajectory,
    platforms,
    entry_speed,
    platform_boxes,
    extra_boxes,
    violations: List[Violation],
    edges: Dict[int, Set[int]],
):
    """Rule 4 graph: teleport / finish / secret edges; returns the handles the rules below read."""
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

    return volumes, finish, target_node, secret_destinations, zones, tier_platforms


def check_route_requirements(
    platforms,
    volumes,
    target_node,
    secret_destinations: List[Tuple[int, int]],
    violations: List[Violation],
    edges: Dict[int, Set[int]],
) -> None:
    """Rule 4 requirements: the finish is reachable and no teleport destination softlocks."""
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
