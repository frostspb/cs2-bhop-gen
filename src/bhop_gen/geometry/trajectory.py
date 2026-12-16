from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from math import ceil, cos, radians, sin, tan
from typing import TYPE_CHECKING, Tuple

from .aabb import Aabb, Vec2, Vec3, min_clearance, overlap
import math
import random

if TYPE_CHECKING:  # ramps imports this module, so the runtime import is local
    from .ramps import SurfRamp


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
        "gap": (160.0, 256.0),
        "drop": (0.0, 64.0),
        "turn": (-30.0, 30.0),
        "ramp_every": 5,
        "max_flat_streak": 4,
        "ramp_length": 384.0,
        "ramp_base_width": 128.0,
        "ramp_slope": 50.0,
        "ramp_entry_speed": 380.0,
        "ramp_entry_offset": 48.0,
        "landing_scale": 1.5,
    },
    Difficulty.MEDIUM: {
        "gap": (208.0, 336.0),
        "drop": (0.0, 96.0),
        "turn": (-45.0, 45.0),
        "ramp_every": 4,
        "max_flat_streak": 3,
        "ramp_length": 384.0,
        "ramp_base_width": 128.0,
        "ramp_slope": 50.0,
        "ramp_entry_speed": 380.0,
        "ramp_entry_offset": 64.0,
        "landing_scale": 1.6,
    },
    Difficulty.HARD: {
        "gap": (256.0, 416.0),
        "drop": (0.0, 128.0),
        "turn": (-60.0, 60.0),
        "ramp_every": 3,
        "max_flat_streak": 3,
        "ramp_length": 384.0,
        "ramp_base_width": 128.0,
        "ramp_slope": 52.0,
        "ramp_entry_speed": 400.0,
        "ramp_entry_offset": 80.0,
        "landing_scale": 1.75,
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
                positions = set(indices[:deck_ramps])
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
                            if is_ramp:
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
    gap: Tuple[float, float] = (208.0, 336.0)
    drop: Tuple[float, float] = (0.0, 96.0)
    turn: Tuple[float, float] = (-45.0, 45.0)
    clearance: float = 64.0
    max_attempts: int = 64
    max_restarts: int = 16
    ramp_every: int = 0            # 0 = no ramps; N >= 2 = target 1 ramp per N segments
    ramp_length: float = 384.0
    ramp_base_width: float = 128.0
    ramp_slope: float = 50.0
    ramp_entry_speed: float = 380.0
    ramp_entry_offset: float = 64.0  # gap between entry edge and ramp near end
    landing_scale: float = 1.6       # landing platform XY scale after a ramp
    max_flat_streak: int = 3         # max consecutive flat jumps while ramps are on

    @classmethod
    def for_preset(cls, name: str | Difficulty = Difficulty.MEDIUM, **overrides) -> "TrajectoryParams":
        """Build params from a difficulty preset with every field overridable."""
        preset = Difficulty(name) if not isinstance(name, Difficulty) else name
        values = dict(PRESETS[preset])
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
        if self.drop[0] < 0:
            raise ValueError("drop must be >= 0")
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
        if self.landing_scale < 1:
            raise ValueError("landing_scale must be >= 1")
        if self.max_flat_streak < 1:
            raise ValueError("max_flat_streak must be >= 1")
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


@dataclass(frozen=True)
class Trajectory:
    params: TrajectoryParams
    platforms: Tuple[Platform, ...]
    segments: Tuple[Segment, ...]
    restarts: int
    bounds: Aabb
    ramps: Tuple[Tuple[int, "SurfRamp"], ...] = ()
    decks: Tuple[Tuple[int, ...], ...] = ()


class TrajectoryError(ValueError):
    """Raised when trajectory generation fails due to too many restarts."""
    pass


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
    size = params.platform_size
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
            size=size,
            heading=0.0,
            aabb=Aabb.from_center_size((0.0, 0.0, -size[2] / 2), size),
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
                drop = rng.uniform(params.drop[0], params.drop[1])
                if rides_ramp:
                    gap = 0.0
                else:
                    allowed_max_gap = max_gap_for(drop, params.gap[1])
                    if allowed_max_gap < params.gap[0]:
                        continue
                    gap = rng.uniform(params.gap[0], allowed_max_gap)
                forced_flip = yaw_run >= 2 and yaw_sign != 0
                if forced_flip and yaw_sign > 0 and params.turn[0] < 0:
                    turn = rng.uniform(params.turn[0], 0.0)
                elif forced_flip and yaw_sign < 0 and params.turn[1] > 0:
                    turn = rng.uniform(0.0, params.turn[1])
                else:
                    turn = rng.uniform(params.turn[0], params.turn[1])

                heading = wrap_angle(headings[-1] + turn)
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
                    # The widened landing platform's leading edge sits at the landing point.
                    landing_half: Vec2 = (landing_size[0] / 2, landing_size[1] / 2)
                    landing_exit = ray_exit(landing_half, d)
                    center = (
                        landing[0] + d[0] * landing_exit,
                        landing[1] + d[1] * landing_exit,
                        prev.center[2] - drop,
                    )
                    candidate_ramp = ramp
                    candidate_size: Vec3 = landing_size
                    gap = 0.0  # distance from the ramp's far edge to the platform's leading edge
                else:
                    dist = 2 * exit_dist + gap
                    center = (prev.center[0] + d[0] * dist, prev.center[1] + d[1] * dist, prev.center[2] - drop)
                    candidate_size = size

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
    return Trajectory(params, platforms, tuple(segments), restarts, bounds, tuple(ramps), decks)