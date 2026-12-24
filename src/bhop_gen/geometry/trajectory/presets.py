"""Difficulty presets and the per-platform sizing / checkpoint helpers."""

from __future__ import annotations

import random
from enum import Enum
from math import cos, radians, sin
from typing import TYPE_CHECKING, Tuple

from ..aabb import Vec3
from ..ballistics import (
    JUMP_VZ,
    RAMP_LANDING_MARGIN,
    REACH_MARGIN,
    SV_GRAVITY,
    reach_limit,
)
from .constants import (
    ASCENT_SHAFT_MIN_SIZE,
    ASCENT_SHAFT_SIZE,
    CHECKPOINT_SIZE,
    FINISH_SIZE,
    GAP_REFERENCE_DROP,
    GAP_SLOPE_MARGIN,
    PUSH_EXIT_GAP,
    PUSH_GAP_STEP,
    RAMP_EDGE_CLEARANCE,
    SPAWN_COLUMNS,
    SPAWN_MARGIN,
    SPAWN_SPACING,
)

if TYPE_CHECKING:  # params imports this module for PRESETS; annotations only here
    from .params import TrajectoryParams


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
    from ..reachability import PUSH_EXIT_GAP_MAX  # reachability imports this module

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
#: past the base range with wider turns and steeper/faster ramps.  The lower
#: bounds (gap >= 128/144/160, drop >= 32/48/64) keep platforms visibly apart.
#: ramp_every = max_flat_streak + 1 for easy/medium keeps the nominal ramp
#: density exactly compatible with the flat streak limit (hard is denser).
PRESETS: dict[Difficulty, dict[str, object]] = {
    Difficulty.EASY: {
        "gap": (128.0, 160.0),
        "drop": (32.0, 64.0),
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
        "gap": (144.0, 192.0),
        "drop": (48.0, 96.0),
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
        "ascent_height": 672.0,
    },
    Difficulty.HARD: {
        "gap": (160.0, 232.0),
        "drop": (64.0, 128.0),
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
        "ascent_height": 832.0,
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


def _ramp_landing_threshold(params: TrajectoryParams,
                            clearance: float = RAMP_EDGE_CLEARANCE) -> float:
    """Worst-case ballistic landing distance past the wedge far end.

    The landing slab is an axis-aligned rectangle of half size
    ``platform_size * landing_scale / 2`` and the validator needs the ballistic
    landing point at least ``RAMP_LANDING_MARGIN`` inside it while its nearest
    corner stays ``clearance`` (``RAMP_EDGE_CLEARANCE`` for a single ramp) past
    the wedge far end.  For a travel
    direction ``(cos t, sin t)`` the platform centre sits
    ``s = clearance - (landing - wedge_end) + support`` past the
    landing point (``support`` is the slab's XY half extent along ``t``) and the
    margin is ``h - |dir| * s``, so the landing point must be at least
    ``clearance + support - s_max`` past the wedge end with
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
        best = max(best, clearance + support - s_max)
    return best + 1.0  # 1 u of slack against floating-point rounding


def _min_ramp_drop(params: TrajectoryParams, clearance: float = RAMP_EDGE_CLEARANCE,
                   speed: float | None = None) -> float:
    """Minimum drop of a surf-ramp segment so its landing slab clears the wedge.

    The rider leaves the ridge top with the horizontal exit speed ``speed``
    (default ``ramp_entry_speed * BOOST``) and falls ``drop``, so the ballistic
    landing point is ``v_h * sqrt(2 * drop / g)`` past the wedge far end.  It
    must reach :func:`_ramp_landing_threshold` for ``clearance``, otherwise the
    landing slab cannot keep both the edge clearance and the 24 u landing
    margin the validator requires.  A pair passes ``PAIR_EXIT_CLEARANCE`` and
    its two-wedge exit speed.
    """
    from ..ramps import BOOST, GRAVITY  # ramps imports this module: keep this local

    v_h = params.ramp_entry_speed * BOOST if speed is None else speed
    return GRAVITY / 2.0 * (_ramp_landing_threshold(params, clearance) / v_h) ** 2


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
