from __future__ import annotations

from dataclasses import dataclass, replace
from math import cos, radians, sin, tan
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


@dataclass(frozen=True)
class TrajectoryParams:
    count: int = 8
    seed: int = 0
    platform_size: Vec3 = (512.0, 512.0, 64.0)
    gap: Tuple[float, float] = (96.0, 192.0)
    drop: Tuple[float, float] = (0.0, 96.0)
    turn: Tuple[float, float] = (-45.0, 45.0)
    clearance: float = 64.0
    max_attempts: int = 64
    max_restarts: int = 16
    ramp_every: int = 0            # 0 = no ramps; N >= 2 = every N-th segment rides a ramp
    ramp_length: float = 384.0
    ramp_base_width: float = 128.0
    ramp_slope: float = 50.0
    ramp_entry_speed: float = 380.0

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


@dataclass(frozen=True)
class Trajectory:
    params: TrajectoryParams
    platforms: Tuple[Platform, ...]
    segments: Tuple[Segment, ...]
    restarts: int
    bounds: Aabb
    ramps: Tuple[Tuple[int, "SurfRamp"], ...] = ()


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
    half: Vec2 = (size[0] / 2, size[1] / 2)
    restarts = 0
    ramp_height = params.ramp_base_width * tan(radians(params.ramp_slope))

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
    while True:
        failed = False
        for i in range(1, params.count):
            placed = False
            segment_index = i - 1
            rides_ramp = params.ramp_every >= 1 and segment_index % params.ramp_every == params.ramp_every - 1
            for _ in range(params.max_attempts):
                gap = rng.uniform(params.gap[0], params.gap[1])
                drop = rng.uniform(params.drop[0], params.drop[1])
                turn = rng.uniform(params.turn[0], params.turn[1])

                heading = wrap_angle(headings[-1] + turn)
                d = unit_direction(heading)
                prev = chain[-1]
                exit_dist = ray_exit(half, d)
                earlier_platforms = [p.aabb for p in chain[:-1]]
                earlier_ramps = [ramp.aabb for _, ramp in ramps]

                candidate_ramp = None
                if rides_ramp:
                    # The wedge's ridge line is offset W/2 from its box centre, so the centre
                    # is pushed sideways: the ridge top start lands exactly on the predecessor's edge.
                    bx, by = -d[1], d[0]  # SurfRamp.base_dir for side=+1
                    offset = exit_dist + params.ramp_length / 2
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
                    # The platform's leading edge sits at the landing point.
                    center = (
                        landing[0] + d[0] * exit_dist,
                        landing[1] + d[1] * exit_dist,
                        prev.center[2] - drop,
                    )
                    candidate_ramp = ramp
                    gap = 0.0  # distance from the ramp's far edge to the platform's leading edge
                else:
                    dist = 2 * exit_dist + gap
                    center = (prev.center[0] + d[0] * dist, prev.center[1] + d[1] * dist, prev.center[2] - drop)

                candidate = Platform(
                    index=i,
                    center=center,
                    size=size,
                    heading=heading,
                    aabb=Aabb.from_center_size((center[0], center[1], center[2] - size[2] / 2), size),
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
                segments.append(Segment(segment_index, i, gap, drop, turn))
                if candidate_ramp is not None:
                    ramps.append((segment_index, candidate_ramp))
                headings.append(heading)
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

    # The segment leaving platform i is the one that arrives at i + 1; the last platform repeats it
    last = len(chain) - 1
    platforms = tuple(
        Platform(index, p.center, size, headings[-1] if index == last else headings[index + 1], p.aabb)
        for index, p in enumerate(chain)
    )
    bounds = platforms[0].aabb
    for platform in platforms[1:]:
        bounds = bounds.union(platform.aabb)
    for _, ramp in ramps:
        bounds = bounds.union(ramp.aabb)
    return Trajectory(params, platforms, tuple(segments), restarts, bounds, tuple(ramps))