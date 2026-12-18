"""Seeded platform-chain trajectory generator.

Tier waves (Stage 3.2a)
-----------------------
When ``TrajectoryParams.wave_len`` is enabled the map is a sequence of tiers:
every complete tier descends for ``wave_len`` ordinary segments and then raises
the player back to the next tier height with an :class:`Ascent`.

* ``ascent="push"`` reserves a vertical shaft centred over the entry
  platform; the receiving platform is shifted forward along the departure
  heading so its near edge keeps ``PUSH_EXIT_GAP`` from the shaft footprint
  (it must never cover the shaft exit).  The shaft AABB (entry top to receiver
  bottom) is reported in :class:`Ascent` so Stage 3.2b can fill it with a
  ``trigger_push`` without recomputing it.
* ``ascent="ramp"`` is a *stepped* uphill ramp: ordinary platforms climbed with
  negative-drop hops whose per-step rise stays under
  ``ASCENT_RAMP_STEP_RISE_MAX`` (so the validator's ballistic rule holds); the
  first step makes a real yaw turn.

Why a wedge surf ramp cannot be used uphill: ``SurfRamp.exit_velocity`` always
returns a horizontal velocity (``vz == 0``) and ``ramps.flight_time`` solves
``vz^2 + 2 g (z0 - target_z)``; for a target above the launch point the
discriminant is negative, so the ballistic model has no real solution. A
45-55 degree wedge therefore cannot deliver an upward exit under the current
model, and the uphill ascent is modelled as flat uphill hops instead of faking
a vertical launch.

With ``wave_len`` disabled (``None`` or ``(0, 0)``) generation follows the
original single descending chain and consumes the RNG in exactly the same
order.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, replace
from enum import Enum
from functools import lru_cache
from math import ceil, cos, radians, sin, tan
from typing import TYPE_CHECKING, Tuple

from .aabb import Aabb, Vec2, Vec3, min_clearance, overlap, overlap_mask, separation
from .ballistics import (
    FIRST_HOP_V_ENTRY,
    JUMP_VZ,
    RAMP_LANDING_MARGIN,
    REACH_MARGIN,
    SV_GRAVITY,
    V_ENTRY,
    push_arc_hit,
    push_solution,
    reach_limit,
    solve_push,
)

if TYPE_CHECKING:  # ramps imports this module, so the runtime import is local
    from .ramps import SurfRamp
    from .secrets import Secret


def wrap_angle(degrees: float) -> float:
    """Wrap angle to (-180, 180], mapping 180 and -180 to 180."""
    while degrees > 180.0:
        degrees -= 360.0
    while degrees <= -180.0:
        degrees += 360.0
    return degrees


def unit_direction(heading: float) -> Vec2:
    """Convert heading in degrees to unit direction vector (cos, sin)."""
    rad = math.radians(heading)
    return (cos(rad), sin(rad))


def ray_exit(half_extents: Vec2, direction: Vec2) -> float:
    """Calculate the distance a ray travels before exiting an axis-aligned box.
    
    Args:
        half_extents: Half-size of the box in each dimension.
        direction: Direction vector of the ray.
        
    Returns:
        Distance to exit the box.
        
    Raises:
        ValueError: If direction is zero vector.
    """
    if all(d == 0.0 for d in direction):
        raise ValueError("Direction vector must not be zero.")
    
    t = float('inf')
    for i in range(2):
        if abs(direction[i]) > 1e-10:
            t = min(t, half_extents[i] / abs(direction[i]))
    return t


GAP_SLOPE_MARGIN: float = 0.18
GAP_REFERENCE_DROP: float = 96.0
DECK_MIN: int = 6
DECK_MAX: int = 8

#: The first hop off the start platform is a short straight warm-up: a zero
#: turn, a non-climbing drop and at most ``first_gap_max`` units of gap.  The
#: regular gap rule still caps it: the recorded gap is
#: ``min(first_gap_max, max_gap_for(drop, gap[1]))``.
DEFAULT_FIRST_GAP_MAX: float = 96.0

#: Surf-ramp neighbour edge clearance (Stage 3.3): the vertical/edge air the
#: rider needs between the wedge and either neighbouring slab so the ramp never
#: gets pinched under a slab overhang.  The landing slab is an axis-aligned
#: square much wider than the hop, so its near *corner* is what must clear the
#: wedge; 96 u is geometrically unreachable with the preset drop ranges (see
#: :func:`_ramp_landing_threshold`), 48 u is the largest round value that keeps
#: the required drop inside ``drop[1]`` for every preset.
RAMP_EDGE_CLEARANCE: float = 48.0

#: Tier-wave defaults (Stage 3.2a). ``wave_len`` defaults to off (``None``) so
#: existing callers keep the single descending chain; pass ``DEFAULT_WAVE_LEN``
#: (or any range inside 3..5) to enable waves.
DEFAULT_WAVE_LEN: Tuple[int, int] = (3, 5)
ASCENT_KINDS: Tuple[str, ...] = ("push", "ramp")
CLEARANCE_Z_MIN: float = 256.0
CLEARANCE_Z_MAX: float = 320.0
DEFAULT_CLEARANCE_Z: float = 272.0
DEFAULT_ASCENT_HEIGHT: float = 512.0
DEFAULT_ASCENT_OFFSET: float = 128.0  # kept for parameter compatibility; vertical push ignores it
DEFAULT_ASCENT_RAMP_RISE: float = 384.0
ASCENT_RAMP_MIN_RISE: float = 256.0

#: Maximum rise of one stepped-ramp ascent hop.  A step must stay well under
#: the ~57 u jump apex so the validator's ballistic rule holds, so the number of
#: steps is ``ceil(ascent_ramp_rise / ASCENT_RAMP_STEP_RISE_MAX)`` capped at
#: ``ASCENT_RAMP_STEPS_MAX`` (a rise above ``ASCENT_RAMP_STEPS_MAX *
#: ASCENT_RAMP_STEP_RISE_MAX`` would exceed the per-step rise).
ASCENT_RAMP_STEP_RISE_MAX: float = 48.0
ASCENT_RAMP_STEPS_MAX: int = 16

#: Vertical push shaft (Stage 3.2a fix).  The shaft is centred over the entry
#: platform and the receiver is *never* placed above it: a straight-up launch
#: would smash into the slab underside.  The receiver is shifted forward along
#: the departure heading so its nearest edge keeps ``PUSH_EXIT_GAP`` from the
#: shaft footprint in XY, and the prism above the shaft up to
#: ``PUSH_EXIT_CLEARANCE_Z`` above the receiver top stays free of every solid.
#:
#: The numbers behind ``PUSH_EXIT_GAP = 192`` (CS2 gravity 800, ascent 512 u,
#: apex clearance 64 -> vz 960 u/s, flight 1.6 s, emitted speed 869 u/s): a
#: probe scan of the shaft-to-receiver gap G = 16..1024 step 16 over ascent
#: heights H = 256..768 shows the 256 x 256 receiver only clears its near edge
#: from G >= 160 (the tightest height, H = 768) with the 64 u apex arc and stays
#: clear up to the scan bound.  192 is the smallest multiple of 16 that keeps a
#: 32 u margin over that floor.
PUSH_EXIT_GAP: float = 192.0

#: Gap increment (u) tried when ``PUSH_EXIT_GAP`` is too tight for the receiver.
PUSH_GAP_STEP: float = 16.0

#: Minimum XY footprint (u) of a push receiver.  A wider base landing keeps its
#: own size: the effective receiver is the per-axis max of the two.
PUSH_RECEIVER_SIZE: float = 256.0
#: Legacy knob of the old centred-above receiver (shaft inset into the
#: receiver).  Retained only because ``bhop_gen.layouts`` imports it; the
#: generator no longer insets anything.
ASCENT_RECEIVER_MARGIN: float = 32.0
ASCENT_SHAFT_SIZE: float = 96.0
ASCENT_SHAFT_MIN_SIZE: float = 64.0
TURN_EPS: float = 1e-6

#: Distance ahead (u) used by the course steering to test whether a hop leaves
#: ``+-TrajectoryParams.course_soft_limit``.
COURSE_LOOKAHEAD: float = 1000.0
CLEARANCE_Z_EPS: float = 1e-6

#: Rest checkpoint platform minimum XY footprint (Stage 3.2b).  A checkpoint
#: landing is enlarged to at least this size, never shrunk: the final size is
#: the per-axis max of the base/landing size and this pair.
CHECKPOINT_SIZE: Tuple[float, float] = (256.0, 256.0)

#: Finish platform minimum XY footprint (Stage 3.3).  The last platform of the
#: chain is enlarged to at least this size so the centred finish
#: ``trigger_teleport`` volume fits with a margin, exactly like a checkpoint.
FINISH_SIZE: Tuple[float, float] = (256.0, 256.0)

#: Multiplayer spawn grid on platform 0: points are ``SPAWN_SPACING`` apart in
#: rows of at most ``SPAWN_COLUMNS``; the platform keeps ``SPAWN_MARGIN`` on
#: every side (enlarged before candidate placement so clearance stays valid).
SPAWN_SPACING: float = 80.0
SPAWN_MARGIN: float = 64.0
SPAWN_COLUMNS: int = 3


def _push_shaft_gap_pairs() -> Tuple[Tuple[float, float], ...]:
    """``(shaft size, shaft-to-receiver gap)`` placements tried for a receiver.

    The apex arc clears the receiver's near edge only when that edge is far
    enough from the launch axis: the arc's horizontal speed grows with the run
    ``shaft / 2 + gap + receiver_half``, so a wider receiver is crossed earlier
    and lower.  ``PUSH_EXIT_GAP`` is calibrated for the 256 u footprint, so a
    wider base landing needs a wider gap; the gap is widened in ``PUSH_GAP_STEP``
    increments up to the validator's ``PUSH_EXIT_GAP_MAX`` (the generator never
    emits a gap the validator would reject).
    """
    from .reachability import PUSH_EXIT_GAP_MAX  # reachability imports this module

    pairs: list[Tuple[float, float]] = []
    for shaft_size in (ASCENT_SHAFT_SIZE, ASCENT_SHAFT_MIN_SIZE):
        gap = PUSH_EXIT_GAP
        while gap < PUSH_EXIT_GAP_MAX - 1e-9:
            pairs.append((shaft_size, gap))
            gap += PUSH_GAP_STEP
        pairs.append((shaft_size, PUSH_EXIT_GAP_MAX))
    return tuple(pairs)


def spawn_grid_offsets(count: int) -> Tuple[Tuple[float, float], ...]:
    """Centred XY offsets of ``count`` spawns on a ``SPAWN_COLUMNS``-wide grid."""
    if count < 1:
        raise ValueError(f"spawn count must be >= 1, got {count!r}")
    rows = (count + SPAWN_COLUMNS - 1) // SPAWN_COLUMNS
    offsets: list[Tuple[float, float]] = []
    remaining = count
    for row in range(rows):
        in_row = min(SPAWN_COLUMNS, remaining)
        remaining -= in_row
        y = (row - (rows - 1) / 2.0) * SPAWN_SPACING
        for col in range(in_row):
            x = (col - (in_row - 1) / 2.0) * SPAWN_SPACING
            offsets.append((x, y))
    return tuple(offsets)


def spawn_footprint(count: int) -> Tuple[float, float]:
    """Minimum platform-0 XY size that keeps ``SPAWN_MARGIN`` around the spawn grid."""
    offsets = spawn_grid_offsets(count)
    width = max(abs(x) for x, _ in offsets) * 2.0 + 2.0 * SPAWN_MARGIN
    height = max(abs(y) for _, y in offsets) * 2.0 + 2.0 * SPAWN_MARGIN
    return (width, height)


def _draw_spawn_count(params: "TrajectoryParams", rng: random.Random) -> int:
    """Resolve ``spawn_count`` (drawing once from ``rng`` only for a range)."""
    value = params.spawn_count
    if value is None:
        return 1
    if isinstance(value, int):
        return value
    return rng.randint(int(value[0]), int(value[1]))


def _plan_checkpoints(params: "TrajectoryParams", rng: random.Random) -> Tuple[int, ...]:
    """Checkpoint platform indices: platform 0 plus one every random 6..8 segments."""
    indices = [0]
    if params.checkpoint_every is None:
        return tuple(indices)
    low, high = params.checkpoint_every
    position = 0
    while True:
        position += rng.randint(int(low), int(high))
        if position >= params.count:
            break
        indices.append(position)
    return tuple(indices)


def _landing_size(
    params: "TrajectoryParams",
    platform_index: int,
    checkpoints: Tuple[int, ...],
    base_size: Vec3 | None = None,
) -> Vec3:
    """Platform size for ``platform_index``, applying the checkpoint/finish floor."""
    size = params.platform_size if base_size is None else base_size
    if params.checkpoint_every is not None and platform_index in checkpoints:
        size = (
            max(size[0], CHECKPOINT_SIZE[0]),
            max(size[1], CHECKPOINT_SIZE[1]),
            size[2],
        )
    if params.finish and platform_index == params.count - 1:
        size = (
            max(size[0], FINISH_SIZE[0]),
            max(size[1], FINISH_SIZE[1]),
            size[2],
        )
    return size


class Difficulty(str, Enum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


#: Gap/drop/turn in Source units or degrees. CS2 bhop jump reach (~250-320 u
#: per hop with air-strafe) motivates the base gap ranges: medium sits around
#: one comfortable strafe-jump, easy is shorter with gentler turns, hard pushes
#: past the base range with wider turns and steeper/faster ramps.
#: ramp_every = max_flat_streak + 1 for easy/medium keeps the nominal ramp
#: density exactly compatible with the flat streak limit (hard is denser).
PRESETS: dict[Difficulty, dict[str, object]] = {
    Difficulty.EASY: {
        "gap": (96.0, 160.0),
        "drop": (0.0, 64.0),
        "turn": (-30.0, 30.0),
        "ramp_every": 5,
        "max_flat_streak": 4,
        "ramp_length": 512.0,
        "ramp_base_width": 128.0,
        "ramp_slope": 50.0,
        "ramp_entry_speed": 380.0,
        "ramp_entry_offset": 48.0,
        "landing_scale": 1.5,
        "wave_len": (3, 5),
        "checkpoint_every": (6, 8),
        "spawn_count": (6, 8),
        "ascent": "push",
    },
    Difficulty.MEDIUM: {
        "gap": (112.0, 192.0),
        "drop": (0.0, 96.0),
        "turn": (-45.0, 45.0),
        "ramp_every": 4,
        "max_flat_streak": 3,
        "ramp_length": 512.0,
        "ramp_base_width": 128.0,
        "ramp_slope": 50.0,
        "ramp_entry_speed": 380.0,
        "ramp_entry_offset": 64.0,
        "landing_scale": 1.6,
        "wave_len": (3, 5),
        "checkpoint_every": (6, 8),
        "spawn_count": (6, 8),
        "ascent": "push",
    },
    Difficulty.HARD: {
        "gap": (128.0, 232.0),
        "drop": (0.0, 128.0),
        "turn": (-60.0, 60.0),
        "ramp_every": 3,
        "max_flat_streak": 3,
        "ramp_length": 512.0,
        "ramp_base_width": 128.0,
        "ramp_slope": 52.0,
        "ramp_entry_speed": 400.0,
        "ramp_entry_offset": 80.0,
        "landing_scale": 1.75,
        "wave_len": (3, 5),
        "checkpoint_every": (6, 8),
        "spawn_count": (6, 8),
        "ascent": "push",
    },
}


def max_gap_for(
    delta_z: float,
    base_max_gap: float,
    margin: float = GAP_SLOPE_MARGIN,
    reference_drop: float = GAP_REFERENCE_DROP,
) -> float:
    """Max allowed edge-to-edge gap for a height change ``delta_z``.

    ``delta_z`` is the vertical drop from the previous platform top to the next
    one (positive downhill, negative uphill). The gap scales linearly by
    ``margin`` over ``[-reference_drop, +reference_drop]`` and saturates there:
    uphill allows ``base_max_gap * (1 - margin)``, downhill allows
    ``base_max_gap * (1 + margin)`` (18% margin by default, within 15-20%).
    """
    if base_max_gap <= 0:
        raise ValueError("base_max_gap must be > 0")
    if not 0.0 <= margin < 1.0:
        raise ValueError("margin must be within 0..1")
    if reference_drop <= 0:
        raise ValueError("reference_drop must be > 0")
    ratio = max(-1.0, min(1.0, delta_z / reference_drop))
    return base_max_gap * (1.0 + margin * ratio)


def _drop_for_reach(v_entry: float, gap: float) -> float:
    """Exact inverse of :func:`reach_limit` in ``drop`` (for one entry speed)."""
    t = gap / (v_entry * REACH_MARGIN)
    return 0.5 * SV_GRAVITY * t * t - JUMP_VZ * t


def _fit_drop_to_gap(
    v_entry: float,
    gap: float,
    drop: float,
    drop_hi: float,
) -> tuple[float, float] | None:
    """Raise ``drop`` within ``[drop, drop_hi]`` so ``reach_limit`` covers ``gap``.

    Returns ``None`` when even ``drop_hi`` cannot launch a hop to the target
    (above the jump apex).  Only when the drop range is exhausted is the gap
    clamped, to the reach at ``drop_hi``.
    """
    limit = reach_limit(v_entry, drop)
    if limit is not None and limit >= gap:
        return drop, gap
    high_limit = reach_limit(v_entry, drop_hi)
    if high_limit is None:
        return None
    if gap > high_limit:
        return drop_hi, high_limit
    needed = _drop_for_reach(v_entry, gap)
    new_drop = max(drop, min(drop_hi, needed))
    new_limit = reach_limit(v_entry, new_drop)
    if new_limit is None or new_limit < gap:
        new_drop = drop_hi
    return new_drop, gap


def _ramp_landing_threshold(params: TrajectoryParams) -> float:
    """Worst-case ballistic landing distance past the wedge far end.

    The landing slab is an axis-aligned rectangle of half size
    ``platform_size * landing_scale / 2`` and the validator needs the ballistic
    landing point at least ``RAMP_LANDING_MARGIN`` inside it while its nearest
    corner stays ``RAMP_EDGE_CLEARANCE`` past the wedge far end.  For a travel
    direction ``(cos t, sin t)`` the platform centre sits
    ``s = RAMP_EDGE_CLEARANCE - (landing - wedge_end) + support`` past the
    landing point (``support`` is the slab's XY half extent along ``t``) and the
    margin is ``h - |dir| * s``, so the landing point must be at least
    ``RAMP_EDGE_CLEARANCE + support - s_max`` past the wedge end with
    ``s_max = min((hx - margin) / |dx|, (hy - margin) / |dy|)``.  This returns
    the maximum of that bound over ``t`` (about 25 degrees).
    """
    hx = params.platform_size[0] * params.landing_scale / 2.0
    hy = params.platform_size[1] * params.landing_scale / 2.0
    best = 0.0
    for step in range(0, 46):
        t = radians(step)
        dx, dy = abs(cos(t)), abs(sin(t))
        support = dx * hx + dy * hy
        s_max = min(
            (hx - RAMP_LANDING_MARGIN) / dx if dx > 1e-9 else float("inf"),
            (hy - RAMP_LANDING_MARGIN) / dy if dy > 1e-9 else float("inf"),
        )
        best = max(best, RAMP_EDGE_CLEARANCE + support - s_max)
    return best + 1.0  # 1 u of slack against floating-point rounding


def _min_ramp_drop(params: TrajectoryParams) -> float:
    """Minimum drop of a surf-ramp segment so its landing slab clears the wedge.

    The rider leaves the ridge top with the horizontal exit speed
    ``ramp_entry_speed * BOOST`` and falls ``drop``, so the ballistic landing
    point is ``v_h * sqrt(2 * drop / g)`` past the wedge far end.  It must reach
    :func:`_ramp_landing_threshold`, otherwise the landing slab cannot keep both
    the edge clearance and the 24 u landing margin the validator requires.
    """
    from .ramps import BOOST, GRAVITY  # ramps imports this module: keep this local

    v_h = params.ramp_entry_speed * BOOST
    return GRAVITY / 2.0 * (_ramp_landing_threshold(params) / v_h) ** 2


def _deck_state_fits(
    kinds: list[bool],
    prev_is_ramp: bool,
    flat_run: int,
    max_flat_streak: int,
) -> tuple[bool, bool, int]:
    """Check a deck's kinds (and the seam state) against the streak rules."""
    is_ramp = prev_is_ramp
    run = flat_run
    for kind in kinds:
        if kind:
            if is_ramp:
                return False, is_ramp, run
            is_ramp = True
            run = 0
        else:
            run += 1
            if run > max_flat_streak:
                return False, False, run
            is_ramp = False
    return True, is_ramp, run


def _remaining_feasible(
    length: int,
    ramps: int,
    prev_is_ramp: bool,
    flat_run: int,
    max_flat_streak: int,
) -> bool:
    """True if a valid sequence of ``length`` segments with ``ramps`` ramps exists."""
    if length < 0 or ramps < 0 or ramps > length:
        return False
    if length == 0:
        return ramps == 0
    if ramps == 0:
        return flat_run + length <= max_flat_streak
    flats = length - ramps
    min_flats = (ramps - 1) + (1 if prev_is_ramp else 0)
    max_flats = (max_flat_streak - flat_run) + (ramps - 1) * max_flat_streak + max_flat_streak
    return min_flats <= flats <= max_flats


def plan_segment_kinds(
    total: int,
    ramp_every: int,
    max_flat_streak: int,
    rng: random.Random,
    deck_min: int = DECK_MIN,
    deck_max: int = DECK_MAX,
) -> tuple[Tuple[bool, ...], Tuple[Tuple[int, ...], ...]]:
    """Plan ramp/flat kinds in shuffled mini-decks with seam checks.

    Deck lengths are drawn up front from ``rng`` in ``deck_min..deck_max``
    (the last deck is clipped to the remaining segments). Ramp density follows
    ``ramp_every`` (``0`` = no ramps): total ramps = ``total // ramp_every``,
    raised to the minimum needed so no flat run exceeds ``max_flat_streak``.
    Each deck shuffles its index list and takes the first ``deck_ramps``
    positions as ramps, retrying until the in-deck streak rules and the seam
    with the previous deck hold. Returns ``(kinds, decks)`` where ``decks``
    holds the segment indices grouped per deck.
    """
    if total <= 0:
        return (), ()
    if ramp_every < 0 or ramp_every == 1:
        raise ValueError("ramp_every must be 0 or >= 2")
    if max_flat_streak < 1:
        raise ValueError("max_flat_streak must be >= 1")

    lengths: list[int] = []
    remaining = total
    while remaining > 0:
        length = min(rng.randint(deck_min, deck_max), remaining)
        lengths.append(length)
        remaining -= length

    if ramp_every == 0:
        ramp_total = 0
    else:
        by_density = total // ramp_every
        by_streak = max(0, ceil((total - max_flat_streak) / (max_flat_streak + 1)))
        ramp_total = max(by_density, by_streak)

    kinds: list[bool] = []
    decks: list[Tuple[int, ...]] = []
    covered = 0
    ramps_done = 0
    prev_is_ramp = False
    flat_run = 0
    for length in lengths:
        end = covered + length
        target = (end * ramp_total) // total
        preferred = target - ramps_done
        if ramp_every == 0:
            kinds.extend([False] * length)
            decks.append(tuple(range(covered, end)))
            covered = end
            continue
        remaining_after = total - end
        chosen = None
        max_here = min(length, ramp_total - ramps_done)
        order = sorted(
            range(max_here + 1),
            key=lambda nr: (abs(nr - preferred), nr > preferred, nr),
        )
        for deck_ramps in order:
            left_ramps = ramp_total - ramps_done - deck_ramps
            if not _remaining_feasible(remaining_after, left_ramps, False, 0, max_flat_streak):
                continue
            candidate = None
            next_is_ramp = prev_is_ramp
            next_run = flat_run
            for _ in range(64):
                indices = list(range(length))
                rng.shuffle(indices)
                # Segment 0 is the straight warm-up hop and never rides a ramp.
                allowed = [
                    position
                    for position in indices
                    if not (covered == 0 and position == 0)
                ]
                positions = set(allowed[:deck_ramps])
                trial = [position in positions for position in range(length)]
                ok, trial_is_ramp, trial_run = _deck_state_fits(
                    trial, prev_is_ramp, flat_run, max_flat_streak
                )
                if ok and _remaining_feasible(
                    remaining_after,
                    ramp_total - ramps_done - deck_ramps,
                    trial_is_ramp,
                    trial_run,
                    max_flat_streak,
                ):
                    candidate, next_is_ramp, next_run = trial, trial_is_ramp, trial_run
                    break
            if candidate is None:
                # Deterministic backtracking fallback: choose kinds left to right.
                def place(pos: int, left: int, is_ramp: bool, run: int) -> list[bool] | None:
                    if pos == length:
                        if left != 0:
                            return None
                        if not _remaining_feasible(
                            remaining_after, left_ramps, is_ramp, run, max_flat_streak
                        ):
                            return None
                        return []
                    for kind in ((True, False) if left > 0 else (False,)):
                        if kind:
                            if is_ramp or (covered == 0 and pos == 0):
                                continue
                            step_is_ramp, step_run = True, 0
                        else:
                            if run + 1 > max_flat_streak:
                                continue
                            step_is_ramp, step_run = False, run + 1
                        rest = place(pos + 1, left - (1 if kind else 0), step_is_ramp, step_run)
                        if rest is not None:
                            return [kind] + rest
                    return None

                candidate = place(0, deck_ramps, prev_is_ramp, flat_run)
                if candidate is None:
                    continue
                ok, next_is_ramp, next_run = _deck_state_fits(
                    candidate, prev_is_ramp, flat_run, max_flat_streak
                )
                if not ok:
                    continue
            chosen = (candidate, next_is_ramp, next_run, deck_ramps)
            break
        if chosen is None:
            raise ValueError("cannot satisfy streak rules for the deck plan")
        candidate, prev_is_ramp, flat_run, deck_ramps = chosen
        kinds.extend(candidate)
        decks.append(tuple(range(covered, end)))
        covered = end
        ramps_done += deck_ramps
    return tuple(kinds), tuple(decks)


@dataclass(frozen=True)
class TrajectoryParams:
    count: int = 8
    seed: int = 0
    platform_size: Vec3 = (512.0, 512.0, 64.0)
    gap: Tuple[float, float] = (112.0, 192.0)
    drop: Tuple[float, float] = (0.0, 96.0)
    turn: Tuple[float, float] = (-45.0, 45.0)
    # Forced turn on the segment leaving each new tier's receiving/checkpoint
    # platform (cycled by tier index) so a long course folds into a Z shape
    # instead of stretching into one straight line.
    tier_turns: Tuple[float, ...] = (90.0, 180.0, -90.0)
    # A hop that would leave +-course_soft_limit on X or Y takes the mirrored
    # turn, so the course folds around its start (Z shape, bounded extents).
    course_soft_limit: float = 5500.0
    clearance: float = 64.0
    max_attempts: int = 64
    max_restarts: int = 16
    ramp_every: int = 0            # 0 = no ramps; N >= 2 = target 1 ramp per N segments
    ramp_length: float = 512.0
    ramp_base_width: float = 128.0
    ramp_slope: float = 50.0
    ramp_entry_speed: float = 380.0
    ramp_entry_offset: float = 64.0  # gap between entry edge and ramp near end
    landing_scale: float = 1.6       # landing platform XY scale after a ramp
    max_flat_streak: int = 3         # max consecutive flat jumps while ramps are on
    first_gap_max: float = DEFAULT_FIRST_GAP_MAX  # gap cap on the straight first hop
    v_entry: float = V_ENTRY["medium"]  # ordinary-hop horizontal entry speed (u/s), from the preset
    wave_len: Tuple[int, int] | None = None  # (3, 5) enables tiers; None/(0, 0) = off
    clearance_z: float = DEFAULT_CLEARANCE_Z  # vertical separation between tiers
    ascent: str = "push"             # "push" (reserved shaft) or "ramp" (stepped uphill)
    ascent_height: float = DEFAULT_ASCENT_HEIGHT
    ascent_offset: float = DEFAULT_ASCENT_OFFSET
    ascent_ramp_rise: float = DEFAULT_ASCENT_RAMP_RISE
    allow_uphill: bool = False       # allow a negative drop range (uphill flat hops)
    checkpoint_every: Tuple[int, int] | None = None  # (6, 8) enables rest checkpoints
    spawn_count: Tuple[int, int] | int | None = None  # (6, 8) enables the spawn grid
    finish: bool = True              # last platform = finish platform + finish zone
    secrets_count: Tuple[int, int] | int | None = (1, 2)  # 0/None = off

    @property
    def waves_enabled(self) -> bool:
        """True when ``wave_len`` selects tier waves (not ``None`` / ``0`` / ``(0, 0)``)."""
        if self.wave_len is None:
            return False
        if isinstance(self.wave_len, (int, float)):
            return self.wave_len != 0
        return tuple(self.wave_len) != (0, 0)

    @classmethod
    def for_preset(cls, name: str | Difficulty = Difficulty.MEDIUM, **overrides) -> "TrajectoryParams":
        """Build params from a difficulty preset with every field overridable."""
        preset = Difficulty(name) if not isinstance(name, Difficulty) else name
        values = dict(PRESETS[preset])
        values["v_entry"] = V_ENTRY[preset.value]
        values.update(overrides)
        params = cls(**values)
        params.validate()
        return params

    def validate(self) -> None:
        """Validate all parameters."""
        if self.count < 1:
            raise ValueError("count must be >= 1")
        if any(s <= 0 for s in self.platform_size):
            raise ValueError("platform_size components must be > 0")
        if self.gap[0] > self.gap[1]:
            raise ValueError("gap low value must not exceed high value")
        if self.drop[0] > self.drop[1]:
            raise ValueError("drop low value must not exceed high value")
        if self.drop[0] < 0 and not self.allow_uphill:
            raise ValueError("drop must be >= 0 unless allow_uphill is enabled")
        if self.turn[0] > self.turn[1]:
            raise ValueError("turn low value must not exceed high value")
        if self.clearance < 0:
            raise ValueError("clearance must be >= 0")
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if self.max_restarts < 0:
            raise ValueError("max_restarts must be >= 0")
        if self.ramp_every < 0:
            raise ValueError("ramp_every must be >= 0")
        if self.ramp_every == 1:
            raise ValueError("ramp_every must be >= 2: a ramp needs a flat segment to land on and drop from")
        if self.ramp_entry_offset < 0:
            raise ValueError("ramp_entry_offset must be >= 0")
        if self.first_gap_max <= 0:
            raise ValueError("first_gap_max must be > 0")
        if self.v_entry <= 0:
            raise ValueError("v_entry must be > 0")
        if self.landing_scale < 1:
            raise ValueError("landing_scale must be >= 1")
        if self.max_flat_streak < 1:
            raise ValueError("max_flat_streak must be >= 1")
        if self.wave_len is not None:
            if isinstance(self.wave_len, (int, float)):
                if self.wave_len != 0:
                    raise ValueError("wave_len must be None, 0, or a (low, high) pair within 3..5")
            else:
                if len(self.wave_len) != 2:
                    raise ValueError("wave_len must be a (low, high) pair or None")
                wl_lo, wl_hi = self.wave_len
                if (wl_lo, wl_hi) != (0, 0) and not (3 <= wl_lo <= wl_hi <= 5):
                    raise ValueError("wave_len values must be within 3..5")
        if not CLEARANCE_Z_MIN <= self.clearance_z <= CLEARANCE_Z_MAX:
            raise ValueError(f"clearance_z must be within {CLEARANCE_Z_MIN}..{CLEARANCE_Z_MAX}")
        if self.ascent not in ASCENT_KINDS:
            raise ValueError(f"ascent must be one of {ASCENT_KINDS}, got {self.ascent!r}")
        if self.ascent_height <= 0:
            raise ValueError("ascent_height must be > 0")
        if self.ascent_offset <= 0:
            raise ValueError("ascent_offset must be > 0")
        if self.ascent_ramp_rise < ASCENT_RAMP_MIN_RISE:
            raise ValueError(f"ascent_ramp_rise must be >= {ASCENT_RAMP_MIN_RISE}")
        if self.checkpoint_every is not None:
            if (
                len(self.checkpoint_every) != 2
                or int(self.checkpoint_every[0]) < 1
                or int(self.checkpoint_every[0]) > int(self.checkpoint_every[1])
            ):
                raise ValueError("checkpoint_every must be None or a positive (low, high) pair")
        if self.spawn_count is not None:
            if isinstance(self.spawn_count, bool):
                raise ValueError("spawn_count must be None, an int >= 1 or a (low, high) pair")
            if isinstance(self.spawn_count, int):
                if self.spawn_count < 1:
                    raise ValueError("spawn_count must be >= 1")
            elif (
                len(self.spawn_count) != 2
                or int(self.spawn_count[0]) < 1
                or int(self.spawn_count[0]) > int(self.spawn_count[1])
            ):
                raise ValueError("spawn_count must be a positive (low, high) pair")
        if not isinstance(self.finish, bool):
            raise ValueError("finish must be a bool")
        if self.secrets_count is not None:
            if isinstance(self.secrets_count, bool):
                raise ValueError("secrets_count must be None, an int >= 0 or a (low, high) pair")
            if isinstance(self.secrets_count, int):
                if self.secrets_count < 0:
                    raise ValueError("secrets_count must be >= 0")
            elif (
                len(self.secrets_count) != 2
                or int(self.secrets_count[0]) < 0
                or int(self.secrets_count[0]) > int(self.secrets_count[1])
            ):
                raise ValueError("secrets_count must be a non-negative (low, high) pair")
        if self.waves_enabled:
            if self.ascent == "ramp":
                if not (self.turn[0] <= -TURN_EPS or self.turn[1] >= TURN_EPS):
                    raise ValueError("ramp ascent needs a nonzero turn range")
        if self.ramp_every >= 1:
            from .ramps import SLOPE_MAX, SLOPE_MIN

            if self.ramp_length <= 0:
                raise ValueError("ramp_length must be > 0")
            if self.ramp_base_width <= 0:
                raise ValueError("ramp_base_width must be > 0")
            if self.ramp_entry_speed <= 0:
                raise ValueError("ramp_entry_speed must be > 0")
            if not SLOPE_MIN <= self.ramp_slope <= SLOPE_MAX:
                raise ValueError(f"ramp_slope must be within {SLOPE_MIN}..{SLOPE_MAX}, got {self.ramp_slope!r}")
            if self.drop[1] <= 0:
                raise ValueError("ramps need a positive drop")


@dataclass(frozen=True)
class Platform:
    index: int
    center: Vec3
    size: Vec3
    heading: float
    aabb: Aabb


@dataclass(frozen=True)
class Segment:
    start: int
    end: int
    gap: float
    drop: float
    turn: float
    is_ramp: bool = False
    is_ascent: bool = False


@dataclass(frozen=True)
class Ascent:
    """One tier-to-tier transition.

    ``entry_segment`` is the first segment of the ascent (for ``push`` it is
    the only one, the entry-to-receiving hop) and ``receiving_segment`` is the
    last segment ending on the receiving platform. ``shaft_aabb`` is the
    reserved vertical trigger-push shaft for ``kind == "push"`` and ``None``
    for the stepped ``"ramp"`` ascent.
    """

    kind: str
    entry_segment: int
    receiving_segment: int
    shaft_aabb: Aabb | None = None


@dataclass(frozen=True)
class Tier:
    """A wave tier: its contiguous segment indices and owned platform indices.

    Platform ownership is disjoint: the first tier includes platform ``0``;
    every tier owns the landing platform of each of its own segments (so the
    receiving platform of tier ``t`` is the start platform of tier ``t + 1``
    but belongs to tier ``t``). ``ascent`` is ``None`` only for a trailing
    partial descent tail that cannot fit a full tier.
    """

    index: int
    segments: Tuple[int, ...]
    platforms: Tuple[int, ...]
    ascent: Ascent | None = None


@dataclass(frozen=True)
class Trajectory:
    params: TrajectoryParams
    platforms: Tuple[Platform, ...]
    segments: Tuple[Segment, ...]
    restarts: int
    bounds: Aabb
    ramps: Tuple[Tuple[int, "SurfRamp"], ...] = ()
    decks: Tuple[Tuple[int, ...], ...] = ()
    tiers: Tuple[Tier, ...] = ()
    checkpoints: Tuple[int, ...] = ()
    spawn_count: int = 1
    secrets: Tuple["Secret", ...] = ()
    finish_platform: int | None = None

    @property
    def ascents(self) -> Tuple[Ascent, ...]:
        """All tier ascents in order (tiers without an ascent are skipped)."""
        return tuple(tier.ascent for tier in self.tiers if tier.ascent is not None)


class TrajectoryError(ValueError):
    """Raised when trajectory generation fails due to too many restarts."""
    pass


def _finalize(trajectory: Trajectory, rng: random.Random) -> Trajectory:
    """Attach the finish platform index and plan secrets (RNG drawn last).

    Called once the main chain is fully generated, so the seeded stream the
    chain consumed is untouched and the golden waves-off hash is preserved.
    """
    from .secrets import plan_secrets  # local import: secrets imports this module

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


def _xy_overlap(a: Aabb, b: Aabb) -> bool:
    mask = overlap_mask(a, b)
    return mask[0] and mask[1]


def _xy_footprints_overlap(a: Aabb, b: Aabb) -> bool:
    """True when the XY footprints of ``a`` and ``b`` intersect."""
    sep = separation(a, b)
    return sep[0] <= 0.0 and sep[1] <= 0.0


def _z_gap(a: Aabb, b: Aabb) -> float:
    """Vertical air between two AABBs (0 when their Z spans touch or overlap)."""
    if a.min[2] >= b.max[2]:
        return a.min[2] - b.max[2]
    if b.min[2] >= a.max[2]:
        return b.min[2] - a.max[2]
    return 0.0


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
    prev: "Platform", ramp: "SurfRamp", params: TrajectoryParams
) -> float:
    """Distance along the travel direction from ``prev`` centre to the wedge far end."""
    d = unit_direction(ramp.heading)
    exit_dist = ray_exit((prev.size[0] / 2, prev.size[1] / 2), d)
    return exit_dist + params.ramp_entry_offset + params.ramp_length


