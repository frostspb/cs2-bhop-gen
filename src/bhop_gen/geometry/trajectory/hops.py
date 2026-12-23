"""Per-hop drop/turn/gap samplers for descent and ascent segments."""

from __future__ import annotations

import random

from ..ballistics import FIRST_HOP_V_ENTRY, reach_limit
from .constants import DEFAULT_FIRST_GAP_MIN
from .params import TrajectoryParams
from .presets import _fit_drop_to_gap, _min_ramp_drop, max_gap_for
from .steer import _sample_turn


def _descent_hop(rng: random.Random, params: TrajectoryParams, seg_index: int,
                 rides_ramp, yaw_sign: int, yaw_run: int, is_pair: bool = False,
                 entry_speed: float | None = None):
    """Sample ``(drop, turn, gap)`` for a descent hop, or None to retry.

    ``entry_speed`` overrides ``params.v_entry`` for the ordinary (non-ramp)
    hop: the hop leaving the landing platform after a chute takes the chute's
    horizontal exit speed.
    """
    if is_pair:
        # A pair exits at the two-wedge speed and owes PAIR_EXIT_CLEARANCE past
        # its second wedge, so its own floor replaces the single-ramp one.
        from ..ramp_pair import (  # ramp_pair imports ramps: keep this local
            PAIR_EXIT_BOOST,
            PAIR_EXIT_CLEARANCE,
        )

        pair_floor = _min_ramp_drop(params, PAIR_EXIT_CLEARANCE,
                                    params.ramp_entry_speed * PAIR_EXIT_BOOST)
        drop_lo = min(max(params.drop[0], 0.0, pair_floor), params.drop[1])
    elif rides_ramp:
        drop_lo = min(max(params.drop[0], 0.0, _min_ramp_drop(params)), params.drop[1])
    else:
        drop_lo = params.drop[0]
    drop = rng.uniform(drop_lo, params.drop[1])
    forced_flip = yaw_run >= 2 and yaw_sign != 0
    turn = _sample_turn(rng, params, forced_flip, yaw_sign)
    if seg_index == 0:
        # Fixed warm-up hop off the start platform: straight, never uphill,
        # and capped by first_gap_max.
        drop = abs(drop)
        upper = min(params.first_gap_max, max_gap_for(drop, params.gap[1]))
        gap = rng.uniform(min(DEFAULT_FIRST_GAP_MIN, upper), upper)
        if gap <= 0.0:
            gap = upper * 0.5
        fitted = _fit_drop_to_gap(FIRST_HOP_V_ENTRY, gap, drop, max(drop, params.drop[1]))
        if fitted is None:
            return None
        return fitted[0], 0.0, fitted[1]
    if rides_ramp:
        return drop, turn, 0.0
    upper = max_gap_for(drop, params.gap[1])
    if upper < params.gap[0]:
        return None
    gap = rng.uniform(params.gap[0], upper)
    speed = params.v_entry if entry_speed is None else entry_speed
    fitted = _fit_drop_to_gap(speed, gap, drop, params.drop[1])
    if fitted is None:
        return None
    drop, gap = fitted
    if gap < params.gap[0]:
        return None
    return drop, turn, gap


def _ascent_hop(rng: random.Random, params: TrajectoryParams, spec, yaw_sign: int, yaw_run: int,
                entry_speed: float | None = None):
    """Sample ``(drop, turn, gap)`` for an ascent hop, or None to retry."""
    drop = float(spec.drop)
    forced_flip = yaw_run >= 2 and yaw_sign != 0
    if spec.ascent_kind == "push":
        # Bug 5 / user spec: the booster always launches along
        # the arrival heading, so the push segment never turns.
        return drop, 0.0, 0.0
    if spec.step == 0:
        turn = _sample_turn(rng, params, forced_flip, yaw_sign, nonzero=True)
    else:
        turn = 0.0
    speed = params.v_entry if entry_speed is None else entry_speed
    limit = reach_limit(speed, drop)
    if limit is None:
        return None
    allowed_max_gap = min(max_gap_for(drop, params.gap[1]), limit)
    gap_lo = min(params.gap[0], allowed_max_gap * 0.5)
    gap = rng.uniform(gap_lo, allowed_max_gap)
    return drop, turn, gap
