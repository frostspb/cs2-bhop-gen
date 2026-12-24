"""Chute descent: a U-shaped trough of three straight inclined brushes.

The trough is a flat inclined floor of width ``CHUTE_FLOOR_WIDTH`` flanked by
two vertical side walls of height ``CHUTE_WALL_HEIGHT`` at both floor edges
(outer width ``CHUTE_WIDTH = CHUTE_FLOOR_WIDTH + 2 * CHUTE_WALL_THICKNESS``).
All three brushes share the same inclined floor line: entry flush with the
upper platform top and exit ``CHUTE_DROP`` below it after ``CHUTE_LENGTH`` of
horizontal travel.  The floor pitch is derived from the drop and length,
``atan(CHUTE_DROP / CHUTE_LENGTH) = 23.9622 deg`` (within 22..25 deg), so
``CHUTE_LENGTH * tan(CHUTE_PITCH_DEG) == CHUTE_DROP`` to machine precision.

Each brush is a vertically sheared box: its top/bottom faces follow the floor
incline while its end faces stay vertical, so the entry edge sits flush on the
platform exit face and the far edge is exactly ``CHUTE_LENGTH`` ahead of the
entry with no wedge overhang.  The side walls are extruded vertically from the
floor edges (bottom line on the floor top, top line parallel to the incline),
so every solid starts and ends with the floor horizontally.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import atan2, cos, degrees, hypot, isfinite, radians, sin, sqrt, tan

from .aabb import Aabb, Vec2, Vec3
from .ballistics import SV_GRAVITY
from .ramps import unit_direction

CHUTE_FLOOR_WIDTH: float = 112.0      # clear floor width between the side walls
CHUTE_FLOOR_THICKNESS: float = 16.0   # vertical thickness of the floor slab
CHUTE_WALL_HEIGHT: float = 56.0       # side wall height above the floor top
CHUTE_WALL_THICKNESS: float = 16.0    # lateral thickness of each side wall
CHUTE_WIDTH: float = CHUTE_FLOOR_WIDTH + 2.0 * CHUTE_WALL_THICKNESS  # outer width (144)
CHUTE_LENGTH: float = 576.0           # horizontal travel from entry edge to exit edge
CHUTE_DROP: float = 256.0             # vertical descent from the upper platform top to the exit
CHUTE_PITCH_DEG: float = degrees(atan2(CHUTE_DROP, CHUTE_LENGTH))  # derived ~23.9622 deg
CHUTE_EXIT_CLEARANCE: float = 112.0   # horizontal gap from the chute far edge to the landing slab
CHUTE_EXIT_DROP: float = 96.0         # landing slab top below the chute exit edge
CHUTE_ENTRY_LIP: float = 0.0          # floor entry edge below the upper platform top (flush)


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
class ChuteBrush:
    """One sheared box brush of the trough: a floor or a side wall."""

    role: str          # ``"floor"``, ``"wall_left"`` or ``"wall_right"``
    center: Vec3       # brush centre
    along: Vec3        # full local-X span vector (horizontal travel + drop)
    lateral: Vec3      # full local-Y span vector (across the trough)
    vertical: Vec3     # full local-Z span vector (world vertical)

    def vertices(self) -> tuple[Vec3, ...]:
        """All eight world corners of the brush."""
        result: list[Vec3] = []
        for sx in (-0.5, 0.5):
            for sy in (-0.5, 0.5):
                for sz in (-0.5, 0.5):
                    result.append(tuple(
                        self.center[i]
                        + sx * self.along[i]
                        + sy * self.lateral[i]
                        + sz * self.vertical[i]
                        for i in range(3)
                    ))
        return tuple(result)

    @property
    def aabb(self) -> Aabb:
        """Axis-aligned bounds of :meth:`vertices`."""
        return Aabb.from_points(self.vertices())


@dataclass(frozen=True)
class Chute:
    """A U-shaped chute descent of three straight inclined brushes."""

    entry: Vec3       # upper platform top on the travel axis at the chute entry edge
    heading: float    # travel direction, degrees (0 = +X, 90 = +Y)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Raise ``ValueError`` when the entry point or heading is not finite."""
        if not all(isfinite(value) for value in self.entry) or not isfinite(self.heading):
            raise ValueError("chute entry and heading must be finite")
        if not abs(CHUTE_LENGTH * tan(radians(CHUTE_PITCH_DEG)) - CHUTE_DROP) <= 1e-6:
            raise ValueError("CHUTE_PITCH_DEG does not reproduce CHUTE_DROP")

    @property
    def travel(self) -> Vec2:
        """Unit horizontal direction of travel (``heading``)."""
        return unit_direction(self.heading)

    @property
    def pitch_deg(self) -> float:
        """Floor pitch in degrees (derived from the drop and horizontal length)."""
        return CHUTE_PITCH_DEG

    @property
    def slope_length(self) -> float:
        """3D length of the inclined floor: ``hypot(CHUTE_LENGTH, CHUTE_DROP)``."""
        return hypot(CHUTE_LENGTH, CHUTE_DROP)

    @property
    def extent(self) -> float:
        """Horizontal distance from the entry edge to the far edge of the chute."""
        return CHUTE_LENGTH

    def _mid_top(self) -> Vec3:
        d = self.travel
        return (
            self.entry[0] + d[0] * CHUTE_LENGTH / 2.0,
            self.entry[1] + d[1] * CHUTE_LENGTH / 2.0,
            self.entry[2] - CHUTE_DROP / 2.0,
        )

    def _left(self) -> Vec2:
        d = self.travel
        return (-d[1], d[0])

    def _along_span(self) -> Vec3:
        d = self.travel
        return (d[0] * CHUTE_LENGTH, d[1] * CHUTE_LENGTH, -CHUTE_DROP)

    def _wall(self, role: str, sign: float) -> ChuteBrush:
        left = self._left()
        offset = sign * (CHUTE_FLOOR_WIDTH + CHUTE_WALL_THICKNESS) / 2.0
        mid = self._mid_top()
        return ChuteBrush(
            role=role,
            center=(
                mid[0] + left[0] * offset,
                mid[1] + left[1] * offset,
                mid[2] + CHUTE_WALL_HEIGHT / 2.0,
            ),
            along=self._along_span(),
            lateral=(left[0] * CHUTE_WALL_THICKNESS, left[1] * CHUTE_WALL_THICKNESS, 0.0),
            vertical=(0.0, 0.0, CHUTE_WALL_HEIGHT),
        )

    @property
    def brushes(self) -> tuple[ChuteBrush, ChuteBrush, ChuteBrush]:
        """All three brushes in order: floor, left wall, right wall."""
        mid = self._mid_top()
        left = self._left()
        floor = ChuteBrush(
            role="floor",
            center=(mid[0], mid[1], mid[2] - CHUTE_FLOOR_THICKNESS / 2.0),
            along=self._along_span(),
            lateral=(left[0] * CHUTE_FLOOR_WIDTH, left[1] * CHUTE_FLOOR_WIDTH, 0.0),
            vertical=(0.0, 0.0, CHUTE_FLOOR_THICKNESS),
        )
        return (floor, self._wall("wall_left", 1.0), self._wall("wall_right", -1.0))

    @property
    def floor(self) -> ChuteBrush:
        """The inclined floor brush."""
        return self.brushes[0]

    @property
    def walls(self) -> tuple[ChuteBrush, ChuteBrush]:
        """Both side wall brushes: left then right of the travel direction."""
        brushes = self.brushes
        return (brushes[1], brushes[2])

    @property
    def aabb(self) -> Aabb:
        """Axis-aligned bounds of every chute brush."""
        return Aabb.from_points([v for brush in self.brushes for v in brush.vertices()])

    @property
    def footprint(self) -> tuple[Vec2, Vec2, Vec2, Vec2]:
        """Outer oriented XY rectangle: start-left, start-right, end-right, end-left."""
        d = self.travel
        left = self._left()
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

    def footprint_overlaps(self, box: Aabb) -> bool:
        """True when the outer chute XY footprint overlaps ``box`` in positive area."""
        return _polygons_overlap(self.footprint, _box_corners(box))

    def exit_point(self) -> Vec3:
        """Floor centre at the exit edge: ``entry + travel * CHUTE_LENGTH``, ``CHUTE_DROP`` below."""
        d = self.travel
        return (
            self.entry[0] + d[0] * CHUTE_LENGTH,
            self.entry[1] + d[1] * CHUTE_LENGTH,
            self.entry[2] - CHUTE_DROP,
        )

    def exit_origin(self) -> Vec3:
        """Ballistic launch point: the centre of the floor at the exit edge."""
        return self.exit_point()

    def exit_velocity(self, entry_speed: float) -> Vec3:
        """Exit velocity from the slope speed over the full drop.

        The rider enters along the floor at speed ``entry_speed``::

            v_in = entry_speed * cos(pitch)
            v_out = sqrt(v_in**2 + 2 * g * CHUTE_DROP)
            velocity = (travel * v_out * cos(pitch), -v_out * sin(pitch))
        """
        pitch = radians(self.pitch_deg)
        cp, sp = cos(pitch), sin(pitch)
        v_in = entry_speed * cp
        v_out = sqrt(v_in * v_in + 2.0 * SV_GRAVITY * CHUTE_DROP)
        d = self.travel
        return (d[0] * v_out * cp, d[1] * v_out * cp, -v_out * sp)

    def exit_speed(self, entry_speed: float) -> float:
        """Horizontal component of :meth:`exit_velocity` at ``entry_speed`` (u/s)."""
        vx, vy, _ = self.exit_velocity(entry_speed)
        return hypot(vx, vy)


def build_chute(entry_edge: Vec3, travel: Vec2) -> Chute:
    """Place a U chute at ``entry_edge``, on the upper platform exit edge top.

    ``entry_edge`` is the point on the upper platform exit edge (platform top)
    where the travel axis crosses the edge; the floor entry edge starts there
    at ``CHUTE_ENTRY_LIP`` below the platform top.
    """
    if not abs(hypot(travel[0], travel[1]) - 1.0) <= 1e-6:
        raise ValueError(f"travel must be a unit vector, got {travel!r}")
    heading = degrees(atan2(travel[1], travel[0]))
    entry = (entry_edge[0], entry_edge[1], entry_edge[2] - CHUTE_ENTRY_LIP)
    return Chute(entry=entry, heading=heading)
