"""Chute descent: a sloped surf slab flanked by two raised curb wedges.

The chute is a U-shaped slide assembled from three :class:`SurfRamp` wedges
turned "ridge across the travel direction": every wedge's ridge line is
perpendicular to the travel unit vector ``d`` and its surf face descends along
``d`` towards the base line, the drop-off edge at the far end.  The slab spans
the full chute width; the two curbs are narrow raised rails on either side,
``CHUTE_CURB_HEIGHT`` above the slab face, that keep the rider in.

``SurfRamp`` defines ``ridge_dir = unit_direction(heading)`` and
``base_dir = side * (-ry, rx)``, the face descending towards ``base_dir``.  A
wedge whose face descends along ``d`` therefore uses ``side = +1`` and
``heading = atan2(-d.x, d.y)``: the ridge runs across ``d`` and ``base_dir == d``.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import atan2, cos, degrees, hypot, radians, sin, sqrt, tan

from .aabb import Aabb, Vec2, Vec3
from .ballistics import SV_GRAVITY
from .ramps import SLOPE_MAX, SLOPE_MIN, SurfRamp, unit_direction

CHUTE_WIDTH: float = 128.0       # slab width across the travel direction (= wedge length)
CHUTE_CURB_WIDTH: float = 16.0   # curb rail width across the travel direction
CHUTE_CURB_HEIGHT: float = 24.0  # curb face rise above the slab face
CHUTE_ENTRY_GAP: float = 64.0    # horizontal gap from the platform edge to the ridge line
CHUTE_ENTRY_LIP: float = 8.0     # ridge top below the upper platform top


def _surf_heading(d: Vec2) -> float:
    """``SurfRamp`` heading (degrees) whose face descends along unit travel ``d``.

    With ``side = +1`` the wedge's ``base_dir == (-ridge_dir.y, ridge_dir.x)``;
    ``heading = atan2(-d.x, d.y)`` makes that equal ``d`` and the ridge
    perpendicular to it.  Raises ``ValueError`` when ``d`` is not a unit vector.
    """
    if not abs(hypot(d[0], d[1]) - 1.0) <= 1e-6:
        raise ValueError(f"travel must be a unit vector, got {d!r}")

    return degrees(atan2(-d[0], d[1]))


def _wedge(ridge: Vec3, d: Vec2, length: float, base_width: float, slope_deg: float) -> SurfRamp:
    """A ``side=+1`` wedge whose ridge-top centre sits at ``ridge`` and face descends along ``d``.

    ``SurfRamp.center`` is the box centre: half a base width down-slope from the
    ridge, half a wedge height below it.
    """
    height = base_width * tan(radians(slope_deg))
    half = base_width / 2.0
    return SurfRamp(
        center=(ridge[0] + d[0] * half, ridge[1] + d[1] * half, ridge[2] - height / 2.0),
        length=length,
        base_width=base_width,
        slope_deg=slope_deg,
        heading=_surf_heading(d),
        side=1,
    )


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


@dataclass(frozen=True)
class Chute:
    """A sloped chute: one slab wedge flanked by two raised curb wedges."""

    entry: Vec3      # slab ridge-top centre; z = upper platform top - CHUTE_ENTRY_LIP
    drop: float      # vertical descent of the slab face
    slope_deg: float
    heading: float   # travel direction, degrees (0 = +X, 90 = +Y)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Raise ``ValueError`` unless ``drop > 0`` and the slope is within range."""
        if not self.drop > 0:
            raise ValueError(f"drop must be positive, got {self.drop!r}")
        if not SLOPE_MIN <= self.slope_deg <= SLOPE_MAX:
            raise ValueError(
                f"slope_deg must be within {SLOPE_MIN}..{SLOPE_MAX}, got {self.slope_deg!r}"
            )
        for ramp in self.ramps:
            ramp.validate()

    @property
    def travel(self) -> Vec2:
        """Unit horizontal direction the slab face descends along (``heading``)."""
        return unit_direction(self.heading)

    @property
    def slab(self) -> SurfRamp:
        """The chute floor: a wedge as wide as the chute, dropping ``drop``."""
        base_width = self.drop / tan(radians(self.slope_deg))
        return _wedge(self.entry, self.travel, CHUTE_WIDTH, base_width, self.slope_deg)

    @property
    def curbs(self) -> tuple[SurfRamp, SurfRamp]:
        """The two raised rails, one on each side of the slab.

        Each curb is a wedge of the same slope, ``CHUTE_CURB_HEIGHT`` taller than
        the slab.  Its ridge is shifted back along ``-d`` by
        ``CHUTE_CURB_HEIGHT / tan(slope)`` so its base line shares the slab base
        line, which places the ridge ``2 * CHUTE_CURB_HEIGHT`` above ``entry``
        (the back shift alone already follows the slab plane by
        ``CHUTE_CURB_HEIGHT``), leaving both curb faces exactly
        ``CHUTE_CURB_HEIGHT`` above the slab face.
        """
        d = self.travel
        rx, ry = self.slab.ridge_dir
        k = CHUTE_CURB_HEIGHT / tan(radians(self.slope_deg))
        offset = (CHUTE_WIDTH + CHUTE_CURB_WIDTH) / 2.0
        base_width = (self.drop + CHUTE_CURB_HEIGHT) / tan(radians(self.slope_deg))
        ridge_z = self.entry[2] + 2.0 * CHUTE_CURB_HEIGHT
        curbs = []
        for sign in (1.0, -1.0):
            ridge = (
                self.entry[0] + rx * offset * sign - d[0] * k,
                self.entry[1] + ry * offset * sign - d[1] * k,
                ridge_z,
            )
            curbs.append(_wedge(ridge, d, CHUTE_CURB_WIDTH, base_width, self.slope_deg))
        return (curbs[0], curbs[1])

    @property
    def ramps(self) -> tuple[SurfRamp, ...]:
        """All three wedges in order: ``(slab, curb_a, curb_b)``."""
        return (self.slab, *self.curbs)

    @property
    def aabb(self) -> Aabb:
        """Axis-aligned bounds of every wedge vertex."""
        return Aabb.from_points([v for ramp in self.ramps for v in ramp.vertices()])

    @property
    def slab_footprint(self) -> tuple[Vec2, Vec2, Vec2, Vec2]:
        """SLAB-only rectangle in XY: start-left, start-right, end-right, end-left.

        Start line through ``entry``, end through :meth:`exit_point`; half
        ``CHUTE_WIDTH / 2`` along the left-normal.  Only the slab must stay off a
        platform: the chute AABB is fat (rotated; curbs rise above the platform top).
        """
        d = self.travel
        nx, ny = -d[1], d[0]
        half = CHUTE_WIDTH / 2.0
        (ex, ey), (bx, by) = self.entry[:2], self.exit_point()[:2]
        return (
            (ex + nx * half, ey + ny * half), (ex - nx * half, ey - ny * half),
            (bx - nx * half, by - ny * half), (bx + nx * half, by + ny * half),
        )

    def footprint_distance(self, box: Aabb) -> float:
        """2D distance from :attr:`slab_footprint` to the XY rectangle of ``box`` (0.0 when touching).

        The rotated chute AABB false-positives against axis-aligned platforms; only
        the slab footprint must stay off them.
        """
        poly = self.slab_footprint
        x0, y0, x1, y1 = box.min[0], box.min[1], box.max[0], box.max[1]
        rect = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
        if any(_point_in_box(p, box) for p in poly) or any(_point_in_polygon(c, poly) for c in rect):
            return 0.0
        return min(
            _seg_distance(poly[i], poly[(i + 1) % 4], rect[j], rect[(j + 1) % 4])
            for i in range(4)
            for j in range(4)
        )

    def exit_point(self) -> Vec3:
        """Centre of the slab base edge: ``entry + travel * base_width`` at ``entry.z - drop``."""
        d = self.travel
        base_width = self.drop / tan(radians(self.slope_deg))
        return (
            self.entry[0] + d[0] * base_width,
            self.entry[1] + d[1] * base_width,
            self.entry[2] - self.drop,
        )

    def exit_velocity(self, entry_speed: float) -> Vec3:
        """Down-slope exit velocity: gravity accel along the slope, direction ``travel``."""
        theta = radians(self.slope_deg)
        v_in = entry_speed * cos(theta)
        slope_length = self.drop / sin(theta)
        v_out = sqrt(v_in * v_in + 2.0 * SV_GRAVITY * sin(theta) * slope_length)
        d = self.travel
        return (d[0] * v_out * cos(theta), d[1] * v_out * cos(theta), -v_out * sin(theta))


def build_chute(entry_edge: Vec3, travel: Vec2, drop: float, slope_deg: float) -> Chute:
    """Place a chute after ``entry_edge``, the top of the exit edge of the upper platform.

    ``entry_edge`` is a point on the upper platform exit edge (platform top);
    the slab ridge line sits ``CHUTE_ENTRY_GAP`` further along ``travel`` and
    ``CHUTE_ENTRY_LIP`` below the platform top.
    """
    heading = degrees(atan2(travel[1], travel[0]))
    entry = (
        entry_edge[0] + travel[0] * CHUTE_ENTRY_GAP,
        entry_edge[1] + travel[1] * CHUTE_ENTRY_GAP,
        entry_edge[2] - CHUTE_ENTRY_LIP,
    )
    return Chute(entry=entry, drop=drop, slope_deg=slope_deg, heading=heading)
