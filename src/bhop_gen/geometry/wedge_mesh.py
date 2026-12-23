"""Wedge prototype -> ``CMapMesh`` brush builder (transform and UV rebuild)."""

from __future__ import annotations

from math import cos, radians, sin, sqrt

from bhop_gen.kv3 import Element, clone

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
from .ramps import SurfRamp

Vec3 = tuple[float, float, float]
Vec4 = tuple[float, float, float, float]
Matrix = tuple[Vec3, Vec3, Vec3]

#: Prototype -> canonical rotation ``P`` (rows): ``P(x, y, z) = (y, -x, z)``.
#: Maps the prototype frame (ridge along local X, base towards +Y) to the
#: canonical frame (ridge along +Y, base towards +X); orthogonal, ``det = +1``.
PROTOTYPE_ROTATION: Matrix = (
    (0.0, 1.0, 0.0),
    (-1.0, 0.0, 0.0),
    (0.0, 0.0, 1.0),
)

MAP_UNITS_PER_UV_UNIT = 64.0  # texcoord density of the wedge prototype (64 map units per uv unit)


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
    * ``Pitch = Rx(side * pitch_deg)`` about the canonical base axis (world
      ``base_dir``) lowers the far ridge end for a positive ``pitch_deg``; it is
      orthogonal with ``det = +1`` and the identity at zero pitch, so a
      pitched wedge is a rigid rotation of the scaled unpitched wedge.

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

    def pitch_vector(vector: Vec3) -> Vec3:
        """Rotate a canonical-frame vector about the base axis (rigid pitch)."""
        if ramp.pitch_deg == 0.0:
            return vector

        angle = ramp.side * radians(ramp.pitch_deg)
        cp, sp = cos(angle), sin(angle)
        return (
            vector[0],
            vector[1] * cp - vector[2] * sp,
            vector[1] * sp + vector[2] * cp,
        )

    def map_direction(vector: Vec3) -> Vec3:
        local = _mat_vec(PROTOTYPE_ROTATION, vector)
        scaled = (local[0] * scale[0], local[1] * scale[1], local[2] * scale[2])
        return _mat_vec(rotation, pitch_vector(scaled))

    def map_position(point: Vec3) -> Vec3:
        return map_direction(_sub(point, c0))

    def map_normal(vector: Vec3) -> Vec3:
        local = _mat_vec(PROTOTYPE_ROTATION, vector)
        scaled = (local[0] / scale[0], local[1] / scale[1], local[2] / scale[2])
        return _mat_vec(rotation, pitch_vector(scaled))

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
