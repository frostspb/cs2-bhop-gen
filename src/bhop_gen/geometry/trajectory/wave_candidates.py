"""Candidate builders of the wave chain: push receivers, acceptance test, final assembly."""

from __future__ import annotations

import random
from typing import Sequence, Tuple

from ..aabb import Aabb, min_clearance, overlap
from ..ballistics import push_arc_hit, push_solution, solve_push
from .constants import PUSH_RECEIVER_SIZE
from .model import Ascent, Platform, Tier, Trajectory
from .params import TrajectoryParams
from .presets import _push_shaft_gap_pairs
from .steer import _cross_tier_ok, _finalize, _ramp_neighbour_ok


def _push_receiver_options(
    prev: Platform,
    d,
    drop: float,
    heading: float,
    seg_index: int,
    chain,
    base_receiver_size,
) -> list[tuple[Platform, Aabb | None]]:
    """Receiver / shaft pairs for a push ascent, best first; falls back to an unclear arc."""
    axis = 0 if abs(d[0]) >= abs(d[1]) else 1
    sign = 1.0 if d[axis] >= 0.0 else -1.0
    # The directed arc must clear the receiver's near edge: the receiver is a
    # fixed PUSH_RECEIVER_SIZE footprint (a wider base landing does not grow
    # the receiver, keeping higher ascents solvable) and PUSH_EXIT_GAP keeps
    # it off the shaft exit; the dense receiver-clear test below rejects an
    # arc that still clips the near edge.
    receiver_size = (PUSH_RECEIVER_SIZE, PUSH_RECEIVER_SIZE, base_receiver_size[2])
    options: list[tuple[Platform, Aabb | None]] = []
    fallback = None
    for shaft_size, push_gap in _push_shaft_gap_pairs():
        offset = shaft_size / 2.0 + push_gap + receiver_size[axis] / 2.0
        receiver_center_list = [
            prev.center[0],
            prev.center[1],
            prev.center[2] - drop,
        ]
        receiver_center_list[axis] += sign * offset
        receiver_center = (
            receiver_center_list[0],
            receiver_center_list[1],
            receiver_center_list[2],
        )
        shaft_height = receiver_center[2] - receiver_size[2] - prev.center[2]
        if shaft_height <= 0:
            continue
        receiver = Platform(
            index=seg_index + 1,
            center=receiver_center,
            size=receiver_size,
            heading=heading,
            aabb=Aabb.from_center_size(
                (
                    receiver_center[0],
                    receiver_center[1],
                    receiver_center[2] - receiver_size[2] / 2,
                ),
                receiver_size,
            ),
        )
        shaft = Aabb.from_center_size(
            (
                prev.center[0],
                prev.center[1],
                prev.center[2] + shaft_height / 2.0,
            ),
            (shaft_size, shaft_size, shaft_height),
        )
        if shaft.max[2] > receiver.aabb.min[2]:
            # Rounding in prev + (bottom - prev) can overshoot the receiver
            # bottom by an ulp; the shaft top must never sit above it.
            shaft = Aabb(shaft.min, (shaft.max[0], shaft.max[1], receiver.aabb.min[2]))
        launch = (prev.center[0], prev.center[1], prev.center[2])
        solution = solve_push(launch, receiver.aabb, samples=401)
        if solution is None:
            # No allowed apex clearance clears this receiver.
            solution = push_solution(launch, receiver.center[2], receiver.center[:2])
            hit = ("unclear",)
            if fallback is None:
                fallback = (receiver, shaft)
        else:
            hit = push_arc_hit(
                solution,
                [(f"platform {i}", p.aabb) for i, p in enumerate(chain[:-1])],
            )
        if hit is None:
            options.append((receiver, shaft))
        elif fallback is None:
            fallback = (receiver, shaft)
    if not options and fallback is not None:
        options.append(fallback)

    return options


def _platforms_clear(aabb: Aabb, earlier_platforms, clearance: float) -> bool:
    """True when no earlier platform comes closer than ``clearance``."""
    if not earlier_platforms:
        return True

    return min_clearance(aabb, earlier_platforms) >= clearance


