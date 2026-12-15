"""Surf ramps: travel physics helpers and wedge-shaped ``CMapMesh`` brushes."""

from __future__ import annotations

from dataclasses import dataclass
from math import radians, sqrt, tan

from bhop_gen.kv3 import Element, clone

from .aabb import Aabb
from .mesh import (
    FACE_VERTEX_ARRAY,
    MESH_TYPE,
    VERTEX_ARRAY,
    _format_vec3,
    _positions,
    _stream_values,
    _vec2,
    _vec3,
    _write_stream,
    find_meshes,
    fmt_float,
    set_origin,
)
from .trajectory import unit_direction

Vec3 = tuple[float, float, float]
Vec2 = tuple[float, float]
Vec4 = tuple[float, float, float, float]
Matrix = tuple[Vec3, Vec3, Vec3]

BOOST: float = 1.1            # riding speed-up along the ridge (placeholder, tuned in game)
GRAVITY: float = 800.0        # Source 2 units / s^2
SLOPE_MIN, SLOPE_MAX = 45.0, 55.0

#: Prototype -> canonical rotation ``P`` (rows): ``P(x, y, z) = (y, -x, z)``.
#: Maps the prototype frame (ridge along local X, base towards +Y) to the
#: canonical frame (ridge along +Y, base towards +X); orthogonal, ``det = +1``.
PROTOTYPE_ROTATION: Matrix = (
    (0.0, 1.0, 0.0),
    (-1.0, 0.0, 0.0),
    (0.0, 0.0, 1.0),
)

MAP_UNITS_PER_UV_UNIT = 64.0  # texcoord density of the wedge prototype (64 map units per uv unit)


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
        foot_start = (ridge_top_start[0], ridge_top_start[1], ridge_top_start[2] - self.height)
        foot_end = (ridge_top_end[0], ridge_top_end[1], ridge_top_end[2] - self.height)
        return (ridge_top_start, ridge_top_end, base_start, base_end, foot_start, foot_end)

    @property
    def aabb(self) -> Aabb:
        """Axis-aligned bounds of :meth:`vertices`."""
        return Aabb.from_points(self.vertices())

    def exit_point(self) -> Vec3:
        """``center + ridge_dir * (length / 2)``; the z coordinate stays at ``center.z``."""
        cx, cy, cz = self.center
        rx, ry = self.ridge_dir
        half = self.length / 2.0
        return (cx + rx * half, cy + ry * half, cz)

    def exit_velocity(self, entry_speed: float, boost: float = BOOST) -> Vec3:
        """Horizontal exit velocity along ``ridge_dir`` with magnitude ``entry_speed * boost``.

        There is no downhill component: the rider strafes along the ridge and
        does not slide down the slope.
        """
        rx, ry = self.ridge_dir
        speed = entry_speed * boost
        return (rx * speed, ry * speed, 0.0)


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


# --- wedge prototype -> mesh ------------------------------------------------


def wedge_prototype(root: Element) -> Element:
    """The single ``CMapMesh`` in ``root``'s subtree (``root`` included)."""
    meshes = find_meshes(root)
    if len(meshes) != 1:
        raise ValueError(f"expected exactly one {MESH_TYPE}, found {len(meshes)}")
    return meshes[0]


def _vec4(value: str) -> Vec4:
    x, y, z, w = (float(part) for part in value.split())
    return (x, y, z, w)


def _int_array(mesh: Element, key: str) -> list[int]:
    mesh_data = mesh.get("meshData")
    if not isinstance(mesh_data, Element):
        raise ValueError(f"{MESH_TYPE} without a meshData element")
    values = mesh_data.get(key)
    if not isinstance(values, list):
        raise ValueError(f"meshData without a {key!r} index array")
    return [int(value) for value in values]


def _face_loops(mesh: Element) -> list[list[tuple[int, int]]]:
    """Per face, the ``(face-vertex row, corner vertex)`` pairs along its half-edge loop."""
    edge_next = _int_array(mesh, "edgeNextIndices")
    half_edge_row = _int_array(mesh, "edgeVertexDataIndices")
    half_edge_vertex = _int_array(mesh, "edgeVertexIndices")
    face_edge = _int_array(mesh, "faceEdgeIndices")
    faces: list[list[tuple[int, int]]] = []
    for start in face_edge:
        loop: list[tuple[int, int]] = []
        half_edge = start
        while True:
            if len(loop) > len(edge_next):
                raise ValueError("face loop does not close")
            loop.append((half_edge_row[half_edge], half_edge_vertex[half_edge]))
            half_edge = edge_next[half_edge]
            if half_edge == start:
                break
        faces.append(loop)
    return faces


