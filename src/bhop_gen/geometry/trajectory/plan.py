"""Segment-kind planning (plain row and tier waves)."""

from __future__ import annotations

import random
from functools import lru_cache
from math import ceil
from typing import Tuple

from .constants import DECK_MAX, DECK_MIN
from .params import TrajectoryParams
from .presets import _deck_state_fits, _remaining_feasible
from .steer import _SegSpec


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