def _landing_shift(
    prev: "Platform",
    ramp: "SurfRamp",
    landing: Vec3,
    landing_half: Vec2,
    params: TrajectoryParams,
) -> float:
    """Forward offset of the landing slab centre past the ballistic landing point.

    The slab's nearest corner must stay at least ``RAMP_EDGE_CLEARANCE`` beyond
    the wedge far end (so the rider exits the ridge cleanly) while the ballistic
    landing point sits at least ``RAMP_LANDING_MARGIN`` inside the slab.  The
    centre is placed so the near corner is exactly at
    ``wedge_end + RAMP_EDGE_CLEARANCE``; the ramp drop is clamped by
    :func:`_min_ramp_drop` so the landing point keeps its margin.  ``landing_half``
    is the slab's XY half size: a rotated direction sees the slab's leading
    *corner*, not its centre.
    """
    d = unit_direction(ramp.heading)
    end = _ridge_end_distance(prev, ramp, params)
    along = (landing[0] - prev.center[0]) * d[0] + (landing[1] - prev.center[1]) * d[1]
    support = abs(d[0]) * landing_half[0] + abs(d[1]) * landing_half[1]
    landing_exit = ray_exit(landing_half, d)
    return end + RAMP_EDGE_CLEARANCE - along + support - landing_exit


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


