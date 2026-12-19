"""Mirrored surf ramp pairs: two opposed wedges with an airborne crossover.

The rider enters wedge A (``side=+1``, ridge on the travel axis), leaves its
ridge top end, flies forward and to the right onto the face of the mirrored
wedge B (``side=-1``, ridge top ``PAIR_CROSS_DROP`` lower and shifted
``PAIR_RIDGE_OFFSET`` to the right), rides B, and exits at B's ridge end.
Lateral motion during the crossover is modelled as constant velocity (a
placeholder, like ``BOOST``, tuned in game): ``v_lat = PAIR_LATERAL_SHIFT / t``.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import hypot, radians, tan

from .aabb import Aabb, Vec2, Vec3
from .ramps import BOOST, SurfRamp, flight_time

PAIR_PROB: float = 0.14            # share of ramp segments planned as pairs
PAIR_CROSS_GAP: float = 64.0       # along-travel gap between A far end and B near end
PAIR_CROSS_DROP: float = 32.0      # B ridge top below A ridge top
PAIR_RIDGE_OFFSET: float = 32.0    # B ridge line offset to the RIGHT of A ridge line
PAIR_LATERAL_SHIFT: float = 64.0   # lateral (right) rider displacement during crossover
PAIR_LATERAL_SPEED_MAX: float = 200.0  # validator cap on the lateral speed (actual ~150)


@dataclass(frozen=True)
class Crossover:
    """Ballistic state where the rider lands on the face of wedge B."""

    point: Vec3            # landing point on the face of B
    lateral_speed: float
    forward_speed: float
    time: float


def _unit_travel(d: Vec2) -> Vec2:
    """Validate that ``d`` is a unit travel direction and return it."""
    if not abs(hypot(d[0], d[1]) - 1.0) <= 1e-6:
        raise ValueError(f"d must be a unit vector, got {d!r}")

    return d


def _right_of(d: Vec2) -> Vec2:
    """Unit vector 90 degrees to the right of travel direction ``d``."""
    return (d[1], -d[0])


def _ridge_top_end(ramp: SurfRamp) -> Vec3:
    """World point at the far end of the ridge line at ridge-top height."""
    rx, ry = ramp.ridge_dir
    bx, by = ramp.base_dir
    cx, cy, cz = ramp.center
    half_l = ramp.length / 2.0
    half_w = ramp.base_width / 2.0
    return (
        cx + rx * half_l - bx * half_w,
        cy + ry * half_l - by * half_w,
        cz + ramp.height / 2.0,
    )


def pair_wedge_length(ramp_length: float) -> float:
    """Length of each pair wedge: half of a single-ramp ``ramp_length``."""
    if not ramp_length > 0:
        raise ValueError(f"ramp_length must be positive, got {ramp_length!r}")

    return ramp_length / 2.0


@dataclass(frozen=True)
class RampPair:
    """A mirrored surf ramp pair: entry wedge ``first`` and landing wedge ``second``."""

    first: SurfRamp        # side=+1
    second: SurfRamp       # side=-1

    def __post_init__(self) -> None:
        if self.first.side != 1 or self.second.side != -1:
            raise ValueError(
                f"ramp pair needs sides +1/-1, got {self.first.side!r}/{self.second.side!r}"
            )

    @property
    def ramps(self) -> tuple[SurfRamp, SurfRamp]:
        """Both wedges in ride order: ``(first, second)``."""
        return (self.first, self.second)

    @property
    def aabb(self) -> Aabb:
        """Bounding box covering both wedges."""
        return self.first.aabb.union(self.second.aabb)

    @property
    def pair_length(self) -> float:
        """Along-travel span from A near end to B far end: ``L + gap + L``."""
        return self.first.length + PAIR_CROSS_GAP + self.second.length

    def exit_point(self) -> Vec3:
        """Exit point of the second wedge (the rider hops from there to the landing)."""
        return self.second.exit_point()

    def exit_velocity(self, entry_speed: float) -> Vec3:
        """Exit velocity of the second wedge at ``entry_speed``."""
        return self.second.exit_velocity(entry_speed)

    def crossover(self, entry_speed: float) -> Crossover:
        """Analytic crossover from A's ridge end onto the face of B.

        The rider launches from A's ridge top end with horizontal forward speed
        ``entry_speed * BOOST`` and constant lateral speed
        ``PAIR_LATERAL_SHIFT / t`` to the right, landing at lateral offset
        ``p = PAIR_LATERAL_SHIFT - PAIR_RIDGE_OFFSET`` down B's face from B's
        ridge line. Lateral motion is a constant-velocity placeholder.
        """
        origin = _ridge_top_end(self.first)
        d = self.first.ridge_dir
        r = _right_of(d)
        p = PAIR_LATERAL_SHIFT - PAIR_RIDGE_OFFSET
        ridge_top_z = self.second.center[2] + self.second.height / 2.0
        target_z = ridge_top_z - p * tan(radians(self.second.slope_deg))
        forward_speed = entry_speed * BOOST
        time = flight_time(origin, (forward_speed, 0.0, 0.0), target_z)
        lateral_speed = PAIR_LATERAL_SHIFT / time
        point = (
            origin[0] + d[0] * forward_speed * time + r[0] * PAIR_LATERAL_SHIFT,
            origin[1] + d[1] * forward_speed * time + r[1] * PAIR_LATERAL_SHIFT,
            target_z,
        )
        return Crossover(
            point=point,
            lateral_speed=lateral_speed,
            forward_speed=forward_speed,
            time=time,
        )

    def corridor_aabb(self, entry_speed: float) -> Aabb:
        """Bounding box of the airborne crossover corridor.

        Spans from A's ridge-top far end (the launch) to the landing point on
        B's face, the exact box the ``ramp_pair_crossover`` validator sweeps.
        """
        return Aabb.from_points(
            [_ridge_top_end(self.first), self.crossover(entry_speed).point]
        )


def build_ramp_pair(
    prev_top: float,
    heading: float,
    d: Vec2,
    exit_xy: Vec2,
    entry_offset: float,
    ramp_length: float,
    base_width: float,
    slope_deg: float,
) -> RampPair:
    """Place wedge A after ``exit_xy`` and the mirrored wedge B across the gap."""
    d = _unit_travel(d)
    wedge_length = pair_wedge_length(ramp_length)
    if not base_width > 0:
        raise ValueError(f"base_width must be positive, got {base_width!r}")

    width = base_width
    height = width * tan(radians(slope_deg))
    left = (-d[1], d[0])
    right = _right_of(d)

    a_along = entry_offset + wedge_length / 2.0
    first = SurfRamp(
        center=(
            exit_xy[0] + d[0] * a_along + left[0] * width / 2.0,
            exit_xy[1] + d[1] * a_along + left[1] * width / 2.0,
            prev_top - height / 2.0,
        ),
        length=wedge_length,
        base_width=width,
        slope_deg=slope_deg,
        heading=heading,
        side=1,
    )

    b_along = entry_offset + wedge_length + PAIR_CROSS_GAP + wedge_length / 2.0
    second = SurfRamp(
        center=(
            exit_xy[0] + d[0] * b_along + right[0] * PAIR_RIDGE_OFFSET + right[0] * width / 2.0,
            exit_xy[1] + d[1] * b_along + right[1] * PAIR_RIDGE_OFFSET + right[1] * width / 2.0,
            prev_top - PAIR_CROSS_DROP - height / 2.0,
        ),
        length=wedge_length,
        base_width=width,
        slope_deg=slope_deg,
        heading=heading,
        side=-1,
    )
    return RampPair(first=first, second=second)
