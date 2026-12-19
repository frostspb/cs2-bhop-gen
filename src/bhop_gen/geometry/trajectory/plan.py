"""Deck-based segment-kind planning (plain row)."""

from __future__ import annotations

import random
from math import ceil
from typing import Tuple

from .constants import DECK_MAX, DECK_MIN
from .presets import _deck_state_fits, _remaining_feasible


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

    _validate_plan_args(ramp_every, max_flat_streak)
    lengths = _draw_deck_lengths(total, rng, deck_min, deck_max)
    ramp_total = _ramp_total(total, ramp_every, max_flat_streak)

    kinds: list[bool] = []
    decks: list[Tuple[int, ...]] = []
    covered = 0
    ramps_done = 0
    prev_is_ramp = False
    flat_run = 0
    for length in lengths:
        end = covered + length
        if ramp_every == 0:
            kinds.extend([False] * length)
            decks.append(tuple(range(covered, end)))
            covered = end
            continue
        chosen = _choose_deck(
            length,
            covered,
            end,
            total,
            ramp_total,
            ramps_done,
            prev_is_ramp,
            flat_run,
            max_flat_streak,
            rng,
        )
        if chosen is None:
            raise ValueError("cannot satisfy streak rules for the deck plan")
        candidate, prev_is_ramp, flat_run, deck_ramps = chosen
        kinds.extend(candidate)
        decks.append(tuple(range(covered, end)))
        covered = end
        ramps_done += deck_ramps
    return tuple(kinds), tuple(decks)


def _validate_plan_args(ramp_every: int, max_flat_streak: int) -> None:
    """Reject out-of-range ramp density and flat-streak limits."""
    if ramp_every < 0 or ramp_every == 1:
        raise ValueError("ramp_every must be 0 or >= 2")
    if max_flat_streak < 1:
        raise ValueError("max_flat_streak must be >= 1")


def _draw_deck_lengths(
    total: int,
    rng: random.Random,
    deck_min: int,
    deck_max: int,
) -> list[int]:
    """Draw deck lengths from ``rng`` up front, clipping the last deck to ``total``."""
    lengths: list[int] = []
    remaining = total
    while remaining > 0:
        length = min(rng.randint(deck_min, deck_max), remaining)
        lengths.append(length)
        remaining -= length
    return lengths


def _ramp_total(total: int, ramp_every: int, max_flat_streak: int) -> int:
    """Total ramps: the density count, raised to the streak minimum."""
    if ramp_every == 0:
        return 0
    by_density = total // ramp_every
    by_streak = max(0, ceil((total - max_flat_streak) / (max_flat_streak + 1)))
    return max(by_density, by_streak)


def _choose_deck(
    length: int,
    covered: int,
    end: int,
    total: int,
    ramp_total: int,
    ramps_done: int,
    prev_is_ramp: bool,
    flat_run: int,
    max_flat_streak: int,
    rng: random.Random,
) -> tuple[list[bool], bool, int, int] | None:
    """Pick ``(kinds, next_is_ramp, next_run, deck_ramps)`` for one deck, or ``None``."""
    remaining_after = total - end
    preferred = (end * ramp_total) // total - ramps_done
    max_here = min(length, ramp_total - ramps_done)
    order = sorted(
        range(max_here + 1),
        key=lambda nr: (abs(nr - preferred), nr > preferred, nr),
    )
    for deck_ramps in order:
        left_ramps = ramp_total - ramps_done - deck_ramps
        if not _remaining_feasible(remaining_after, left_ramps, False, 0, max_flat_streak):
            continue
        trial = _try_shuffled_deck(
            length,
            deck_ramps,
            covered,
            prev_is_ramp,
            flat_run,
            remaining_after,
            left_ramps,
            max_flat_streak,
            rng,
        )
        if trial is None:
            trial = _backtrack_deck(
                length,
                deck_ramps,
                covered,
                prev_is_ramp,
                flat_run,
                remaining_after,
                left_ramps,
                max_flat_streak,
            )
        if trial is None:
            continue
        candidate, next_is_ramp, next_run = trial
        return candidate, next_is_ramp, next_run, deck_ramps
    return None


def _try_shuffled_deck(
    length: int,
    deck_ramps: int,
    covered: int,
    prev_is_ramp: bool,
    flat_run: int,
    remaining_after: int,
    left_ramps: int,
    max_flat_streak: int,
    rng: random.Random,
) -> tuple[list[bool], bool, int] | None:
    """Try up to 64 shuffled ramp placements for one deck; ``None`` when all fail."""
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
            left_ramps,
            trial_is_ramp,
            trial_run,
            max_flat_streak,
        ):
            return trial, trial_is_ramp, trial_run
    return None


def _backtrack_deck(
    length: int,
    deck_ramps: int,
    covered: int,
    prev_is_ramp: bool,
    flat_run: int,
    remaining_after: int,
    left_ramps: int,
    max_flat_streak: int,
) -> tuple[list[bool], bool, int] | None:
    """Deterministic backtracking fallback for one deck; ``None`` when infeasible."""
    candidate = _place_deck_kinds(
        0,
        deck_ramps,
        prev_is_ramp,
        flat_run,
        length,
        covered,
        remaining_after,
        left_ramps,
        max_flat_streak,
    )
    if candidate is None:
        return None
    ok, next_is_ramp, next_run = _deck_state_fits(
        candidate, prev_is_ramp, flat_run, max_flat_streak
    )
    if not ok:
        return None
    return candidate, next_is_ramp, next_run


def _place_deck_kinds(
    pos: int,
    left: int,
    is_ramp: bool,
    run: int,
    length: int,
    covered: int,
    remaining_after: int,
    left_ramps: int,
    max_flat_streak: int,
) -> list[bool] | None:
    """Deterministic backtracking fallback: choose kinds left to right."""
    if pos == length:
        if left != 0:
            return None
        if not _remaining_feasible(
            remaining_after, left_ramps, is_ramp, run, max_flat_streak
        ):
            return None
        return []
    for kind in (True, False) if left > 0 else (False,):
        if kind:
            if is_ramp or (covered == 0 and pos == 0):
                continue
            step_is_ramp, step_run = True, 0
        else:
            if run + 1 > max_flat_streak:
                continue
            step_is_ramp, step_run = False, run + 1
        rest = _place_deck_kinds(
            pos + 1,
            left - (1 if kind else 0),
            step_is_ramp,
            step_run,
            length,
            covered,
            remaining_after,
            left_ramps,
            max_flat_streak,
        )
        if rest is not None:
            return [kind] + rest
    return None
