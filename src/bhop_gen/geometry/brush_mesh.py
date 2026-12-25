"""Affine box prototype -> ``CMapMesh`` brush builder (sheared/sloped solids).

Unlike :func:`bhop_gen.geometry.mesh.scale_box` (axis-aligned scaling), this
builder maps the template platform brush through a general invertible affine
map ``M`` so the chute floor and walls can follow an incline without any hand
written KV3.  Positions, normals and tangents are transformed analytically and
texture coordinates are rebuilt at 1/64 uv per world unit, matching the wedge
prototype builder.
"""

from __future__ import annotations

from bhop_gen.kv3 import Element, clone

from .mesh import (
    FACE_VERTEX_ARRAY,
    VERTEX_ARRAY,
    Matrix,
    Vec3,
    _cross,
    _dot,
    _face_loops,
    _format_vec3,
    _int_array,
    _mat_vec,
    _normalize,
    _positions,
    _scale,
    _stream_values,
    _sub,
    _vec2,
    _vec3,
    _vec4,
    _write_stream,
    fmt_float,
    set_origin,
)

MAP_UNITS_PER_UV_UNIT = 64.0


def _inverse_transpose(matrix: Matrix) -> Matrix:
    """Rows of ``(M^-1)^T = cofactor(M) / det(M)`` for an invertible 3x3 matrix."""
    (a00, a01, a02), (a10, a11, a12), (a20, a21, a22) = matrix
    c00 = a11 * a22 - a12 * a21
    c01 = -(a10 * a22 - a12 * a20)
    c02 = a10 * a21 - a11 * a20
    c10 = -(a01 * a22 - a02 * a21)
    c11 = a00 * a22 - a02 * a20
    c12 = -(a00 * a21 - a01 * a20)
    c20 = a01 * a12 - a02 * a11
    c21 = -(a00 * a12 - a02 * a10)
    c22 = a00 * a11 - a01 * a10
    det = a00 * c00 + a01 * c01 + a02 * c02
    if abs(det) <= 1e-12:
        raise ValueError("box transform is singular")
    return (
        (c00 / det, c01 / det, c02 / det),
        (c10 / det, c11 / det, c12 / det),
        (c20 / det, c21 / det, c22 / det),
    )


def sheared_box_mesh(
    template_mesh: Element,
    center: Vec3,
    spans: tuple[Vec3, Vec3, Vec3],
) -> Element:
    """Clone ``template_mesh`` into a box at ``center`` with affine axis ``spans``.

    ``spans[i]`` is the full world-space vector from the negative to the
    positive face along template local axis ``i`` (``X``, ``Y``, ``Z``).  The
    template local AABB is centred on its own centre, scaled per axis to each
    span length and mapped through the resulting linear map ``M``.  Positions
    are written local to ``center`` and the returned mesh carries ``center`` in
    ``origin`` (CMapMesh convention: world = local position + origin).  Normals use
    ``M^-T``, tangents use ``M`` (re-orthogonalised per row) and texture
    coordinates are rebuilt along each face loop at 1/64 uv per world unit.
    """
    mesh = clone(template_mesh)
    positions = _positions(mesh)
    if len(positions) != 8:
        raise ValueError("sheared_box_mesh expects an 8-vertex box prototype")
    xs, ys, zs = zip(*positions)
    low = (min(xs), min(ys), min(zs))
    high = (max(xs), max(ys), max(zs))
    c0: Vec3 = (
        (low[0] + high[0]) / 2.0,
        (low[1] + high[1]) / 2.0,
        (low[2] + high[2]) / 2.0,
    )
    extents = (high[0] - low[0], high[1] - low[1], high[2] - low[2])
    for axis, extent in enumerate(extents):
        if extent <= 0.0:
            raise ValueError(f"box prototype is flat on local axis {axis}")
    for axis, span in enumerate(spans):
        if _dot(span, span) <= 0.0:
            raise ValueError(f"span {axis} must be non-zero")

    # M columns are the world displacement per unit local prototype coordinate.
    cols = [
        (span[0] / extents[axis], span[1] / extents[axis], span[2] / extents[axis])
        for axis, span in enumerate(spans)
    ]
    linear: Matrix = (
        (cols[0][0], cols[1][0], cols[2][0]),
        (cols[0][1], cols[1][1], cols[2][1]),
        (cols[0][2], cols[1][2], cols[2][2]),
    )
    normal_matrix = _inverse_transpose(linear)

    new_positions = [
        _mat_vec(linear, _sub(p, c0))
        for p in positions
    ]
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
        mapped_normal = _normalize(_mat_vec(normal_matrix, normal))
        mapped_tangent = _mat_vec(linear, (tangent[0], tangent[1], tangent[2]))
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

    return set_origin(mesh, center)
