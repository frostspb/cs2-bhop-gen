"""Mirrored surf ramp pairs: two opposed wedges with an airborne crossover.

The rider enters wedge A (``side=-1``, ridge ``(2 * base_width + PAIR_BASE_GAP)
/ 2`` to the LEFT of the travel axis), crosses over onto the face of the
mirrored wedge B (``side=+1``, ridge top ``PAIR_CROSS_DROP`` lower and the same
half gap to the RIGHT of the axis), rides B, and exits at B's ridge end.  Both
wedges form a trough: the vertical walls are on the outside, the surf faces
look towards the travel axis and their low base edges sit ``PAIR_BASE_GAP``
apart (a positive gap: they no longer touch on the axis).  Each wedge is the
single-ramp wedge turned 180 degrees about its own ridge line, so the ridge
lines (entry, crossover, exit) are those of the single ramp.
The wedges are ``PAIR_WEDGE_LENGTH`` long and overlap longitudinally by
``PAIR_OVERLAP``: B starts at ``L * (1 - PAIR_OVERLAP)`` along A, so A's middle
aligns with B's near end and A's far end sits at B's middle.
The ridge gap is derived from the actual wedge width: ``2 * base_width +
PAIR_BASE_GAP`` (the base edges sit ``PAIR_BASE_GAP`` apart on the axis and the
faces never cross; a negative gap overlaps and forms an X); ``PAIR_RIDGE_GAP``
is that value for the default width (256 + 16 = 272).  The landing platform
top sits ``PAIR_EXIT_HEIGHT`` below the pair's exit z (``pair.exit_point()[2]``).
Lateral motion during
the crossover is modelled as constant velocity (a placeholder, like ``BOOST``,
tuned in game): ``v_lat = PAIR_LATERAL_SHIFT / t``.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import hypot, radians, tan

from .aabb import Aabb, Vec2, Vec3
from .ramps import BOOST, SurfRamp, flight_time

PAIR_WEDGE_LENGTH: float = 448.0   # along-travel length of each wedge
PAIR_OVERLAP: float = 0.375        # longitudinal overlap share of A and B
PAIR_BASE_GAP: float = 16.0        # lateral gap between the two base edges on the axis
PAIR_CROSS_GAP: float = -PAIR_WEDGE_LENGTH * PAIR_OVERLAP  # B near end vs A far end (derived)
PAIR_CROSS_DROP: float = 64.0      # B ridge top below A ridge top
PAIR_RIDGE_GAP: float = 2.0 * 128.0 + PAIR_BASE_GAP  # ridge gap at the default width (2 x base_width + PAIR_BASE_GAP)
PAIR_LATERAL_SHIFT: float = 240.0  # rightward rider displacement during the crossover
PAIR_LATERAL_SPEED_MAX: float = 480.0  # validator cap on the crossover lateral speed (actual ~475)
PAIR_EXIT_CLEARANCE: float = 96.0    # free run between B's far end and the landing slab near edge
PAIR_EXIT_HEIGHT: float = 96.0       # landing platform top below the pair's actual exit z
PAIR_EXIT_BOOST: float = 1.39        # exit speed-up of a pair: the rider rides two wedges
PAIR_MIN_MAP_COUNT: int = 24         # maps with at least this many platforms owe one pair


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


def _ridge_top_mid(ramp: SurfRamp) -> Vec3:
    """World point at the middle of the ridge line at ridge-top height."""
    bx, by = ramp.base_dir
    cx, cy, cz = ramp.center
    half_w = ramp.base_width / 2.0
    return (
        cx - bx * half_w,
        cy - by * half_w,
        cz + ramp.height / 2.0,
    )


def pair_wedge_length() -> float:
    """Length of each pair wedge: ``PAIR_WEDGE_LENGTH``."""
    return PAIR_WEDGE_LENGTH


@dataclass(frozen=True)
class RampPair:
    """A mirrored surf ramp pair: entry wedge ``first`` and landing wedge ``second``."""

    first: SurfRamp        # side=-1
    second: SurfRamp       # side=+1

    def __post_init__(self) -> None:
        if self.first.side != -1 or self.second.side != 1:
            raise ValueError(
                f"ramp pair needs sides -1/+1, got {self.first.side!r}/{self.second.side!r}"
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
        """Along-travel span from A near end to B far end: ``L + cross gap + L``."""
        return self.first.length + PAIR_CROSS_GAP + self.second.length

    def exit_point(self) -> Vec3:
        """Exit point of the second wedge (the rider hops from there to the landing)."""
        return self.second.exit_point()

    def exit_velocity(self, entry_speed: float) -> Vec3:
        """Exit velocity of the second wedge at ``entry_speed``.

        The rider is sped up by ``BOOST`` on each wedge, so the pair exits at
        ``entry_speed * PAIR_EXIT_BOOST``.
        """
        return self.second.exit_velocity(entry_speed, boost=PAIR_EXIT_BOOST)

    def crossover(self, entry_speed: float, launch: str = "mid") -> Crossover:
        """Analytic crossover from A's ridge top onto the face of B.

        ``launch`` picks the launch point on A's ridge top: ``"mid"`` is the
        middle of A (the start of the overlap window) and ``"late"`` is A's far
        end.  The rider launches with horizontal forward speed
        ``entry_speed * BOOST`` and constant lateral speed
        ``PAIR_LATERAL_SHIFT / t`` and lands ``p = ridge_gap -
        PAIR_LATERAL_SHIFT`` down B's face from B's ridge line (towards B's
        base, i.e. towards the travel axis), where ``ridge_gap = 2 *
        self.second.base_width + PAIR_BASE_GAP``; with the default width and
        constants that is ``272 - 240 = 32`` (the upper part of the face, ~114 u
        above the base edge at 50 degrees).  Lateral motion is a constant-velocity placeholder.
        """
        if launch == "mid":
            origin = _ridge_top_mid(self.first)
        elif launch == "late":
            origin = _ridge_top_end(self.first)
        else:
            raise ValueError(f"launch must be 'mid' or 'late', got {launch!r}")
        d = self.first.ridge_dir
        r = _right_of(d)
        ridge_gap = 2.0 * self.second.base_width + PAIR_BASE_GAP
        p = ridge_gap - PAIR_LATERAL_SHIFT
        ridge_top_z = self.second.center[2] + self.second.height / 2.0
        target_z = ridge_top_z - p * tan(radians(self.second.slope_deg))
        forward_speed = entry_speed * BOOST
        time = flight_time(origin, (forward_speed, 0.0, 0.0), target_z)
        lateral_speed = abs(PAIR_LATERAL_SHIFT) / time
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

    def corridor_aabb(self, entry_speed: float, launch: str = "mid") -> Aabb:
        """Bounding box of the airborne crossover corridor of one ``launch``.

        Spans from the launch point on A's ridge top to the landing point on
        B's face, the exact box the ``ramp_pair_crossover`` validator sweeps.
        """
        origin = _ridge_top_mid(self.first) if launch == "mid" else _ridge_top_end(self.first)
        return Aabb.from_points([origin, self.crossover(entry_speed, launch).point])


def build_ramp_pair(
    prev_top: float,
    heading: float,
    d: Vec2,
    exit_xy: Vec2,
    entry_offset: float,
    base_width: float,
    slope_deg: float,
) -> RampPair:
    """Place wedge A after ``exit_xy`` and the mirrored wedge B across the gap.

    A's ridge sits ``half_gap`` to the left of the travel axis, B's
    ``half_gap`` to the right, where ``ridge_gap = 2 * base_width +
    PAIR_BASE_GAP`` and ``half_gap = ridge_gap / 2``; each wedge extends its
    base towards the axis, so the box centre sits ``base_width / 2`` *past* the
    ridge line, in the direction of ``base_dir``, and the two base edges sit
    ``PAIR_BASE_GAP`` apart on the axis.  B starts ``L * (1 - PAIR_OVERLAP)``
    along A.
    """
    d = _unit_travel(d)
    wedge_length = PAIR_WEDGE_LENGTH
    if not base_width > 0:
        raise ValueError(f"base_width must be positive, got {base_width!r}")

    width = base_width
    height = width * tan(radians(slope_deg))
    right = _right_of(d)
    ridge_gap = 2.0 * width + PAIR_BASE_GAP
    half_gap = ridge_gap / 2.0

    def wedge_center(along: float, ridge_offset: float, top: float, side: int) -> Vec3:
        bx, by = (-side * d[1], side * d[0])  # base_dir of a wedge with this side
        return (
            exit_xy[0] + d[0] * along + right[0] * ridge_offset + bx * width / 2.0,
            exit_xy[1] + d[1] * along + right[1] * ridge_offset + by * width / 2.0,
            top - height / 2.0,
        )

    a_along = entry_offset + wedge_length / 2.0
    first = SurfRamp(
        center=wedge_center(a_along, -half_gap, prev_top, -1),
        length=wedge_length,
        base_width=width,
        slope_deg=slope_deg,
        heading=heading,
        side=-1,
    )

    b_along = entry_offset + wedge_length * (1.0 - PAIR_OVERLAP) + wedge_length / 2.0
    second = SurfRamp(
        center=wedge_center(b_along, half_gap, prev_top - PAIR_CROSS_DROP, 1),
        length=wedge_length,
        base_width=width,
        slope_deg=slope_deg,
        heading=heading,
        side=1,
    )
    return RampPair(first=first, second=second)
