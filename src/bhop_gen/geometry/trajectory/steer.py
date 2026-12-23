"""Course steering, ramp landing shift, cross-tier clearance and tier plans."""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from functools import lru_cache
from math import ceil
from typing import TYPE_CHECKING, Tuple

from ..aabb import Aabb, Vec2, Vec3, separation

if TYPE_CHECKING:  # ramps imports this module, so the runtime import is local
    from ..ramps import SurfRamp
from .constants import (
    ASCENT_RAMP_STEP_RISE_MAX,
    ASCENT_RAMP_STEPS_MAX,
    CLEARANCE_Z_EPS,
    COURSE_LOOKAHEAD,
    RAMP_EDGE_CLEARANCE,
    TURN_EPS,
)
from .mathutil import _xy_footprints_overlap, _xy_overlap, _z_gap, ray_exit, unit_direction, wrap_angle
from .model import Platform, Trajectory
from .params import TrajectoryParams


def _finalize(trajectory: Trajectory, rng: random.Random) -> Trajectory:
    """Attach the finish platform index and plan secrets (RNG drawn last).

    Called once the main chain is fully generated, so the seeded stream the
    chain consumed is untouched and the golden waves-off hash is preserved.
    """
    from ..secrets import plan_secrets  # local import: secrets imports this module

    finish_platform = len(trajectory.platforms) - 1 if trajectory.params.finish else None
    secrets = plan_secrets(trajectory, rng)
    return replace(trajectory, secrets=secrets, finish_platform=finish_platform)


def _steer_into_course(
    prev: Platform,
    last_heading: float,
    turn: float,
    params: "TrajectoryParams",
    yaw_sign: int = 0,
    yaw_run: int = 0,
) -> Tuple[float, float]:
    """Mirror ``turn`` when the hop would leave ``+-course_soft_limit`` on X or Y.

    Keeps a long course folded around its start so the playable bounds (and
    the room row beside them) stay inside ``WORLD_SAFE_LIMIT``.  The anti-drift
    rule wins: the mirrored turn never makes a third same-direction turn.
    """
    if abs(turn) < TURN_EPS:
        return wrap_angle(last_heading + turn), turn
    heading = wrap_angle(last_heading + turn)
    d = unit_direction(heading)
    px, py = prev.center[0], prev.center[1]
    look = COURSE_LOOKAHEAD
    limit = params.course_soft_limit
    nx, ny = px + d[0] * look, py + d[1] * look
    leaves_x = abs(nx) > limit and abs(nx) > abs(px)
    leaves_y = abs(ny) > limit and abs(ny) > abs(py)
    if leaves_x or leaves_y:
        # Mirror the turn, at the full turn range so a shallow drift is
        # corrected within a few hops instead of many.
        magnitude = max(abs(turn), abs(params.turn[0]), abs(params.turn[1]))
        mirrored = -(magnitude if turn > 0 else -magnitude)
        if yaw_run >= 2 and yaw_sign != 0 and (mirrored > 0) - (mirrored < 0) == yaw_sign:
            return heading, turn
        heading = wrap_angle(last_heading + mirrored)
        turn = wrap_angle(heading - last_heading)
    return heading, turn


def _sample_turn(
    rng: random.Random,
    params: TrajectoryParams,
    forced_flip: bool,
    yaw_sign: int,
    nonzero: bool = False,
) -> float:
    """Draw a turn within ``params.turn`` (optionally excluding zero)."""
    low, high = params.turn
    if forced_flip and yaw_sign > 0 and low <= -TURN_EPS:
        lo, hi = low, 0.0
        if nonzero:
            hi = min(hi, -TURN_EPS)
        return rng.uniform(lo, hi)
    if forced_flip and yaw_sign < 0 and high >= TURN_EPS:
        lo, hi = 0.0, high
        if nonzero:
            lo = max(lo, TURN_EPS)
        return rng.uniform(lo, hi)
    if not nonzero:
        return rng.uniform(low, high)
    pos_ok = high >= TURN_EPS
    neg_ok = low <= -TURN_EPS
    if pos_ok and neg_ok:
        if rng.random() < 0.5:
            return rng.uniform(max(low, TURN_EPS), high)
        return rng.uniform(low, min(high, -TURN_EPS))
    if pos_ok:
        return rng.uniform(max(low, TURN_EPS), high)
    if neg_ok:
        return rng.uniform(low, min(high, -TURN_EPS))
    raise ValueError("turn range has no nonzero turn")