def _plan_wave_kinds(
    total: int,
    params: TrajectoryParams,
    specs: tuple[_SegSpec, ...],
    rng: random.Random,
) -> tuple[tuple[bool, ...], tuple[tuple[int, ...], ...]]:
    """Plan surf-ramp/flat kinds across all segments, forcing ascents flat."""
    if total <= 0:
        return (), ()
    decks: list[tuple[int, ...]] = []
    covered = 0
    remaining = total
    while remaining > 0:
        length = min(rng.randint(DECK_MIN, DECK_MAX), remaining)
        decks.append(tuple(range(covered, covered + length)))
        covered += length
        remaining -= length
    if params.ramp_every == 0:
        return tuple(False for _ in range(total)), tuple(decks)

    forced_flat = tuple(not spec.descent for spec in specs)
    max_flat = params.max_flat_streak
    ramp_every = params.ramp_every

    @lru_cache(maxsize=None)
    def ramp_range(pos: int, prev_is_ramp: bool, flat_run: int) -> tuple[int, int] | None:
        if pos == total:
            return (0, 0)
        options: list[tuple[int, int]] = []
        if forced_flat[pos]:
            # Ascent hops are a distinct phase: they do not count towards the
            # descent flat streak, which resets when the ascent ends.
            res = ramp_range(pos + 1, False, 0)
            if res is not None:
                options.append(res)
        else:
            if flat_run + 1 <= max_flat:
                res = ramp_range(pos + 1, False, flat_run + 1)
                if res is not None:
                    options.append(res)
            if not prev_is_ramp and pos > 0:  # segment 0 is always a flat warm-up hop
                res = ramp_range(pos + 1, True, 0)
                if res is not None:
                    options.append((res[0] + 1, res[1] + 1))
        if not options:
            return None
        return (min(o[0] for o in options), max(o[1] for o in options))

    initial = ramp_range(0, False, 0)
    if initial is None:
        raise ValueError("cannot satisfy streak rules for the wave plan")
    by_density = total // ramp_every
    target = min(max(by_density, initial[0]), initial[1])

    @lru_cache(maxsize=None)
    def feasible(pos: int, prev_is_ramp: bool, flat_run: int, left: int) -> bool:
        if left < 0:
            return False
        if pos == total:
            return left == 0
        if forced_flat[pos]:
            return feasible(pos + 1, False, 0, left)
        if flat_run + 1 <= max_flat and feasible(pos + 1, False, flat_run + 1, left):
            return True
        return (not prev_is_ramp) and feasible(pos + 1, True, 0, left - 1)

    kinds: list[bool] = []
    prev_is_ramp = False
    flat_run = 0
    left = target
    for pos in range(total):
        if forced_flat[pos]:
            # Ascent hops are a distinct phase: they are forced flat and do not
            # extend the descent flat streak, which resets when the ascent ends.
            kinds.append(False)
            prev_is_ramp, flat_run = False, 0
            continue
        options: list[bool] = []
        if (
            pos > 0  # segment 0 is always a flat warm-up hop
            and not prev_is_ramp
            and left > 0
            and feasible(pos + 1, True, 0, left - 1)
        ):
            options.append(True)
        if flat_run + 1 <= max_flat and feasible(pos + 1, False, flat_run + 1, left):
            options.append(False)
        if not options:
            raise ValueError("cannot satisfy streak rules for the wave plan")
        kind = rng.choice(options)
        kinds.append(kind)
        if kind:
            prev_is_ramp, flat_run, left = True, 0, left - 1
        else:
            prev_is_ramp, flat_run = False, flat_run + 1
    return tuple(kinds), tuple(decks)


