"""Wave-kind planning (tier waves with forced-flat ascents)."""

from __future__ import annotations

import random
from functools import lru_cache
from typing import Callable

from .constants import DECK_MAX, DECK_MIN
from .params import TrajectoryParams
from .steer import _SegSpec

CHUTE_PROB: float = 0.13  # share of eligible descent segments planned as chutes


def _plan_wave_kinds(
    total: int,
    params: TrajectoryParams,
    specs: tuple[_SegSpec, ...],
    rng: random.Random,
) -> tuple[tuple[bool, ...], tuple[tuple[int, ...], ...]]:
    """Plan surf-ramp/flat kinds across all segments, forcing ascents flat."""
    if total <= 0:
        return (), ()

    decks = _plan_wave_decks(total, rng)
    if params.ramp_every == 0:
        return tuple(False for _ in range(total)), decks

    forced_flat = tuple(not spec.descent for spec in specs)
    max_flat = params.max_flat_streak
    ramp_range = _make_ramp_range(total, forced_flat, max_flat)
    target = _wave_ramp_target(total, params.ramp_every, ramp_range(0, False, 0))
    feasible = _make_feasible(total, forced_flat, max_flat)
    kinds = _choose_wave_kinds(total, forced_flat, max_flat, target, feasible, rng)
    return tuple(kinds), decks


def _plan_ramp_pairs(
    kinds: tuple[bool, ...],
    specs: tuple[_SegSpec, ...],
    params: TrajectoryParams,
) -> tuple[int, ...]:
    """Ramp segments planned as mirrored pairs (rare variant, own RNG stream).

    Pairs are drawn from ``random.Random(f"ramp-pair:{seed}")`` so a trajectory
    without pairs keeps the platform hashes of the plain wave stream.  A pair
    never takes segment 0 (the flat warm-up hop), an ascent or a second
    consecutive position.
    """
    from ..ramp_pair import PAIR_PROB  # ramp_pair imports ramps: keep this local

    rng = random.Random(f"ramp-pair:{params.seed}")
    planned: list[int] = []
    for pos, kind in enumerate(kinds):
        if not kind or pos == 0 or not specs[pos].descent:
            continue
        if planned and planned[-1] == pos - 1:
            continue  # never two pairs back to back
        if rng.random() < PAIR_PROB:
            planned.append(pos)
    return tuple(planned)


def _plan_chutes(
    kinds: tuple[bool, ...],
    specs: tuple[_SegSpec, ...],
    params: TrajectoryParams,
) -> tuple[int, ...]:
    """Descent segments planned as chutes (rare variant, own RNG stream).

    Chutes are drawn from ``random.Random(f"chute:{seed}")`` so a trajectory
    without chutes keeps the platform hashes of the plain wave stream.  A chute
    never takes segment 0 (the flat warm-up hop), a ramp position or an ascent.
    """
    rng = random.Random(f"chute:{params.seed}")
    planned: list[int] = []
    for pos, kind in enumerate(kinds):
        if kind or pos == 0 or not specs[pos].descent:
            continue
        if rng.random() < CHUTE_PROB:
            planned.append(pos)
    return tuple(planned)


def _plan_wave_decks(total: int, rng: random.Random) -> tuple[tuple[int, ...], ...]:
    """Draw deck lengths from ``rng`` up front and group segment indices per deck."""
    decks: list[tuple[int, ...]] = []
    covered = 0
    remaining = total
    while remaining > 0:
        length = min(rng.randint(DECK_MIN, DECK_MAX), remaining)
        decks.append(tuple(range(covered, covered + length)))
        covered += length
        remaining -= length
    return tuple(decks)


def _make_ramp_range(
    total: int,
    forced_flat: tuple[bool, ...],
    max_flat: int,
) -> Callable[[int, bool, int], tuple[int, int] | None]:
    """Build the cached ``(min, max)`` ramp-count search over the segment suffix."""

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

    return ramp_range


def _wave_ramp_target(
    total: int,
    ramp_every: int,
    initial: tuple[int, int] | None,
) -> int:
    """Pick the ramp count closest to the density target within the feasible bounds."""
    if initial is None:
        raise ValueError("cannot satisfy streak rules for the wave plan")
    by_density = total // ramp_every
    return min(max(by_density, initial[0]), initial[1])


def _make_feasible(
    total: int,
    forced_flat: tuple[bool, ...],
    max_flat: int,
) -> Callable[[int, bool, int, int], bool]:
    """Build the cached predicate: can ``left`` ramps remain from ``pos`` onwards."""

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

    return feasible


def _wave_options(
    pos: int,
    prev_is_ramp: bool,
    flat_run: int,
    left: int,
    max_flat: int,
    feasible: Callable[[int, bool, int, int], bool],
) -> list[bool]:
    """List the kinds that keep the remaining plan feasible at ``pos`` (ramp first)."""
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
    return options


def _choose_wave_kinds(
    total: int,
    forced_flat: tuple[bool, ...],
    max_flat: int,
    target: int,
    feasible: Callable[[int, bool, int, int], bool],
    rng: random.Random,
) -> list[bool]:
    """Pick one feasible kind per segment, in order, via ``rng.choice``."""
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
        options = _wave_options(pos, prev_is_ramp, flat_run, left, max_flat, feasible)
        if not options:
            raise ValueError("cannot satisfy streak rules for the wave plan")
        kind = rng.choice(options)
        kinds.append(kind)
        if kind:
            prev_is_ramp, flat_run, left = True, 0, left - 1
        else:
            prev_is_ramp, flat_run = False, flat_run + 1
    return kinds