def _ramp_neighbour_ok(ramp_aabb: Aabb, slab: Aabb) -> bool:
    """A wedge next to ``slab`` must never be pinched under/over it.

    When the XY footprints overlap the vertical air has to be at least
    ``RAMP_EDGE_CLEARANCE``; otherwise the free horizontal gap is what matters
    and the caller checks it explicitly.
    """
    if not _xy_footprints_overlap(ramp_aabb, slab):
        return True
    return _z_gap(ramp_aabb, slab) + 1e-6 >= RAMP_EDGE_CLEARANCE


def _ridge_end_distance(
    prev: "Platform",
    ramp: "SurfRamp",
    params: TrajectoryParams,
    length: float | None = None,
    entry_offset: float | None = None,
) -> float:
    """Distance along the travel direction from ``prev`` centre to the wedge far end.

    ``length`` overrides ``params.ramp_length`` for a ramp pair, whose far end is
    one ``pair_length`` past the entry edge; ``entry_offset`` overrides
    ``params.ramp_entry_offset`` (a chute starts flush at the exit edge: ``0``).
    """
    d = unit_direction(ramp.heading)
    exit_dist = ray_exit((prev.size[0] / 2, prev.size[1] / 2), d)
    span = params.ramp_length if length is None else length
    if entry_offset is None:
        return exit_dist + params.ramp_entry_offset + span
    return exit_dist + entry_offset + span


def _landing_shift(
    prev: "Platform",
    ramp: "SurfRamp",
    landing: Vec3,
    landing_half: Vec2,
    params: TrajectoryParams,
    length: float | None = None,
    clearance: float | None = None,
    entry_offset: float | None = None,
) -> float:
    """Forward offset of the landing slab centre past the ballistic landing point.

    The slab's nearest corner must stay at least ``clearance`` (default
    ``RAMP_EDGE_CLEARANCE``; a pair passes ``PAIR_EXIT_CLEARANCE``) beyond
    the wedge far end (so the rider exits the ridge cleanly) while the ballistic
    landing point sits at least ``RAMP_LANDING_MARGIN`` inside the slab.  The
    centre is placed so the near corner is exactly at
    ``wedge_end + RAMP_EDGE_CLEARANCE``; the ramp drop is clamped by
    :func:`_min_ramp_drop` so the landing point keeps its margin.  ``landing_half``
    is the slab's XY half size: a rotated direction sees the slab's leading
    *corner*, not its centre.  ``length`` is the ridge span past the entry edge
    (defaults to ``params.ramp_length``; a pair passes ``pair_length``).
    """
    d = unit_direction(ramp.heading)
    end = _ridge_end_distance(prev, ramp, params, length, entry_offset)
    along = (landing[0] - prev.center[0]) * d[0] + (landing[1] - prev.center[1]) * d[1]
    support = abs(d[0]) * landing_half[0] + abs(d[1]) * landing_half[1]
    landing_exit = ray_exit(landing_half, d)
    edge = RAMP_EDGE_CLEARANCE if clearance is None else clearance
    return end + edge - along + support - landing_exit


def _cross_tier_ok(
    candidate: Aabb,
    tier: int,
    chain: list[Platform],
    platform_tiers: list[int],
    ramp_entries: list[tuple[int, "SurfRamp", int]],
    clearance_z: float,
) -> bool:
    """Reject an item overlapping in XY with another tier closer than ``clearance_z``."""
    for platform, platform_tier in zip(chain, platform_tiers):
        if platform_tier == tier or not _xy_overlap(candidate, platform.aabb):
            continue
        if separation(candidate, platform.aabb)[2] < clearance_z + CLEARANCE_Z_EPS:
            return False
    for _, ramp, ramp_tier in ramp_entries:
        if ramp_tier == tier or not _xy_overlap(candidate, ramp.aabb):
            continue
        if separation(candidate, ramp.aabb)[2] < clearance_z + CLEARANCE_Z_EPS:
            return False
    return True