def _ramps_clear(aabb: Aabb, earlier_ramps, clearance: float) -> bool:
    """True when no earlier ramp comes closer than ``clearance``."""
    if not earlier_ramps:
        return True

    return min_clearance(aabb, earlier_ramps) >= clearance


def _candidate_solids_clear(
    candidate: Platform,
    candidate_ramp,
    prev: Platform,
    earlier_platforms,
    earlier_ramps,
    clearance: float,
) -> bool:
    """Clearance to the early solids plus an unobstructed ramp neighbour."""
    if not _platforms_clear(candidate.aabb, earlier_platforms, clearance):
        return False
    if not _ramps_clear(candidate.aabb, earlier_ramps, clearance):
        return False
    if candidate_ramp is not None and hasattr(candidate_ramp, "exit_origin"):
        # A U chute starts at the platform exit edge by design: its solids are
        # checked in _chute_hop, so the ramp-neighbour test that applies to
        # single ramps and pairs does not.
        return True
    if candidate_ramp is None:
        return True
    if overlap(candidate.aabb, candidate_ramp.aabb):
        return False

    return _ramp_neighbour_ok(candidate_ramp.aabb, prev.aabb) and _ramp_neighbour_ok(
        candidate_ramp.aabb, candidate.aabb
    )


def _shaft_body_clear(shaft: Aabb, candidate: Platform, candidate_ramp, chain, ramps, shafts) -> bool:
    """True when the shaft column itself intersects no solid."""
    if any(overlap(shaft, p.aabb) for p in chain):
        return False
    if overlap(shaft, candidate.aabb):
        return False
    if any(overlap(shaft, ramp.aabb) for _, ramp in ramps):
        return False
    if candidate_ramp is not None and overlap(shaft, candidate_ramp.aabb):
        return False

    return not any(overlap(shaft, other) for _, other in shafts)


def _shaft_exit_prism(shaft: Aabb, candidate: Platform) -> Aabb:
    """Prism above the shaft exit: the straight-up launch volume."""
    from ..reachability import PUSH_EXIT_CLEARANCE_Z  # local: reachability imports this package

    return Aabb(
        (shaft.min[0], shaft.min[1], shaft.max[2]),
        (
            shaft.max[0],
            shaft.max[1],
            candidate.aabb.max[2] + PUSH_EXIT_CLEARANCE_Z,
        ),
    )


def _shaft_exit_clear(shaft: Aabb, candidate: Platform, candidate_ramp, chain, ramps, shafts) -> bool:
    """The prism above the shaft exit (shaft footprint, up to ``PUSH_EXIT_CLEARANCE_Z``
    above the receiver top) must be free of every solid so the launch leaves cleanly."""
    exit_prism = _shaft_exit_prism(shaft, candidate)
    if any(overlap(exit_prism, p.aabb) for p in chain):
        return False
    if any(overlap(exit_prism, ramp.aabb) for _, ramp in ramps):
        return False
    if candidate_ramp is not None and overlap(exit_prism, candidate_ramp.aabb):
        return False

    return not any(overlap(exit_prism, other) for _, other in shafts)


def _shaft_clear(shaft: Aabb, candidate: Platform, candidate_ramp, chain, ramps, shafts) -> bool:
    """True when the shaft column and its exit prism are both unobstructed."""
    if not _shaft_body_clear(shaft, candidate, candidate_ramp, chain, ramps, shafts):
        return False

    return _shaft_exit_clear(shaft, candidate, candidate_ramp, chain, ramps, shafts)


def _push_arcs_clear(candidate: Platform, candidate_ramp, push_arcs) -> bool:
    """True when no committed push arc player AABB hits the new solids."""
    if not push_arcs:
        return True
    from ..ballistics import push_arc_hit  # local: avoid widening the import surface

    obstacles = [("candidate", candidate.aabb)]
    if candidate_ramp is not None:
        obstacles.append(("ramp", candidate_ramp.aabb))
    return all(
        push_arc_hit(solution, obstacles) is None for _, solution in push_arcs
    )


