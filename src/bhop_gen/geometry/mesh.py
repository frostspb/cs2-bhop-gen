"""Geometry of box-shaped brushes (``CMapMesh``) inside a Source 2 map."""

from __future__ import annotations

from dataclasses import dataclass
from math import sqrt

from bhop_gen.kv3 import Element, clone

Vec3 = tuple[float, float, float]
Vec2 = tuple[float, float]

MESH_TYPE = "CMapMesh"
VERTEX_ARRAY = "vertexData"
FACE_VERTEX_ARRAY = "faceVertexData"


@dataclass(frozen=True)
class Box:
    """Axis-aligned box given by its center and full sizes, in map units."""

    center: Vec3
    size: Vec3


Vec4 = tuple[float, float, float, float]
Matrix = tuple[Vec3, Vec3, Vec3]

# --- element access ---------------------------------------------------------


def find_meshes(root: Element) -> list[Element]:
    """Every ``CMapMesh`` in ``root``'s subtree (``root`` included), depth-first."""
    return root.find_all(lambda element: element.type == MESH_TYPE)


def _data_array(mesh: Element, key: str) -> Element:
    mesh_data = mesh.get("meshData")
    if not isinstance(mesh_data, Element):
        raise ValueError(f"{MESH_TYPE} without a meshData element")
    array = mesh_data.get(key)
    if not isinstance(array, Element):
        raise ValueError(f"meshData without a {key!r} data array")
    return array


def _stream(mesh: Element, key: str, attribute: str) -> Element:
    streams = _data_array(mesh, key).get("streams")
    if not isinstance(streams, list):
        raise ValueError(f"{key!r} data array without streams")
    for stream in streams:
        if isinstance(stream, Element) and stream.get("standardAttributeName") == attribute:
            return stream
    raise ValueError(f"{key!r} data array without a {attribute!r} stream")


def _stream_values(mesh: Element, key: str, attribute: str) -> list[str]:
    data = _stream(mesh, key, attribute).get("data")
    if not isinstance(data, list):
        raise ValueError(f"{attribute!r} stream without a data array")
    return data


def _write_stream(mesh: Element, key: str, attribute: str, values: list[str]) -> None:
    _stream(mesh, key, attribute).set("data", values)


# --- scalars ----------------------------------------------------------------


def _vec3(value: str) -> Vec3:
    x, y, z = (float(part) for part in value.split())
    return (x, y, z)


def _vec2(value: str) -> Vec2:
    u, v = (float(part) for part in value.split())
    return (u, v)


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


def fmt_float(x: float) -> str:
    """Format ``x`` for a KV3 vector: integral values lose the fraction, ``-0`` becomes ``0``."""
    value = float(x)
    if value == 0.0:
        return "0"
    if value.is_integer():
        return str(int(value))
    return repr(value)


def _format_vec3(values: Vec3) -> str:
    return " ".join(fmt_float(value) for value in values)


# --- measurements -----------------------------------------------------------


def _origin(mesh: Element) -> Vec3:
    origin = mesh.get("origin")
    if not isinstance(origin, str):
        raise ValueError(f"{MESH_TYPE} without an origin")
    return _vec3(origin)


def _positions(mesh: Element) -> list[Vec3]:
    return [_vec3(value) for value in _stream_values(mesh, VERTEX_ARRAY, "position")]


def _local_aabb(mesh: Element) -> tuple[Vec3, Vec3]:
    xs, ys, zs = zip(*_positions(mesh))
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def mesh_world_aabb(mesh: Element) -> tuple[Vec3, Vec3]:
    """World-space AABB of ``mesh``: local vertex bounds shifted by ``origin``."""
    origin = _origin(mesh)
    low, high = _local_aabb(mesh)
    return (
        (origin[0] + low[0], origin[1] + low[1], origin[2] + low[2]),
        (origin[0] + high[0], origin[1] + high[1], origin[2] + high[2]),
    )


def aabb_box(mesh: Element) -> Box:
    """World-space :class:`Box` of ``mesh``'s vertex bounds."""
    low, high = mesh_world_aabb(mesh)
    return Box(
        center=(
            (low[0] + high[0]) / 2,
            (low[1] + high[1]) / 2,
            (low[2] + high[2]) / 2,
        ),
        size=(high[0] - low[0], high[1] - low[1], high[2] - low[2]),
    )


# --- transformation ---------------------------------------------------------


def _face_axes(normal: Vec3, template_size: Vec3, us: list[float], vs: list[float]) -> tuple[int, int]:
    """Pick the two world axes the face's U and V texture coordinates follow.

    The two axes least aligned with ``normal`` are candidates; the assignment is
    chosen so that the U/V spans match the template extents proportionally.
    """
    candidates = sorted(range(3), key=lambda axis: (abs(normal[axis]), axis))[:2]
    first, second = candidates
    u_span = max(us) - min(us)
    v_span = max(vs) - min(vs)
    along_first = abs(u_span * template_size[second] - v_span * template_size[first])
    along_second = abs(u_span * template_size[first] - v_span * template_size[second])
    if along_first <= along_second:
        return first, second
    return second, first


def _scale_texcoords(mesh: Element, factors: Vec3, template_size: Vec3) -> None:
    texcoords = [_vec2(value) for value in _stream_values(mesh, FACE_VERTEX_ARRAY, "texcoord")]
    normals = _stream_values(mesh, FACE_VERTEX_ARRAY, "normal")
    if len(texcoords) != len(normals):
        raise ValueError("texcoord and normal rows differ in length")

    groups: dict[str, list[int]] = {}
    for index, normal in enumerate(normals):
        groups.setdefault(normal, []).append(index)

    for normal, indices in groups.items():
        us = [texcoords[index][0] for index in indices]
        vs = [texcoords[index][1] for index in indices]
        axis_u, axis_v = _face_axes(_vec3(normal), template_size, us, vs)
        for index in indices:
            u, v = texcoords[index]
            texcoords[index] = (u * factors[axis_u], v * factors[axis_v])

    _write_stream(
        mesh,
        FACE_VERTEX_ARRAY,
        "texcoord",
        [f"{fmt_float(u)} {fmt_float(v)}" for u, v in texcoords],
    )


def set_origin(mesh: Element, center: Vec3) -> Element:
    """Move ``mesh`` so its local origin sits at ``center``; returns ``mesh``."""
    mesh.set("origin", _format_vec3(center))
    return mesh


def scale_box(template_mesh: Element, box: Box) -> Element:
    """Clone ``template_mesh`` into a brush with ``box``'s size and position.

    Vertices are scaled per axis around the local origin and texture coordinates
    are scaled so that texture density per world unit is preserved.
    """
    low, high = _local_aabb(template_mesh)
    template_size: Vec3 = (high[0] - low[0], high[1] - low[1], high[2] - low[2])
    for axis, size in enumerate(box.size):
        if size <= 0:
            raise ValueError(f"box size must be positive, got {size!r} on axis {axis}")
        if template_size[axis] <= 0:
            raise ValueError(f"template mesh is flat on axis {axis}")

    factors: Vec3 = (
        box.size[0] / template_size[0],
        box.size[1] / template_size[1],
        box.size[2] / template_size[2],
    )

    mesh = clone(template_mesh)
    _write_stream(
        mesh,
        VERTEX_ARRAY,
        "position",
        [
            _format_vec3((p[0] * factors[0], p[1] * factors[1], p[2] * factors[2]))
            for p in _positions(mesh)
        ],
    )
    _scale_texcoords(mesh, factors, template_size)
    return set_origin(mesh, box.center)