@dataclass(frozen=True)
class _SegSpec:
    tier: int
    descent: bool
    ascent_kind: str | None = None
    step: int = 0
    steps: int = 0
    drop: float | None = None


@dataclass(frozen=True)
class _TierPlan:
    descent: int
    ascent_kind: str | None
    steps: int


def _ramp_step_bounds(params: TrajectoryParams) -> tuple[int, int]:
    """``(min, max)`` stepped-ramp ascent hops keeping the per-step rise <= 48 u.

    ``push`` is always a single hop.  A stepped ramp needs at least
    ``ceil(ascent_ramp_rise / ASCENT_RAMP_STEP_RISE_MAX)`` hops so no step rises
    more than the constant; the upper bound is ``ASCENT_RAMP_STEPS_MAX``.
    """
    if params.ascent == "push":
        return (1, 1)
    lo = max(2, ceil(params.ascent_ramp_rise / ASCENT_RAMP_STEP_RISE_MAX))
    return (min(lo, ASCENT_RAMP_STEPS_MAX), ASCENT_RAMP_STEPS_MAX)


def _plan_wave_tiers(
    total_segments: int, params: TrajectoryParams, rng: random.Random
) -> list[_TierPlan]:
    """Split ``total_segments`` into tier plans (full tiers first, optional tail)."""
    if total_segments <= 0:
        return []
    lo, hi = params.wave_len  # validated pair when waves are enabled
    steps_lo, steps_hi = _ramp_step_bounds(params)
    sizes = sorted({w + s for w in range(lo, hi + 1) for s in range(steps_lo, steps_hi + 1)})
    min_size = min(sizes)

    @lru_cache(maxsize=None)
    def can(rem: int) -> bool:
        if rem == 0:
            return True
        if rem < 0:
            return False
        return any(rem >= size and can(rem - size) for size in sizes)

    partial = 0
    if not can(total_segments):
        partial = next(
            (p for p in range(1, min_size) if total_segments >= p and can(total_segments - p)),
            total_segments,
        )
    rem = total_segments - partial
    plans: list[_TierPlan] = []
    while rem > 0:
        choices = [
            (w, s)
            for w in range(lo, hi + 1)
            for s in range(steps_lo, steps_hi + 1)
            if w + s <= rem and can(rem - (w + s))
        ]
        choices.sort()
        w, s = rng.choice(choices)
        plans.append(_TierPlan(w, params.ascent, s))
        rem -= w + s
    if partial > 0:
        plans.append(_TierPlan(partial, None, 0))
    return plans


def _flatten_tier_plan(
    plans: list[_TierPlan], params: TrajectoryParams
) -> tuple[tuple[_SegSpec, ...], tuple[tuple[int, ...], ...]]:
    specs: list[_SegSpec] = []
    tier_segments: list[tuple[int, ...]] = []
    index = 0
    for tier_index, plan in enumerate(plans):
        segments: list[int] = []
        for _ in range(plan.descent):
            specs.append(_SegSpec(tier_index, True))
            segments.append(index)
            index += 1
        if plan.ascent_kind is not None:
            if plan.ascent_kind == "push":
                step_drop = -params.ascent_height
            else:
                step_drop = -params.ascent_ramp_rise / plan.steps
            for step in range(plan.steps):
                specs.append(
                    _SegSpec(
                        tier_index,
                        False,
                        plan.ascent_kind,
                        step,
                        plan.steps,
                        step_drop,
                    )
                )
                segments.append(index)
                index += 1
        tier_segments.append(tuple(segments))
    return tuple(specs), tuple(tier_segments)
