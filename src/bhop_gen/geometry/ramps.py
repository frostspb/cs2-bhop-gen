"""Surf ramps: travel physics helpers and the wedge-shaped ramp description."""

from __future__ import annotations

from dataclasses import dataclass
from math import cos, radians, sin, sqrt, tan

from .aabb import Aabb
from .trajectory import unit_direction

Vec3 = tuple[float, float, float]
Vec2 = tuple[float, float]

BOOST: float = 1.1            # riding speed-up along the ridge (placeholder, tuned in game)
GRAVITY: float = 800.0        # Source 2 units / s^2
SLOPE_MIN, SLOPE_MAX = 45.0, 55.0
#: Longitudinal pitch range (degrees).  Positive pitch lowers the far (+length/2)
#: ridge end; the chute uses ~10 degrees, the symmetric bound matches the slope cap.
PITCH_MIN, PITCH_MAX = -SLOPE_MAX, SLOPE_MAX


# --- ramp description -------------------------------------------------------


@dataclass(frozen=True)
class SurfRamp:
    """A wedge-shaped surf ramp placed in world space."""

    center: Vec3        # centre of the wedge's own box (cross-section frame below), world space
    length: float       # along the ridge
    base_width: float   # horizontal extent of the base, perpendicular to the ridge
    slope_deg: float    # inclination of the surf face to the HORIZONTAL plane, SLOPE_MIN..SLOPE_MAX
    heading: float      # travel direction along the ridge, degrees (0 = +X, 90 = +Y)
    side: int           # +1: the base extends to the left of the travel direction (rotate +90), -1: to the right
    pitch_deg: float = 0.0  # longitudinal pitch: positive lowers the far (+length/2) ridge end, PITCH_MIN..PITCH_MAX

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Raise ``ValueError`` when any field is out of range."""
        if self.length <= 0:
            raise ValueError(f"length must be positive, got {self.length!r}")
        if self.base_width <= 0:
            raise ValueError(f"base_width must be positive, got {self.base_width!r}")
        if not SLOPE_MIN <= self.slope_deg <= SLOPE_MAX:
            raise ValueError(
                f"slope_deg must be within {SLOPE_MIN}..{SLOPE_MAX}, got {self.slope_deg!r}"
            )
        if self.side not in (-1, 1):
            raise ValueError(f"side must be -1 or 1, got {self.side!r}")
        if not PITCH_MIN <= self.pitch_deg <= PITCH_MAX:
            raise ValueError(
                f"pitch_deg must be within {PITCH_MIN}..{PITCH_MAX}, got {self.pitch_deg!r}"
            )

    @property
    def height(self) -> float:
        """Vertical extent of the wedge: ``base_width * tan(radians(slope_deg))``."""
        return self.base_width * tan(radians(self.slope_deg))

    @property
    def ridge_dir(self) -> Vec2:
        """Unit travel direction along the ridge, ``unit_direction(heading)``."""
        return unit_direction(self.heading)

    @property
    def base_dir(self) -> Vec2:
        """Unit horizontal direction pointing towards the base, perpendicular to the ridge."""
        rx, ry = self.ridge_dir
        return (self.side * -ry, self.side * rx)

    def vertices(self) -> tuple[Vec3, ...]:
        """The six corners: ``ridge_top_start, ridge_top_end, base_start, base_end, foot_start, foot_end``.

        ``start`` is ``-length / 2`` and ``end`` is ``+length / 2`` along the
        ridge; ``foot = ridge_top - (0, 0, height)``.
        """
        cx, cy, cz = self.center
        bx, by = self.base_dir
        rx, ry = self.ridge_dir
        half_w = self.base_width / 2.0
        half_l = self.length / 2.0
        half_h = self.height / 2.0

        if self.pitch_deg == 0.0:
            def corner(base_scale: float, ridge_offset: float, z_offset: float) -> Vec3:
                return (
                    cx + bx * base_scale + rx * ridge_offset,
                    cy + by * base_scale + ry * ridge_offset,
                    cz + z_offset,
                )

            ridge_top_start = corner(-half_w, -half_l, half_h)
            ridge_top_end = corner(-half_w, half_l, half_h)
            base_start = corner(half_w, -half_l, -half_h)
            base_end = corner(half_w, half_l, -half_h)
        else:
            pitch = radians(self.pitch_deg)
            cp, sp = cos(pitch), sin(pitch)

            def corner(base_scale: float, ridge_offset: float, z_offset: float) -> Vec3:
                s = ridge_offset * cp + z_offset * sp
                w = -ridge_offset * sp + z_offset * cp
                return (
                    cx + bx * base_scale + rx * s,
                    cy + by * base_scale + ry * s,
                    cz + w,
                )

            ridge_top_start = corner(-half_w, -half_l, half_h)
            ridge_top_end = corner(-half_w, half_l, half_h)
            base_start = corner(half_w, -half_l, -half_h)
            base_end = corner(half_w, half_l, -half_h)

        foot_start = (ridge_top_start[0], ridge_top_start[1], ridge_top_start[2] - self.height)
        foot_end = (ridge_top_end[0], ridge_top_end[1], ridge_top_end[2] - self.height)
        return (ridge_top_start, ridge_top_end, base_start, base_end, foot_start, foot_end)

    @property
    def aabb(self) -> Aabb:
        """Axis-aligned bounds of :meth:`vertices`."""
        return Aabb.from_points(self.vertices())

    def exit_point(self) -> Vec3:
        """The ``+length/2`` point of the box centre line, pitched about the centre.

        With zero pitch this is ``center + ridge_dir * (length / 2)`` at
        ``center.z`` (unchanged legacy point).  A positive pitch lowers the far
        end by ``length / 2 * sin(pitch)`` and pulls it back horizontally by
        ``length / 2 * (1 - cos(pitch))``.
        """
        cx, cy, cz = self.center
        rx, ry = self.ridge_dir
        half = self.length / 2.0
        if self.pitch_deg == 0.0:
            return (cx + rx * half, cy + ry * half, cz)

        pitch = radians(self.pitch_deg)
        along = half * cos(pitch)
        return (cx + rx * along, cy + ry * along, cz - half * sin(pitch))

    def exit_velocity(self, entry_speed: float, boost: float = BOOST) -> Vec3:
        """Exit velocity along the (pitched) ridge direction, magnitude ``entry_speed * boost``.

        With zero pitch the velocity is horizontal along ``ridge_dir``; a
        positive pitch adds the downhill component ``-speed * sin(pitch)`` and
        shrinks the horizontal one by ``cos(pitch)``.
        """
        rx, ry = self.ridge_dir
        speed = entry_speed * boost
        if self.pitch_deg == 0.0:
            return (rx * speed, ry * speed, 0.0)

        pitch = radians(self.pitch_deg)
        return (rx * speed * cos(pitch), ry * speed * cos(pitch), -speed * sin(pitch))


# --- ballistics -------------------------------------------------------------


def flight_time(origin: Vec3, velocity: Vec3, target_z: float, gravity: float = GRAVITY) -> float:
    """Time to fall from ``origin`` to ``target_z`` at ``velocity`` under ``gravity``.

    ``t = (vz + sqrt(vz^2 + 2 * g * (z0 - target_z))) / g``. Raises ``ValueError``
    for non-positive gravity or a negative discriminant (target unreachable).
    """
    if gravity <= 0:
        raise ValueError(f"gravity must be positive, got {gravity!r}")
    vz = velocity[2]
    discriminant = vz * vz + 2.0 * gravity * (origin[2] - target_z)
    if discriminant < 0:
        raise ValueError(f"target_z {target_z!r} is unreachable from {origin[2]!r}")
    return (vz + sqrt(discriminant)) / gravity


def landing_point(
    origin: Vec3,
    velocity: Vec3,
    target_z: float,
    gravity: float = GRAVITY,
) -> Vec3:
    """Ballistic position at ``target_z``: ``origin + velocity * flight_time``, z = ``target_z``."""
    t = flight_time(origin, velocity, target_z, gravity)
    return (
        origin[0] + velocity[0] * t,
        origin[1] + velocity[1] * t,
        target_z,
    )
