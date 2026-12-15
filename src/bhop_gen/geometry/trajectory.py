from __future__ import annotations

from dataclasses import dataclass, replace
from math import cos, sin
from typing import Tuple

from .aabb import Aabb, Vec2, Vec3, min_clearance
import math
import random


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

    rng = random.Random(params.seed)  # restarts keep consuming this stream
    size = params.platform_size
    half: Vec2 = (size[0] / 2, size[1] / 2)
    restarts = 0

    def start() -> tuple[list[Platform], list[float], list[Segment]]:
        first = Platform(
            index=0,
            center=(0.0, 0.0, 0.0),
            size=size,
            heading=0.0,
            aabb=Aabb.from_center_size((0.0, 0.0, -size[2] / 2), size),
        )
        return [first], [0.0], []

    # headings[i] is the heading of the segment that arrives at platform i (headings[0] = 0)
    chain, headings, segments = start()
    while True:
        failed = False
        for i in range(1, params.count):
            placed = False
            for _ in range(params.max_attempts):
                gap = rng.uniform(params.gap[0], params.gap[1])
                drop = rng.uniform(params.drop[0], params.drop[1])
                turn = rng.uniform(params.turn[0], params.turn[1])

                heading = wrap_angle(headings[-1] + turn)
                d = unit_direction(heading)
                dist = 2 * ray_exit(half, d) + gap

                prev = chain[-1].center
                center = (prev[0] + d[0] * dist, prev[1] + d[1] * dist, prev[2] - drop)

                candidate = Platform(
                    index=i,
                    center=center,
                    size=size,
                    heading=heading,
                    aabb=Aabb.from_center_size((center[0], center[1], center[2] - size[2] / 2), size),
                )

                # Every earlier platform except the immediate predecessor must keep its distance
                if len(chain) > 1 and min_clearance(candidate.aabb, [p.aabb for p in chain[:-1]]) < params.clearance:
                    continue

                chain.append(candidate)
                segments.append(Segment(i - 1, i, gap, drop, turn))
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
        chain, headings, segments = start()

    # The segment leaving platform i is the one that arrives at i + 1; the last platform repeats it
    last = len(chain) - 1
    platforms = tuple(
        Platform(index, p.center, size, headings[-1] if index == last else headings[index + 1], p.aabb)
        for index, p in enumerate(chain)
    )
    bounds = platforms[0].aabb
    for platform in platforms[1:]:
        bounds = bounds.union(platform.aabb)
    return Trajectory(params, platforms, tuple(segments), restarts, bounds)