def _choose_candidate(
    options,
    candidate_ramp,
    prev: Platform,
    tier: int,
    chain,
    platform_tiers,
    ramp_entries,
    ramps,
    shafts,
    params: TrajectoryParams,
    shaft_prisms: Sequence[Tuple[int, Aabb]] = (),
    push_arcs=(),
) -> tuple[Platform, Aabb | None] | None:
    """First option clear of every solid (clearance, cross-tier, shaft exit prism).

    ``shaft_prisms`` holds the exit prisms of the push shafts committed so far.
    They are reserved for the whole run: the prism of a shaft reaches
    ``PUSH_EXIT_CLEARANCE_Z`` above its receiver top, so a later platform or ramp
    inside it would block the launch (``push_exit_blocked``); the placement rules
    must see them, not just the shaft column.
    """
    earlier_platforms = [p.aabb for p in chain[:-1]]
    earlier_ramps = [ramp.aabb for _, ramp in ramps]

    for candidate, shaft in options:
        if not _candidate_solids_clear(
            candidate,
            candidate_ramp,
            prev,
            earlier_platforms,
            earlier_ramps,
            params.clearance,
        ):
            continue
        if not _cross_tier_ok(
            candidate.aabb,
            tier,
            chain,
            platform_tiers,
            ramp_entries,
            params.clearance_z,
        ):
            continue
        if any(overlap(candidate.aabb, other) for _, other in shafts):
            continue
        if candidate_ramp is not None and any(
            overlap(candidate_ramp.aabb, prism) for _, prism in shaft_prisms
        ):
            continue
        if any(overlap(candidate.aabb, prism) for _, prism in shaft_prisms):
            continue
        if not _push_arcs_clear(candidate, candidate_ramp, push_arcs):
            continue
        if shaft is not None and not _shaft_clear(shaft, candidate, candidate_ramp, chain, ramps, shafts):
            continue
        return (candidate, shaft)

    return None


def _assemble_waves(
    chain,
    segments,
    headings,
    ramps,
    shafts,
    plans,
    tier_segments,
    decks,
    checkpoints,
    spawn_count,
    restarts,
    params: TrajectoryParams,
    rng: random.Random,
    pairs=(),
    chutes=(),
) -> Trajectory:
    """Wrap the accepted chain into a :class:`Trajectory` (platform headings, tiers, secrets)."""
    last = len(chain) - 1
    platforms = tuple(
        Platform(index, p.center, p.size, headings[-1] if index == last else headings[index + 1], p.aabb)
        for index, p in enumerate(chain)
    )

    tiers: list[Tier] = []
    shaft_by_segment = dict(shafts)
    for tier_index, plan in enumerate(plans):
        segs = tier_segments[tier_index]
        owned = [i + 1 for i in segs]
        if tier_index == 0:
            owned = [0] + owned
        ascent = None
        if plan.ascent_kind == "push":
            push_segment = segs[-1]
            ascent = Ascent("push", push_segment, push_segment, shaft_by_segment[push_segment])
        elif plan.ascent_kind == "ramp":
            ascent = Ascent("ramp", segs[-plan.steps], segs[-1], None)
        tiers.append(Tier(tier_index, tuple(segs), tuple(owned), ascent))
    if not tiers:
        tiers.append(Tier(0, (), (0,), None))

    bounds = platforms[0].aabb
    for platform in platforms[1:]:
        bounds = bounds.union(platform.aabb)
    for _, ramp in ramps:
        bounds = bounds.union(ramp.aabb)
    for _, pair in pairs:
        bounds = bounds.union(pair.aabb)
    for _, shaft in shafts:
        bounds = bounds.union(shaft)
    return _finalize(
        Trajectory(
            params,
            platforms,
            tuple(segments),
            restarts,
            bounds,
            tuple(ramps),
            decks,
            tuple(tiers),
            checkpoints,
            spawn_count,
            ramp_pairs=tuple(pairs),
            chutes=tuple(chutes),
        ),
        rng,
    )