def _generate_waves(
    params: TrajectoryParams,
    rng: random.Random,
    spawn_count: int = 1,
    checkpoints: Tuple[int, ...] = (0,),
) -> Trajectory:
    from .ramps import SurfRamp, landing_point  # ramps imports this module: keep this local

    # The validator owns the push-exit prism height; import it lazily
    # (reachability imports this module at load time).
    from .reachability import PUSH_EXIT_CLEARANCE_Z

    size = params.platform_size
    start_size = _landing_size(params, 0, checkpoints, base_size=size)
    if params.spawn_count is not None:
        spawn_x, spawn_y = spawn_footprint(spawn_count)
        start_size = (
            max(start_size[0], spawn_x),
            max(start_size[1], spawn_y),
            start_size[2],
        )
    ramp_height = params.ramp_base_width * tan(radians(params.ramp_slope))
    landing_size: Vec3 = (
        size[0] * params.landing_scale,
        size[1] * params.landing_scale,
        size[2],
    )
    total_segments = params.count - 1
    plans = _plan_wave_tiers(total_segments, params, rng)
    specs, tier_segments = _flatten_tier_plan(plans, params)
    kinds, decks = _plan_wave_kinds(total_segments, params, specs, rng)

    restarts = 0
    while True:
        first = Platform(
            index=0,
            center=(0.0, 0.0, 0.0),
            size=start_size,
            heading=0.0,
            aabb=Aabb.from_center_size((0.0, 0.0, -start_size[2] / 2), start_size),
        )
        chain: list[Platform] = [first]
        headings: list[float] = [0.0]
        segments: list[Segment] = []
        ramps: list[tuple[int, SurfRamp]] = []
        ramp_entries: list[tuple[int, SurfRamp, int]] = []
        platform_tiers: list[int] = [0]
        shafts: list[tuple[int, Aabb]] = []
        yaw_sign = 0
        yaw_run = 0
        failed = False

        for seg_index in range(total_segments):
            spec = specs[seg_index]
            rides_ramp = spec.descent and kinds[seg_index]
            placed = False
            for _ in range(params.max_attempts):
                if spec.descent:
                    if rides_ramp:
                        drop_lo = min(
                            max(params.drop[0], 0.0, _min_ramp_drop(params)),
                            params.drop[1],
                        )
                    else:
                        drop_lo = params.drop[0]
                    drop = rng.uniform(drop_lo, params.drop[1])
                    forced_flip = yaw_run >= 2 and yaw_sign != 0
                    turn = _sample_turn(rng, params, forced_flip, yaw_sign)
                    if seg_index == 0:
                        # Fixed warm-up hop off the start platform: straight,
                        # never uphill, and capped by first_gap_max.
                        rides_ramp = False
                        drop = abs(drop)
                        turn = 0.0
                        upper = min(
                            params.first_gap_max,
                            max_gap_for(drop, params.gap[1]),
                        )
                        gap = rng.uniform(0.0, upper)
                        if gap <= 0.0:
                            gap = upper * 0.5
                        fitted = _fit_drop_to_gap(
                            FIRST_HOP_V_ENTRY,
                            gap,
                            drop,
                            max(drop, params.drop[1]),
                        )
                        if fitted is None:
                            continue
                        drop, gap = fitted
                    elif rides_ramp:
                        gap = 0.0
                    else:
                        upper = max_gap_for(drop, params.gap[1])
                        if upper < params.gap[0]:
                            continue
                        gap = rng.uniform(params.gap[0], upper)
                        fitted = _fit_drop_to_gap(
                            params.v_entry, gap, drop, params.drop[1]
                        )
                        if fitted is None:
                            continue
                        drop, gap = fitted
                        if gap < params.gap[0]:
                            continue
                else:
                    drop = float(spec.drop)
                    forced_flip = yaw_run >= 2 and yaw_sign != 0
                    if spec.ascent_kind == "push":
                        # Bug 5 / user spec: the booster always launches along
                        # the arrival heading, so the push segment never turns.
                        turn = 0.0
                        gap = 0.0
                    else:
                        if spec.step == 0:
                            turn = _sample_turn(
                                rng, params, forced_flip, yaw_sign, nonzero=True
                            )
                        else:
                            turn = 0.0
                        limit = reach_limit(params.v_entry, drop)
                        if limit is None:
                            continue
                        allowed_max_gap = min(max_gap_for(drop, params.gap[1]), limit)
                        gap_lo = min(params.gap[0], allowed_max_gap * 0.5)
                        gap = rng.uniform(gap_lo, allowed_max_gap)

                heading = wrap_angle(headings[-1] + turn)
                if (
                    spec.descent
                    and seg_index > 0
                    and spec.tier != specs[seg_index - 1].tier
                ):
                    # Z-shaped course: the hop leaving a new tier's receiving
                    # checkpoint platform takes a forced 90/180 degree turn.
                    # After a push the receiver sits right beside its shaft, so
                    # a 180 would fold back over the entry: alternate +-90.
                    turns = params.tier_turns
                    if specs[seg_index - 1].ascent_kind == "push":
                        forced = 90.0 if spec.tier % 2 else -90.0
                    else:
                        forced = turns[(spec.tier - 1) % len(turns)]
                    heading = wrap_angle(headings[-1] + forced)
                    turn = wrap_angle(heading - headings[-1])
                prev = chain[-1]
                heading, turn = _steer_into_course(
                    prev, headings[-1], turn, params, yaw_sign, yaw_run
                )
                d = unit_direction(heading)
                prev_half: Vec2 = (prev.size[0] / 2, prev.size[1] / 2)
                exit_dist = ray_exit(prev_half, d)
                earlier_platforms = [p.aabb for p in chain[:-1]]
                earlier_ramps = [ramp.aabb for _, ramp in ramps]

                candidate_ramp = None
                if rides_ramp:
                    bx, by = -d[1], d[0]
                    offset = exit_dist + params.ramp_entry_offset + params.ramp_length / 2
                    ramp = SurfRamp(
                        center=(
                            prev.center[0] + d[0] * offset + bx * params.ramp_base_width / 2,
                            prev.center[1] + d[1] * offset + by * params.ramp_base_width / 2,
                            prev.center[2] - ramp_height / 2,
                        ),
                        length=params.ramp_length,
                        base_width=params.ramp_base_width,
                        slope_deg=params.ramp_slope,
                        heading=heading,
                        side=1,
                    )
                    if overlap(ramp.aabb, prev.aabb):
                        continue
                    if earlier_platforms and min_clearance(ramp.aabb, earlier_platforms) < params.clearance:
                        continue
                    if earlier_ramps and min_clearance(ramp.aabb, earlier_ramps) < params.clearance:
                        continue
                    if not _cross_tier_ok(
                        ramp.aabb,
                        spec.tier,
                        chain,
                        platform_tiers,
                        ramp_entries,
                        params.clearance_z,
                    ):
                        continue
                    if any(overlap(ramp.aabb, shaft) for _, shaft in shafts):
                        continue
                    exit_x, exit_y, _ = ramp.exit_point()
                    landing = landing_point(
                        (exit_x, exit_y, prev.center[2]),
                        ramp.exit_velocity(params.ramp_entry_speed),
                        target_z=prev.center[2] - drop,
                    )
                    # The landing slab is pushed past the wedge far end by
                    # RAMP_EDGE_CLEARANCE so the rider exits the ridge cleanly
                    # instead of landing under the slab edge.
                    candidate_ramp = ramp
                    candidate_size: Vec3 = _landing_size(
                        params, seg_index + 1, checkpoints, base_size=landing_size
                    )
                    landing_half: Vec2 = (candidate_size[0] / 2, candidate_size[1] / 2)
                    landing_exit = ray_exit(landing_half, d)
                    shift = _landing_shift(prev, ramp, landing, landing_half, params)
                    center = (
                        landing[0] + d[0] * (landing_exit + shift),
                        landing[1] + d[1] * (landing_exit + shift),
                        prev.center[2] - drop,
                    )
                    gap = 0.0
                else:
                    candidate_size = _landing_size(
                        params, seg_index + 1, checkpoints, base_size=size
                    )
                    # Bug 6: the centre distance is the predecessor's exit ray
                    # plus the gap plus the *landing's* entry ray (platform
                    # sizes differ for checkpoints/finish), so the nearest-edge
                    # 2D distance matches the drawn gap.
                    dist = (
                        exit_dist
                        + gap
                        + ray_exit((candidate_size[0] / 2, candidate_size[1] / 2), d)
                    )
                    center = (
                        prev.center[0] + d[0] * dist,
                        prev.center[1] + d[1] * dist,
                        prev.center[2] - drop,
                    )

                if spec.ascent_kind == "push":
                    # Vertical ascent: the trigger_push launches the player
                    # straight up out of a shaft centred over the entry
                    # platform, so the receiver must NOT cover the shaft exit.
                    # It is shifted forward along the departure heading (on the
                    # dominant XY axis, which keeps the axis-wise gap the
                    # validator reads exactly PUSH_EXIT_GAP) and never sits on
                    # top of the shaft prism.  Prefer a 96 u shaft and fall
                    # back to the 64 u minimum when clearance requires it.
                    base_receiver_size = _landing_size(
                        params, seg_index + 1, checkpoints, base_size=size
                    )
                    axis = 0 if abs(d[0]) >= abs(d[1]) else 1
                    sign = 1.0 if d[axis] >= 0.0 else -1.0
                    # The directed arc must clear the receiver's near edge: the
                    # receiver is a fixed 256 u footprint (per axis, never
                    # smaller than the base landing) and PUSH_EXIT_GAP keeps it
                    # off the shaft exit; the dense receiver-clear test below
                    # rejects an arc that still clips the near edge.
                    receiver_size = (
                        max(base_receiver_size[0], PUSH_RECEIVER_SIZE),
                        max(base_receiver_size[1], PUSH_RECEIVER_SIZE),
                        base_receiver_size[2],
                    )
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
                else:
                    candidate = Platform(
                        index=seg_index + 1,
                        center=center,
                        size=candidate_size,
                        heading=heading,
                        aabb=Aabb.from_center_size(
                            (center[0], center[1], center[2] - candidate_size[2] / 2),
                            candidate_size,
                        ),
                    )
                    options = [(candidate, None)]

                chosen: tuple[Platform, Aabb | None] | None = None
                for candidate, shaft in options:
                    if earlier_platforms and min_clearance(candidate.aabb, earlier_platforms) < params.clearance:
                        continue
                    if earlier_ramps and min_clearance(candidate.aabb, earlier_ramps) < params.clearance:
                        continue
                    if candidate_ramp is not None and overlap(candidate.aabb, candidate_ramp.aabb):
                        continue
                    if candidate_ramp is not None and (
                        not _ramp_neighbour_ok(candidate_ramp.aabb, prev.aabb)
                        or not _ramp_neighbour_ok(candidate_ramp.aabb, candidate.aabb)
                    ):
                        continue
                    if not _cross_tier_ok(
                        candidate.aabb,
                        spec.tier,
                        chain,
                        platform_tiers,
                        ramp_entries,
                        params.clearance_z,
                    ):
                        continue
                    if any(overlap(candidate.aabb, other) for _, other in shafts):
                        continue
                    if shaft is not None:
                        if any(overlap(shaft, p.aabb) for p in chain):
                            continue
                        if overlap(shaft, candidate.aabb):
                            continue
                        if any(overlap(shaft, ramp.aabb) for _, ramp in ramps):
                            continue
                        if candidate_ramp is not None and overlap(shaft, candidate_ramp.aabb):
                            continue
                        if any(overlap(shaft, other) for _, other in shafts):
                            continue
                        # The prism above the shaft exit (shaft footprint, up to
                        # PUSH_EXIT_CLEARANCE_Z above the receiver top) must be
                        # free of every solid so the straight-up launch leaves
                        # the shaft cleanly.
                        exit_prism = Aabb(
                            (shaft.min[0], shaft.min[1], shaft.max[2]),
                            (
                                shaft.max[0],
                                shaft.max[1],
                                candidate.aabb.max[2] + PUSH_EXIT_CLEARANCE_Z,
                            ),
                        )
                        if any(overlap(exit_prism, p.aabb) for p in chain):
                            continue
                        if any(overlap(exit_prism, ramp.aabb) for _, ramp in ramps):
                            continue
                        if candidate_ramp is not None and overlap(exit_prism, candidate_ramp.aabb):
                            continue
                        if any(overlap(exit_prism, other) for _, other in shafts):
                            continue
                    chosen = (candidate, shaft)
                    break
                if chosen is None:
                    continue
                candidate, shaft = chosen

                chain.append(candidate)
                platform_tiers.append(spec.tier)
                segments.append(
                    Segment(
                        seg_index,
                        seg_index + 1,
                        gap,
                        drop,
                        turn,
                        rides_ramp,
                        not spec.descent,
                    )
                )
                if candidate_ramp is not None:
                    ramps.append((seg_index, candidate_ramp))
                    ramp_entries.append((seg_index, candidate_ramp, spec.tier))
                if shaft is not None:
                    shafts.append((seg_index, shaft))
                headings.append(heading)
                sign = (turn > 0) - (turn < 0)
                if sign == 0:
                    yaw_sign, yaw_run = 0, 0
                elif sign == yaw_sign:
                    yaw_run += 1
                else:
                    yaw_sign, yaw_run = sign, 1
                placed = True
                break

            if not placed:
                failed = True
                break

        if not failed:
            break
        if restarts >= params.max_restarts:
            raise TrajectoryError(f"no valid chain after {restarts} restarts: {params!r}")
        restarts += 1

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
        ),
        rng,
    )


