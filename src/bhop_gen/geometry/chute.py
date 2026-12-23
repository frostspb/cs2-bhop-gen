"""Chute descent: a V-shaped trough of two opposed pitched surf wedges.

The trough is assembled from two :class:`SurfRamp` wedges whose ridges run
parallel to the travel direction at ``+/- CHUTE_WIDTH / 2`` from the travel
axis and whose base edges meet on the axis (a ``\\ /`` valley).  Both wedges
are pitched longitudinally so the ridge tops at the entry end sit flush with
the upper platform top and the valley line descends ``CHUTE_DROP`` over
``CHUTE_LENGTH`` of horizontal travel.

The pitch follows from the preset lateral slope: the lateral height is
``h = CHUTE_WEDGE_WIDTH * tan(slope_deg)``; a rigid pitch ``p`` drops the far
ridge end by ``CHUTE_LENGTH * tan(p)`` and shrinks the lateral drop to
``h * cos(p)``.  Setting the horizontal ridge run to ``CHUTE_LENGTH`` and the
total drop to ``CHUTE_DROP`` solves
``CHUTE_LENGTH * tan(p) + h * cos(p) = CHUTE_DROP``: ``p = 10.42480 deg`` at
50 deg (``h = 152.544``) and ``p = 9.29973 deg`` at 52 deg (``h = 163.833``).
The ridge-line drop ``CHUTE_LENGTH * tan(p)`` (105.97 u at 50 deg) is the only
drop along travel; the rest is the lateral height of the face.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from math import atan2, cos, degrees, hypot, radians, sin, sqrt, tan

from .aabb import Aabb, Vec2, Vec3
from .ballistics import SV_GRAVITY
from .ramps import SLOPE_MAX, SLOPE_MIN, SurfRamp, unit_direction

CHUTE_WIDTH: float = 256.0        # ridge-to-ridge width across the travel direction
CHUTE_WEDGE_WIDTH: float = 128.0  # base width of each wedge (ridge to axis)
CHUTE_LENGTH: float = 576.0       # horizontal travel of the valley line (entry to exit)
CHUTE_DROP: float = 256.0         # vertical descent from the upper platform top to the exit
CHUTE_EXIT_CLEARANCE: float = 96.0  # free run from the chute far edge to the landing slab
CHUTE_ENTRY_LIP: float = 0.0      # ridge top below the upper platform top (flush)


@lru_cache(maxsize=None)
def _chute_shape(slope_deg: float) -> tuple[float, float, float]:
    """``(pitch_rad, ridge_length, lateral_height)`` for ``slope_deg``."""
    if not SLOPE_MIN <= slope_deg <= SLOPE_MAX:
        raise ValueError(
            f"slope_deg must be within {SLOPE_MIN}..{SLOPE_MAX}, got {slope_deg!r}"
        )

    height = CHUTE_WEDGE_WIDTH * tan(radians(slope_deg))
    if height >= CHUTE_DROP:
        raise ValueError(
            f"lateral height {height:.3f} must stay below CHUTE_DROP {CHUTE_DROP}"
        )

    def residual(pitch: float) -> float:
        return CHUTE_LENGTH * tan(pitch) + height * cos(pitch) - CHUTE_DROP

    low, high = 0.0, radians(SLOPE_MAX)
    for _ in range(80):
        mid = (low + high) / 2.0
        if residual(mid) < 0.0:
            low = mid
        else:
            high = mid
    pitch = (low + high) / 2.0
    return pitch, CHUTE_LENGTH / cos(pitch), height


def _seg_distance(a1: Vec2, a2: Vec2, b1: Vec2, b2: Vec2) -> float:
    """Minimum 2D distance between segments ``a1a2`` and ``b1b2`` (0.0 when they cross)."""
    def cross(o: Vec2, p: Vec2, q: Vec2) -> float:
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])

    def pseg(p: Vec2, a: Vec2, b: Vec2) -> float:
        dx, dy = b[0] - a[0], b[1] - a[1]
        if dx == 0.0 and dy == 0.0:
            return hypot(p[0] - a[0], p[1] - a[1])
        t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
        return hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)

    if (cross(b1, b2, a1) > 0) != (cross(b1, b2, a2) > 0) and (cross(a1, a2, b1) > 0) != (cross(a1, a2, b2) > 0):
        return 0.0
    return min(pseg(a1, b1, b2), pseg(a2, b1, b2), pseg(b1, a1, a2), pseg(b2, a1, a2))


def _point_in_polygon(p: Vec2, poly: tuple[Vec2, ...]) -> bool:
    """True when ``p`` sits inside or on the boundary of the convex ``poly``."""
    pos = neg = False
    for i, a in enumerate(poly):
        b = poly[(i + 1) % len(poly)]
        cross = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
        pos, neg = pos or cross > 0, neg or cross < 0
    return not (pos and neg)


def _point_in_box(p: Vec2, box: Aabb) -> bool:
    """True when ``p`` sits inside or on the boundary of ``box`` in XY."""
    return box.min[0] <= p[0] <= box.max[0] and box.min[1] <= p[1] <= box.max[1]


def _box_corners(box: Aabb) -> tuple[Vec2, ...]:
    return ((box.min[0], box.min[1]), (box.max[0], box.min[1]),
            (box.max[0], box.max[1]), (box.min[0], box.max[1]))


def _polygons_overlap(a: tuple[Vec2, ...], b: tuple[Vec2, ...]) -> bool:
    """True when convex polygons ``a`` and ``b`` overlap with positive area (SAT)."""
    for poly in (a, b):
        for index, p in enumerate(poly):
            q = poly[(index + 1) % len(poly)]
            axis = (q[1] - p[1], -(q[0] - p[0]))
            length = hypot(axis[0], axis[1])
            if length == 0.0:
                continue
            nx, ny = axis[0] / length, axis[1] / length
            a_proj = [x * nx + y * ny for x, y in a]
            b_proj = [x * nx + y * ny for x, y in b]
            if min(max(a_proj), max(b_proj)) - max(min(a_proj), min(b_proj)) <= 1e-9:
                return False
    return True


@dataclass(frozen=True)
class Chute:
    """A V-shaped chute descent: two opposed longitudinally pitched wedges."""

    entry: Vec3        # upper platform top on the travel axis at the chute entry edge
    slope_deg: float   # lateral face slope of both wedges, SLOPE_MIN..SLOPE_MAX
    heading: float     # travel direction, degrees (0 = +X, 90 = +Y)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Raise ``ValueError`` unless the slope is within range."""
        if not SLOPE_MIN <= self.slope_deg <= SLOPE_MAX:
            raise ValueError(
                f"slope_deg must be within {SLOPE_MIN}..{SLOPE_MAX}, got {self.slope_deg!r}"
            )
        _chute_shape(self.slope_deg)

    @property
    def travel(self) -> Vec2:
        """Unit horizontal direction of travel (``heading``)."""
        return unit_direction(self.heading)

    @property
    def pitch_deg(self) -> float:
        """Longitudinal pitch (degrees) that makes the rigid trough drop ``CHUTE_DROP``."""
        return degrees(_chute_shape(self.slope_deg)[0])

    @property
    def ridge_length(self) -> float:
        """3D length of each wedge's ridge: ``CHUTE_LENGTH / cos(pitch)``."""
        return _chute_shape(self.slope_deg)[1]

    @property
    def extent(self) -> float:
        """Horizontal distance from the entry edge to the far edge of the wedges."""
        pitch, _, height = _chute_shape(self.slope_deg)
        return CHUTE_LENGTH + height * sin(pitch)

    @property
    def entry_run(self) -> float:
        """Horizontal distance from the entry edge to the near ridge-top ends."""
        pitch, _, height = _chute_shape(self.slope_deg)
        return height * sin(pitch)

    def _wedge(self, side: int) -> SurfRamp:
        pitch, ridge_length, height = _chute_shape(self.slope_deg)
        d = self.travel
        right = (d[1], -d[0])
        left = (-d[1], d[0])
        base_dir = (side * left[0], side * left[1])
        ridge_half = CHUTE_WIDTH / 2.0
        # The valley near end (base_start) sits at the entry edge; the wedge
        # centre is half the ridge length ahead plus the pitch shift.
        axial = CHUTE_LENGTH / 2.0 + height * sin(pitch) / 2.0
        center_z = self.entry[2] - CHUTE_DROP / 2.0
        ridge_x = self.entry[0] + d[0] * axial + right[0] * side * ridge_half
        ridge_y = self.entry[1] + d[1] * axial + right[1] * side * ridge_half
        half = CHUTE_WEDGE_WIDTH / 2.0
        return SurfRamp(
            center=(
                ridge_x + base_dir[0] * half,
                ridge_y + base_dir[1] * half,
                center_z,
            ),
            length=ridge_length,
            base_width=CHUTE_WEDGE_WIDTH,
            slope_deg=self.slope_deg,
            heading=self.heading,
            side=side,
            pitch_deg=degrees(pitch),
        )

    @property
    def ramps(self) -> tuple[SurfRamp, SurfRamp]:
        """Both wedges in order: left (``side=-1``) then right (``side=+1``)."""
        return (self._wedge(-1), self._wedge(1))

    @property
    def aabb(self) -> Aabb:
        """Axis-aligned bounds of every wedge vertex."""
        return Aabb.from_points([v for ramp in self.ramps for v in ramp.vertices()])

    @property
    def footprint(self) -> tuple[Vec2, Vec2, Vec2, Vec2]:
        """Oriented XY rectangle: start-left, start-right, end-right, end-left."""
        d = self.travel
        left = (-d[1], d[0])
        half = CHUTE_WIDTH / 2.0
        (ex, ey) = (self.entry[0], self.entry[1])
        far = self.extent
        return (
            (ex + left[0] * half, ey + left[1] * half),
            (ex - left[0] * half, ey - left[1] * half),
            (ex + d[0] * far - left[0] * half, ey + d[1] * far - left[1] * half),
            (ex + d[0] * far + left[0] * half, ey + d[1] * far + left[1] * half),
        )

    def footprint_distance(self, box: Aabb) -> float:
        """2D distance from :attr:`footprint` to the XY rectangle of ``box`` (0.0 when touching)."""
        poly = self.footprint
        rect = _box_corners(box)
        if any(_point_in_box(p, box) for p in poly) or any(_point_in_polygon(c, poly) for c in rect):
            return 0.0
        return min(
            _seg_distance(poly[i], poly[(i + 1) % 4], rect[j], rect[(j + 1) % 4])
            for i in range(4)
            for j in range(4)
        )

    @property
    def wedge_footprints(self) -> tuple[tuple[Vec2, Vec2, Vec2, Vec2], ...]:
        """XY parallelograms of both wedge solids: base-start, base-end, ridge-end, ridge-start.

        The near/far edges slant forward by ``entry_run`` between the valley
        axis and the ridges, so the true solid footprints are narrower than the
        bounding :attr:`footprint` rectangle.
        """
        result = []
        for ramp in self.ramps:
            vertices = ramp.vertices()
            result.append((
                vertices[2][:2], vertices[3][:2], vertices[1][:2], vertices[0][:2],
            ))
        return (result[0], result[1])

    def footprint_overlaps(self, box: Aabb) -> bool:
        """True when either wedge's solid XY footprint overlaps ``box`` in area."""
        rect = _box_corners(box)
        return any(_polygons_overlap(poly, rect) for poly in self.wedge_footprints)

    def exit_origin(self) -> Vec3:
        """Ballistic launch point: the ridge-top far end of the right wedge (``side=+1``).

        Both wedges are mirror images, so either ridge far end is a valid exit;
        the right wedge is chosen for consistency with the ramp pair, which
        launches from its ``side=+1`` wedge.
        """
        return self.ramps[1].vertices()[1]

    def exit_point(self) -> Vec3:
        """Valley line far end: ``entry + travel * CHUTE_LENGTH`` at ``entry.z - CHUTE_DROP``."""
        d = self.travel
        return (
            self.entry[0] + d[0] * CHUTE_LENGTH,
            self.entry[1] + d[1] * CHUTE_LENGTH,
            self.entry[2] - CHUTE_DROP,
        )

    def exit_velocity(self, entry_speed: float) -> Vec3:
        """Exit velocity: gravity accelerates the rider over the ridge-line drop.

        Only the longitudinal pitch accelerates the rider along travel: the
        ridge-line drop is ``CHUTE_LENGTH * tan(pitch)`` (the rest of
        ``CHUTE_DROP`` is the lateral height of the surfed face).  Mirroring the
        old slab formula and :meth:`SurfRamp.exit_velocity` pitch components::

            v_in = entry_speed * cos(pitch)
            v_out = sqrt(v_in**2 + 2 * g * CHUTE_LENGTH * tan(pitch))
            velocity = (travel * v_out * cos(pitch), -v_out * sin(pitch))

        This is the ridge-drop-only model; ``CHUTE_EXIT_SPEED_MAX`` is checked
        against its horizontal component by the reachability validator.
        """
        pitch = radians(self.pitch_deg)
        cp, sp = cos(pitch), sin(pitch)
        v_in = entry_speed * cp
        ridge_drop = CHUTE_LENGTH * tan(pitch)
        v_out = sqrt(v_in * v_in + 2.0 * SV_GRAVITY * ridge_drop)
        d = self.travel
        return (d[0] * v_out * cp, d[1] * v_out * cp, -v_out * sp)

    def exit_speed(self, entry_speed: float) -> float:
        """Horizontal component of :meth:`exit_velocity` at ``entry_speed`` (u/s)."""
        vx, vy, _ = self.exit_velocity(entry_speed)
        return hypot(vx, vy)


def build_chute(entry_edge: Vec3, travel: Vec2, slope_deg: float) -> Chute:
    """Place a chute at ``entry_edge``, the top of the exit edge of the upper platform.

    ``entry_edge`` is the point on the upper platform exit edge (platform top)
    where the travel axis crosses the edge; the valley near end starts there
    and the ridge tops sit flush with the platform top at ``CHUTE_ENTRY_LIP``.
    """
    if not abs(hypot(travel[0], travel[1]) - 1.0) <= 1e-6:
        raise ValueError(f"travel must be a unit vector, got {travel!r}")
    heading = degrees(atan2(travel[1], travel[0]))
    entry = (entry_edge[0], entry_edge[1], entry_edge[2] - CHUTE_ENTRY_LIP)
    return Chute(entry=entry, slope_deg=slope_deg, heading=heading)
