"""``TrajectoryParams``: every generator knob and its validation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Tuple, Union

from ..aabb import Vec3
from ..ballistics import (
    V_ENTRY,
)
from .constants import (
    ASCENT_KINDS,
    ASCENT_RAMP_MIN_RISE,
    CLEARANCE_Z_MAX,
    CLEARANCE_Z_MIN,
    DEFAULT_ASCENT_HEIGHT,
    DEFAULT_ASCENT_OFFSET,
    DEFAULT_ASCENT_RAMP_RISE,
    DEFAULT_CLEARANCE_Z,
    DEFAULT_FIRST_GAP_MAX,
    TURN_EPS,
)
from .presets import PRESETS, Difficulty


@dataclass(frozen=True)
class TrajectoryParams:
    count: int = 8
    seed: int = 0
    platform_size: Vec3 = (512.0, 512.0, 64.0)
    gap: Tuple[float, float] = (144.0, 192.0)
    drop: Tuple[float, float] = (48.0, 96.0)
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
        """Raise ``ValueError`` for the first broken rule in :data:`_RULES` order."""
        for _field, broken, message in _RULES:
            if broken(self):
                raise ValueError(message(self) if callable(message) else message)


def _ascent_message(p: TrajectoryParams) -> str:
    return f"ascent must be one of {ASCENT_KINDS}, got {p.ascent!r}"
def _is_number(value: object) -> bool:
    return isinstance(value, (int, float))


def _wave_len_bad_scalar(p: TrajectoryParams) -> bool:
    return p.wave_len is not None and _is_number(p.wave_len) and p.wave_len != 0


def _wave_len_bad_shape(p: TrajectoryParams) -> bool:
    return p.wave_len is not None and not _is_number(p.wave_len) and len(p.wave_len) != 2


def _wave_len_out_of_range(p: TrajectoryParams) -> bool:
    if p.wave_len is None or _is_number(p.wave_len) or len(p.wave_len) != 2:
        return False

    return (tuple(p.wave_len) != (0, 0) and not (3 <= p.wave_len[0] <= p.wave_len[1] <= 5))


def _checkpoint_every_bad(p: TrajectoryParams) -> bool:
    value = p.checkpoint_every

    return value is not None and (
        len(value) != 2 or int(value[0]) < 1 or int(value[0]) > int(value[1])
    )


def _count_bad_pair(value: object, minimum: int) -> bool:
    if value is None or isinstance(value, int):
        return False

    return len(value) != 2 or int(value[0]) < minimum or int(value[0]) > int(value[1])


def _ramp_slope_message(p: TrajectoryParams) -> str:
    from ..ramps import SLOPE_MAX, SLOPE_MIN  # ramps imports this package: keep this local

    return f"ramp_slope must be within {SLOPE_MIN}..{SLOPE_MAX}, got {p.ramp_slope!r}"


def _slope_ok(p: TrajectoryParams) -> bool:
    from ..ramps import SLOPE_MAX, SLOPE_MIN  # ramps imports this package: keep this local

    return SLOPE_MIN <= p.ramp_slope <= SLOPE_MAX


def _ramps_on(p: TrajectoryParams) -> bool:
    return p.ramp_every >= 1


def _with_ramps(broken):
    return lambda p: _ramps_on(p) and broken(p)


_Message = Union[str, Callable[[TrajectoryParams], str]]

#: ``(field, is_broken, message)`` in check order; the first broken rule raises.
#: ``message`` is a plain string or a callable taking the params.
_RULES: Tuple[Tuple[str, Callable[[TrajectoryParams], bool], _Message], ...] = (
    ("count", lambda p: p.count < 1, "count must be >= 1"),
    ("platform_size", lambda p: any(s <= 0 for s in p.platform_size), "platform_size components must be > 0"),
    ("gap", lambda p: p.gap[0] > p.gap[1], "gap low value must not exceed high value"),
    ("drop", lambda p: p.drop[0] > p.drop[1], "drop low value must not exceed high value"),
    ("drop", lambda p: p.drop[0] < 0 and not p.allow_uphill, "drop must be >= 0 unless allow_uphill is enabled"),
    ("turn", lambda p: p.turn[0] > p.turn[1], "turn low value must not exceed high value"),
    ("clearance", lambda p: p.clearance < 0, "clearance must be >= 0"),
    ("max_attempts", lambda p: p.max_attempts < 1, "max_attempts must be >= 1"),
    ("max_restarts", lambda p: p.max_restarts < 0, "max_restarts must be >= 0"),
    ("ramp_every", lambda p: p.ramp_every < 0, "ramp_every must be >= 0"),
    (
        "ramp_every",
        lambda p: p.ramp_every == 1,
        "ramp_every must be >= 2: a ramp needs a flat segment to land on and drop from",
    ),
    ("ramp_entry_offset", lambda p: p.ramp_entry_offset < 0, "ramp_entry_offset must be >= 0"),
    ("first_gap_max", lambda p: p.first_gap_max <= 0, "first_gap_max must be > 0"),
    ("v_entry", lambda p: p.v_entry <= 0, "v_entry must be > 0"),
    ("landing_scale", lambda p: p.landing_scale < 1, "landing_scale must be >= 1"),
    ("max_flat_streak", lambda p: p.max_flat_streak < 1, "max_flat_streak must be >= 1"),
    ("wave_len", _wave_len_bad_scalar, "wave_len must be None, 0, or a (low, high) pair within 3..5"),
    ("wave_len", _wave_len_bad_shape, "wave_len must be a (low, high) pair or None"),
    ("wave_len", _wave_len_out_of_range, "wave_len values must be within 3..5"),
    (
        "clearance_z",
        lambda p: not CLEARANCE_Z_MIN <= p.clearance_z <= CLEARANCE_Z_MAX,
        f"clearance_z must be within {CLEARANCE_Z_MIN}..{CLEARANCE_Z_MAX}",
    ),
    ("ascent", lambda p: p.ascent not in ASCENT_KINDS, _ascent_message),
    ("ascent_height", lambda p: p.ascent_height <= 0, "ascent_height must be > 0"),
    ("ascent_offset", lambda p: p.ascent_offset <= 0, "ascent_offset must be > 0"),
    (
        "ascent_ramp_rise",
        lambda p: p.ascent_ramp_rise < ASCENT_RAMP_MIN_RISE,
        f"ascent_ramp_rise must be >= {ASCENT_RAMP_MIN_RISE}",
    ),
    ("checkpoint_every", _checkpoint_every_bad, "checkpoint_every must be None or a positive (low, high) pair"),
    (
        "spawn_count",
        lambda p: isinstance(p.spawn_count, bool),
        "spawn_count must be None, an int >= 1 or a (low, high) pair",
    ),
    ("spawn_count", lambda p: isinstance(p.spawn_count, int) and p.spawn_count < 1, "spawn_count must be >= 1"),
    ("spawn_count", lambda p: _count_bad_pair(p.spawn_count, 1), "spawn_count must be a positive (low, high) pair"),
    ("finish", lambda p: not isinstance(p.finish, bool), "finish must be a bool"),
    (
        "secrets_count",
        lambda p: isinstance(p.secrets_count, bool),
        "secrets_count must be None, an int >= 0 or a (low, high) pair",
    ),
    (
        "secrets_count",
        lambda p: isinstance(p.secrets_count, int) and p.secrets_count < 0,
        "secrets_count must be >= 0",
    ),
    (
        "secrets_count",
        lambda p: _count_bad_pair(p.secrets_count, 0),
        "secrets_count must be a non-negative (low, high) pair",
    ),
    (
        "turn",
        lambda p: p.waves_enabled
        and p.ascent == "ramp"
        and not (p.turn[0] <= -TURN_EPS or p.turn[1] >= TURN_EPS),
        "ramp ascent needs a nonzero turn range",
    ),
    ("ramp_length", _with_ramps(lambda p: p.ramp_length <= 0), "ramp_length must be > 0"),
    ("ramp_base_width", _with_ramps(lambda p: p.ramp_base_width <= 0), "ramp_base_width must be > 0"),
    ("ramp_entry_speed", _with_ramps(lambda p: p.ramp_entry_speed <= 0), "ramp_entry_speed must be > 0"),
    ("ramp_slope", _with_ramps(lambda p: not _slope_ok(p)), _ramp_slope_message),
    ("drop", _with_ramps(lambda p: p.drop[1] <= 0), "ramps need a positive drop"),
)