def generate(params: TrajectoryParams | None = None, **overrides) -> Trajectory:
    """Generate a trajectory with given parameters.
    
    Args:
        params: Optional initial parameters.
        **overrides: Override specific parameter values.
        
    Returns:
        Generated trajectory.
        
    Raises:
        TrajectoryError: If generation fails after max_restarts attempts.
    """
    base = params if params is not None else TrajectoryParams()
    params = replace(base, **overrides)
    params.validate()

    from .ramps import SurfRamp, landing_point  # ramps imports this module: keep this local

    rng = random.Random(params.seed)  # restarts keep consuming this stream
    spawn_count = _draw_spawn_count(params, rng)
    checkpoints = _plan_checkpoints(params, rng)
    if params.waves_enabled:
        return _generate_waves(params, rng, spawn_count, checkpoints)
    size = params.platform_size
    start_size = _landing_size(params, 0, checkpoints, base_size=size)
    if params.spawn_count is not None:
        spawn_x, spawn_y = spawn_footprint(spawn_count)
        start_size = (
            max(start_size[0], spawn_x),
            max(start_size[1], spawn_y),
            start_size[2],
        )
    restarts = 0
    ramp_height = params.ramp_base_width * tan(radians(params.ramp_slope))
    landing_size: Vec3 = (
        size[0] * params.landing_scale,
        size[1] * params.landing_scale,
        size[2],
    )

    kinds, decks = plan_segment_kinds(
        params.count - 1,
        params.ramp_every,
        params.max_flat_streak,
        rng,
    )

    def start() -> tuple[list[Platform], list[float], list[Segment], list[tuple[int, "SurfRamp"]]]:
        first = Platform(
            index=0,
            center=(0.0, 0.0, 0.0),
            size=start_size,
            heading=0.0,
            aabb=Aabb.from_center_size((0.0, 0.0, -start_size[2] / 2), start_size),
        )
        return [first], [0.0], [], []

    # headings[i] is the heading of the segment that arrives at platform i (headings[0] = 0)
    chain, headings, segments, ramps = start()
    yaw_sign = 0
    yaw_run = 0
    while True:
        failed = False
        for i in range(1, params.count):
            placed = False
            segment_index = i - 1
            rides_ramp = kinds[segment_index] if segment_index < len(kinds) else False
            for _ in range(params.max_attempts):
                if rides_ramp:
                    drop_lo = min(
                        max(params.drop[0], 0.0, _min_ramp_drop(params)),
                        params.drop[1],
                    )
                else:
                    drop_lo = params.drop[0]
                drop = rng.uniform(drop_lo, params.drop[1])
                if segment_index == 0:
                    # Fixed warm-up hop off the start platform: straight, never
                    # uphill, and capped by first_gap_max.
                    rides_ramp = False
                    drop = abs(drop)
                if rides_ramp:
                    gap = 0.0
                else:
                    speed = FIRST_HOP_V_ENTRY if segment_index == 0 else params.v_entry
                    if segment_index == 0:
                        upper = min(
                            params.first_gap_max,
                            max_gap_for(drop, params.gap[1]),
                        )
                        gap_lo = 0.0
                    else:
                        # Uphill hops cannot reach gap[0]: the slope-capped
                        # upper bound is already below it, so they aim at the
                        # lower half of the reach instead of failing forever.
                        upper = max_gap_for(drop, params.gap[1])
                        if drop >= 0.0:
                            if upper < params.gap[0]:
                                continue
                            gap_lo = params.gap[0]
                        else:
                            gap_lo = min(params.gap[0], upper * 0.5)
                    gap = rng.uniform(gap_lo, upper)
                    if segment_index == 0 and gap <= 0.0:
                        gap = upper * 0.5
                    fitted = _fit_drop_to_gap(
                        speed, gap, drop, max(drop, params.drop[1])
                    )
                    if fitted is None:
                        continue
                    drop, gap = fitted
                    if gap < gap_lo:
                        continue
                forced_flip = yaw_run >= 2 and yaw_sign != 0
                if forced_flip and yaw_sign > 0 and params.turn[0] < 0:
                    turn = rng.uniform(params.turn[0], 0.0)
                elif forced_flip and yaw_sign < 0 and params.turn[1] > 0:
                    turn = rng.uniform(0.0, params.turn[1])
                else:
                    turn = rng.uniform(params.turn[0], params.turn[1])
                if segment_index == 0:
                    turn = 0.0
                prev = chain[-1]
                heading, turn = _steer_into_course(
                    prev, headings[-1], turn, params, yaw_sign, yaw_run
                )

                d = unit_direction(heading)
                prev = chain[-1]
                prev_half: Vec2 = (prev.size[0] / 2, prev.size[1] / 2)
                exit_dist = ray_exit(prev_half, d)
                earlier_platforms = [p.aabb for p in chain[:-1]]
                earlier_ramps = [ramp.aabb for _, ramp in ramps]

                candidate_ramp = None
                if rides_ramp:
                    # The wedge's ridge line is offset W/2 from its box centre, so the centre
                    # is pushed sideways: the ridge top start is set back from the predecessor's
                    # edge by ramp_entry_offset.
                    bx, by = -d[1], d[0]  # SurfRamp.base_dir for side=+1
                    offset = exit_dist + params.ramp_entry_offset + params.ramp_length / 2
                    ramp = SurfRamp(
                        center=(
                            prev.center[0] + d[0] * offset + bx * params.ramp_base_width / 2,
                            prev.center[1] + d[1] * offset + by * params.ramp_base_width / 2,
                            prev.center[2] - ramp_height / 2,
                        ),
                        length=params.ramp_length,
                        base_width=params.ramp_base_width,
                        slope_deg=params.ramp_slope,
                        heading=heading,
                        side=1,
                    )
                    if overlap(ramp.aabb, prev.aabb):
                        continue
                    if earlier_platforms and min_clearance(ramp.aabb, earlier_platforms) < params.clearance:
                        continue
                    if earlier_ramps and min_clearance(ramp.aabb, earlier_ramps) < params.clearance:
                        continue
                    # ``SurfRamp.exit_point`` reports the wedge's mid-height z; the rider leaves
                    # at the ridge top, which is flush with the predecessor's top face.
                    exit_x, exit_y, _ = ramp.exit_point()
                    landing = landing_point(
                        (exit_x, exit_y, prev.center[2]),
                        ramp.exit_velocity(params.ramp_entry_speed),
                        target_z=prev.center[2] - drop,
                    )
                    # The landing slab is pushed past the wedge far end by
                    # RAMP_EDGE_CLEARANCE so the rider exits the ridge cleanly.
                    candidate_ramp = ramp
                    candidate_size: Vec3 = _landing_size(
                        params, i, checkpoints, base_size=landing_size
                    )
                    landing_half: Vec2 = (candidate_size[0] / 2, candidate_size[1] / 2)
                    landing_exit = ray_exit(landing_half, d)
                    shift = _landing_shift(prev, ramp, landing, landing_half, params)
                    center = (
                        landing[0] + d[0] * (landing_exit + shift),
                        landing[1] + d[1] * (landing_exit + shift),
                        prev.center[2] - drop,
                    )
                    gap = 0.0  # distance from the ramp's far edge to the platform's leading edge
                else:
                    candidate_size = _landing_size(params, i, checkpoints, base_size=size)
                    # Bug 6: see _generate_waves (landing entry ray, not 2*exit).
                    dist = (
                        exit_dist
                        + gap
                        + ray_exit((candidate_size[0] / 2, candidate_size[1] / 2), d)
                    )
                    center = (prev.center[0] + d[0] * dist, prev.center[1] + d[1] * dist, prev.center[2] - drop)

                candidate = Platform(
                    index=i,
                    center=center,
                    size=candidate_size,
                    heading=heading,
                    aabb=Aabb.from_center_size(
                        (center[0], center[1], center[2] - candidate_size[2] / 2),
                        candidate_size,
                    ),
                )

                # Every earlier platform except the immediate predecessor must keep its distance
                if earlier_platforms and min_clearance(candidate.aabb, earlier_platforms) < params.clearance:
                    continue
                # Every ramp must be cleared; the candidate's own landing ramp only must not overlap
                if earlier_ramps and min_clearance(candidate.aabb, earlier_ramps) < params.clearance:
                    continue
                if candidate_ramp is not None and overlap(candidate.aabb, candidate_ramp.aabb):
                    continue
                if candidate_ramp is not None and (
                    not _ramp_neighbour_ok(candidate_ramp.aabb, prev.aabb)
                    or not _ramp_neighbour_ok(candidate_ramp.aabb, candidate.aabb)
                ):
                    continue

                chain.append(candidate)
                segments.append(Segment(segment_index, i, gap, drop, turn, rides_ramp))
                if candidate_ramp is not None:
                    ramps.append((segment_index, candidate_ramp))
                headings.append(heading)
                sign = (turn > 0) - (turn < 0)
                if sign == 0:
                    yaw_sign, yaw_run = 0, 0
                elif sign == yaw_sign:
                    yaw_run += 1
                else:
                    yaw_sign, yaw_run = sign, 1
                placed = True
                break

            if not placed:
                failed = True
                break

        if not failed:
            break
        if restarts >= params.max_restarts:
            raise TrajectoryError(f"no valid chain after {restarts} restarts: {params!r}")
        restarts += 1
        chain, headings, segments, ramps = start()
        yaw_sign = 0
        yaw_run = 0

    # The segment leaving platform i is the one that arrives at i + 1; the last platform repeats it
    last = len(chain) - 1
    platforms = tuple(
        Platform(index, p.center, p.size, headings[-1] if index == last else headings[index + 1], p.aabb)
        for index, p in enumerate(chain)
    )
    bounds = platforms[0].aabb
    for platform in platforms[1:]:
        bounds = bounds.union(platform.aabb)
    for _, ramp in ramps:
        bounds = bounds.union(ramp.aabb)
    return _finalize(
        Trajectory(
            params,
            platforms,
            tuple(segments),
            restarts,
            bounds,
            tuple(ramps),
            decks,
            (),
            checkpoints,
            spawn_count,
        ),
        rng,
    )