def _mat_vec(matrix: Matrix, vector: Vec3) -> Vec3:
    return (
        matrix[0][0] * vector[0] + matrix[0][1] * vector[1] + matrix[0][2] * vector[2],
        matrix[1][0] * vector[0] + matrix[1][1] * vector[1] + matrix[1][2] * vector[2],
        matrix[2][0] * vector[0] + matrix[2][1] * vector[1] + matrix[2][2] * vector[2],
    )


def _sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _scale(vector: Vec3, factor: float) -> Vec3:
    return (vector[0] * factor, vector[1] * factor, vector[2] * factor)


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _normalize(vector: Vec3) -> Vec3:
    length = sqrt(_dot(vector, vector))
    if length == 0.0:
        raise ValueError("cannot normalize a zero-length vector")
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def wedge_mesh(prototype: Element, ramp: SurfRamp) -> Element:
    """Clone the wedge ``prototype`` and shape it into the brush for ``ramp``.

    The prototype brush lives in its own reference frame (ridge along local X,
    base towards +Y, up +Z). The returned mesh is ``prototype`` cloned with
    fresh ids and transformed by the linear map ``M = Q * S * P``:

    * ``P = PROTOTYPE_ROTATION`` maps prototype -> canonical (base -> +X,
      ridge -> +Y, up -> +Z); orthogonal, ``det(P) = +1``.
    * ``S = diag(W / W0, L / L0, H / H0)`` scales the canonical wedge to the
      ramp's base width ``W``, length ``L`` and height ``H``; ``W0, L0, H0`` are
      the canonical extents of ``P(p - c0)`` and ``c0`` is the prototype
      position AABB centre.
    * ``Q = [base_dir | ridge_axis | Z]`` (columns) with
      ``ridge_axis = -side * ridge_dir`` rotates the canonical wedge into the
      ramp's heading and side; ``det(Q) = +1`` (the wedge is symmetric along its
      ridge, the sign only swaps start/end and keeps the face winding in sync
      with the normals).

    Positions stay local to the mesh origin: ``p' = M (p - c0)``; the origin is
    then set to ``ramp.center``. Normals use the inverse transpose
    ``n' = normalize(M^-T n) = normalize(Q * S^-1 * P * n)`` per face-vertex row
    (no generic matrix inverse: ``P`` and ``Q`` are orthogonal, ``S`` diagonal).
    Tangents are directions, so they are mapped by the linear part only
    (``M t``, never translated by ``c0``) and re-orthogonalised against the same
    row's normal: ``t' = normalize(M t - (M t . n') n')``, the ``w`` component
    is unchanged. Texture coordinates are rebuilt per face loop: the first loop row
    is the anchor and keeps its original uv, every other row gets
    ``uv = uv_anchor + ((p'_row - p'_anchor) . T', (p'_row - p'_anchor) . B') / 64``
    with the anchor row's ``T'``, ``n'``, ``w`` and ``B' = cross(n', T') * w``
    (1/64 uv per world unit on every face, the sloped face included). All other
    streams, materials and the index arrays stay untouched.

    Raises ``ValueError`` if ``prototype`` is not a six-vertex wedge mesh.
    """
    ramp.validate()
    mesh = clone(prototype)
    positions = _positions(mesh)
    if len(positions) != 6:
        raise ValueError("not a wedge prototype")

    # Prototype position AABB centre and canonical-frame extents after P.
    xs, ys, zs = zip(*positions)
    c0: Vec3 = (
        (min(xs) + max(xs)) / 2.0,
        (min(ys) + max(ys)) / 2.0,
        (min(zs) + max(zs)) / 2.0,
    )
    canonical = [_mat_vec(PROTOTYPE_ROTATION, _sub(p, c0)) for p in positions]
    canonical_xs, canonical_ys, canonical_zs = zip(*canonical)
    extents: Vec3 = (
        max(canonical_xs) - min(canonical_xs),
        max(canonical_ys) - min(canonical_ys),
        max(canonical_zs) - min(canonical_zs),
    )
    target: Vec3 = (ramp.base_width, ramp.length, ramp.height)
    for axis, extent in enumerate(extents):
        if extent <= 0:
            raise ValueError(f"prototype mesh is flat on canonical axis {axis}")
    scale: Vec3 = (target[0] / extents[0], target[1] / extents[1], target[2] / extents[2])

    # Rotation Q = [base_dir | ridge_axis | Z] as columns, ridge_axis = -side * ridge_dir.
    rx, ry = ramp.ridge_dir
    bx, by = ramp.base_dir
    ridge_axis = (-ramp.side * rx, -ramp.side * ry)
    rotation: Matrix = (
        (bx, ridge_axis[0], 0.0),
        (by, ridge_axis[1], 0.0),
        (0.0, 0.0, 1.0),
    )

    def map_direction(vector: Vec3) -> Vec3:
        local = _mat_vec(PROTOTYPE_ROTATION, vector)
        scaled = (local[0] * scale[0], local[1] * scale[1], local[2] * scale[2])
        return _mat_vec(rotation, scaled)

    def map_position(point: Vec3) -> Vec3:
        return map_direction(_sub(point, c0))

    def map_normal(vector: Vec3) -> Vec3:
        local = _mat_vec(PROTOTYPE_ROTATION, vector)
        scaled = (local[0] / scale[0], local[1] / scale[1], local[2] / scale[2])
        return _mat_vec(rotation, scaled)

    new_positions = [map_position(p) for p in positions]
    _write_stream(
        mesh,
        VERTEX_ARRAY,
        "position",
        [_format_vec3(p) for p in new_positions],
    )

    normals = [_vec3(value) for value in _stream_values(mesh, FACE_VERTEX_ARRAY, "normal")]
    tangents = [_vec4(value) for value in _stream_values(mesh, FACE_VERTEX_ARRAY, "tangent")]
    new_normals: list[Vec3] = []
    new_tangents: list[Vec3] = []
    new_weights: list[float] = []
    for normal, tangent in zip(normals, tangents):
        mapped_normal = _normalize(map_normal(normal))
        mapped_tangent = map_direction((tangent[0], tangent[1], tangent[2]))
        projected = _sub(
            mapped_tangent,
            _scale(mapped_normal, _dot(mapped_tangent, mapped_normal)),
        )
        new_normals.append(mapped_normal)
        new_tangents.append(_normalize(projected))
        new_weights.append(tangent[3])

    _write_stream(
        mesh,
        FACE_VERTEX_ARRAY,
        "normal",
        [_format_vec3(normal) for normal in new_normals],
    )
    _write_stream(
        mesh,
        FACE_VERTEX_ARRAY,
        "tangent",
        [
            f"{_format_vec3(tangent)} {fmt_float(weight)}"
            for tangent, weight in zip(new_tangents, new_weights)
        ],
    )

    vertex_row = _int_array(mesh, "vertexDataIndices")
    texcoords = _stream_values(mesh, FACE_VERTEX_ARRAY, "texcoord")
    new_texcoords = list(texcoords)
    for loop in _face_loops(mesh):
        anchor_row, anchor_vertex = loop[0]
        p_anchor = new_positions[vertex_row[anchor_vertex]]
        u_anchor, v_anchor = _vec2(texcoords[anchor_row])
        normal = new_normals[anchor_row]
        tangent = new_tangents[anchor_row]
        bitangent = _scale(_cross(normal, tangent), new_weights[anchor_row])
        new_texcoords[anchor_row] = texcoords[anchor_row]
        for row, vertex in loop[1:]:
            delta = _sub(new_positions[vertex_row[vertex]], p_anchor)
            u = u_anchor + _dot(delta, tangent) / MAP_UNITS_PER_UV_UNIT
            v = v_anchor + _dot(delta, bitangent) / MAP_UNITS_PER_UV_UNIT
            new_texcoords[row] = f"{fmt_float(u)} {fmt_float(v)}"
    _write_stream(mesh, FACE_VERTEX_ARRAY, "texcoord", new_texcoords)

    return set_origin(mesh, ramp.center)
