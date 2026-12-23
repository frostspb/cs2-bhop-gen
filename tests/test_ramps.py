from __future__ import annotations

from math import acos, cos, degrees, radians, sin, sqrt, tan
from pathlib import Path

import pytest

import bhop_gen
from bhop_gen.geometry.aabb import Aabb, clearance
from bhop_gen.geometry.mesh import fmt_float, mesh_world_aabb
from bhop_gen.geometry.ramps import (
    BOOST,
    SLOPE_MAX,
    SLOPE_MIN,
    SurfRamp,
    flight_time,
    landing_point,
)
from bhop_gen.geometry.wedge_mesh import (
    PROTOTYPE_ROTATION,
    wedge_mesh,
    wedge_prototype,
)
from bhop_gen.kv3 import Attr, Element, clone, dump, parse, write

Vec3 = tuple[float, float, float]

DATA = Path(bhop_gen.__file__).parent / "data" / "wedge_ref.vmap.txt"
INDEX_ARRAYS = (
    "vertexEdgeIndices",
    "vertexDataIndices",
    "edgeVertexIndices",
    "edgeOppositeIndices",
    "edgeNextIndices",
    "edgeFaceIndices",
    "edgeDataIndices",
    "edgeVertexDataIndices",
    "faceEdgeIndices",
    "faceDataIndices",
)


def _ramp(**overrides) -> SurfRamp:
    values = dict(
        center=(0.0, 0.0, 0.0),
        length=512.0,
        base_width=256.0,
        slope_deg=45.0,
        heading=0.0,
        side=1,
    )
    values.update(overrides)
    return SurfRamp(**values)


def _load_prototype() -> Element:
    """The packaged wedge reference: parse it and pick the single ``CMapMesh``."""
    elements = parse(DATA.read_text(encoding="utf-8"))
    assert [element.type for element in elements] == ["$prefix_element$", "CMapRootElement", "CMapMesh"]
    document = Element("PackagedDocument", [Attr("elements", "element_array", elements)])
    return wedge_prototype(document)


PROTOTYPE = _load_prototype()


# --- mesh readers (independent of ramps.py internals) -----------------------


def _stream(mesh: Element, key: str, attribute: str) -> list[str]:
    for stream in mesh.get("meshData").get(key).get("streams"):
        if stream.get("standardAttributeName") == attribute:
            return stream.get("data")
    raise AssertionError(f"{key}/{attribute} stream not found")


def _vectors(mesh: Element, key: str, attribute: str) -> list[tuple[float, ...]]:
    return [tuple(float(part) for part in value.split()) for value in _stream(mesh, key, attribute)]


def _int_array(mesh: Element, key: str) -> list[int]:
    return [int(value) for value in mesh.get("meshData").get(key)]


def _loops(mesh: Element) -> list[list[tuple[int, int]]]:
    """Per face: ``(face-vertex row, position row)`` pairs along the half-edge loop."""
    next_edge = _int_array(mesh, "edgeNextIndices")
    face_edge = _int_array(mesh, "faceEdgeIndices")
    row_of = _int_array(mesh, "edgeVertexDataIndices")
    vertex_of = _int_array(mesh, "edgeVertexIndices")
    position_row_of = _int_array(mesh, "vertexDataIndices")
    loops: list[list[tuple[int, int]]] = []
    for start in face_edge:
        pairs: list[tuple[int, int]] = []
        half_edge = start
        while True:
            pairs.append((row_of[half_edge], position_row_of[vertex_of[half_edge]]))
            half_edge = next_edge[half_edge]
            if half_edge == start:
                break
        loops.append(pairs)
    return loops


def _sloped_normal(mesh: Element) -> Vec3:
    """Normal of the surf face: the row with the largest z component of the normal."""
    normals = _vectors(mesh, "faceVertexData", "normal")
    row = max(range(len(normals)), key=lambda index: normals[index][2])
    nx, ny, nz = normals[row]
    return (nx, ny, nz)


def _apply(matrix: tuple[Vec3, Vec3, Vec3], vector: Vec3) -> Vec3:
    return (
        sum(matrix[0][axis] * vector[axis] for axis in range(3)),
        sum(matrix[1][axis] * vector[axis] for axis in range(3)),
        sum(matrix[2][axis] * vector[axis] for axis in range(3)),
    )


def _sub(a: tuple[float, ...], b: tuple[float, ...]) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


# --- 1..7: SurfRamp and ballistics ------------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"slope_deg": 44.0},
        {"slope_deg": 56.0},
        {"side": 0},
        {"side": 2},
        {"length": 0.0},
        {"length": -8.0},
        {"base_width": 0.0},
        {"base_width": -4.0},
    ],
)
def test_01_validate_rejects_invalid_values(overrides: dict) -> None:
    with pytest.raises(ValueError):
        _ramp(**overrides)


def test_01_validate_accepts_slope_bounds_and_both_sides() -> None:
    assert SLOPE_MIN == 45.0
    assert SLOPE_MAX == 55.0
    assert _ramp(slope_deg=45.0).slope_deg == 45.0
    assert _ramp(slope_deg=55.0).slope_deg == 55.0
    assert _ramp(side=1).side == 1
    assert _ramp(side=-1).side == -1


def test_02_height() -> None:
    assert _ramp(base_width=256.0, slope_deg=45.0).height == pytest.approx(256.0, abs=1e-9)
    # tan(radians(55)) = 1.4281480067421144 (256 * tan(55 deg) = 365.6058897259813)
    expected_55 = 256.0 * tan(radians(55.0))
    assert _ramp(base_width=256.0, slope_deg=55.0).height == pytest.approx(expected_55, abs=1e-9)
    assert _ramp(base_width=256.0, slope_deg=55.0).height == pytest.approx(365.6058897259813, abs=1e-9)


def test_03_aabb_axis_aligned_and_rotated() -> None:
    ramp = _ramp(center=(10.0, 20.0, 30.0), length=512.0, base_width=256.0, slope_deg=45.0, heading=0.0, side=1)
    assert ramp.base_dir == pytest.approx((0.0, 1.0), abs=1e-9)
    assert ramp.aabb.size == pytest.approx((512.0, 256.0, 256.0), abs=1e-9)
    assert ramp.aabb.center == pytest.approx((10.0, 20.0, 30.0), abs=1e-9)

    rotated = _ramp(center=(-5.0, 7.0, 11.0), length=512.0, base_width=256.0, slope_deg=48.0, heading=30.0, side=1)
    assert rotated.ridge_dir == pytest.approx((0.8660254037844387, 0.5), abs=1e-9)
    assert rotated.base_dir == pytest.approx((-0.5, 0.8660254037844387), abs=1e-9)
    assert rotated.aabb == Aabb.from_points(rotated.vertices())


def test_03_vertices_order_matches_spec() -> None:
    ramp = _ramp(center=(10.0, 20.0, 30.0), length=512.0, base_width=256.0, slope_deg=45.0, heading=0.0, side=1)
    half_h = ramp.height / 2.0
    expected = (
        (10.0 - 256.0, 20.0 - 128.0, 30.0 + half_h),  # ridge_top_start
        (10.0 + 256.0, 20.0 - 128.0, 30.0 + half_h),  # ridge_top_end
        (10.0 - 256.0, 20.0 + 128.0, 30.0 - half_h),  # base_start
        (10.0 + 256.0, 20.0 + 128.0, 30.0 - half_h),  # base_end
        (10.0 - 256.0, 20.0 - 128.0, 30.0 - half_h),  # foot_start
        (10.0 + 256.0, 20.0 - 128.0, 30.0 - half_h),  # foot_end
    )
    vertices = ramp.vertices()
    assert len(vertices) == 6
    for actual, target in zip(vertices, expected):
        assert actual == pytest.approx(target, abs=1e-9)


def test_04_exit_point() -> None:
    ramp = _ramp(center=(100.0, -50.0, 64.0), length=512.0, heading=30.0, side=1)
    rx, ry = ramp.ridge_dir
    expected = (100.0 + rx * 256.0, -50.0 + ry * 256.0, 64.0)
    assert ramp.exit_point() == pytest.approx(expected, abs=1e-9)


def test_05_exit_velocity() -> None:
    ramp45 = _ramp(slope_deg=45.0, heading=30.0, side=1)
    ramp55 = _ramp(slope_deg=55.0, heading=30.0, side=1)
    velocity45 = ramp45.exit_velocity(400.0)
    velocity55 = ramp55.exit_velocity(400.0)
    assert velocity45 == velocity55
    assert velocity45[2] == 0.0
    magnitude = 400.0 * BOOST
    assert sqrt(velocity45[0] ** 2 + velocity45[1] ** 2) == pytest.approx(magnitude, abs=1e-9)
    direction = (velocity45[0] / magnitude, velocity45[1] / magnitude)
    assert direction == pytest.approx(ramp45.ridge_dir, abs=1e-9)
    boosted = ramp45.exit_velocity(400.0, boost=1.5)
    assert boosted == pytest.approx(
        (ramp45.ridge_dir[0] * 600.0, ramp45.ridge_dir[1] * 600.0, 0.0), abs=1e-9
    )


def test_06_flight_time_and_landing_point() -> None:
    assert flight_time((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), -800.0) == pytest.approx(
        1.4142135623730951, abs=1e-9
    )
    point = landing_point((0.0, 0.0, 0.0), (500.0, 0.0, 0.0), -800.0)
    assert point[0] == pytest.approx(707.1067811865476, abs=1e-9)
    assert point == pytest.approx((707.1067811865476, 0.0, -800.0), abs=1e-9)
    assert point[2] == -800.0
    # Upward launch: vz = 200, g = 800, target_z = -600 -> t = (200 + 1000) / 800.
    assert flight_time((0.0, 0.0, 0.0), (0.0, 0.0, 200.0), -600.0) == pytest.approx(1.5, abs=1e-9)


def test_07_unreachable_target_raises() -> None:
    with pytest.raises(ValueError):
        landing_point((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 10.0)
    with pytest.raises(ValueError):
        flight_time((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 10.0)
    with pytest.raises(ValueError):
        flight_time((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), -10.0, gravity=0.0)


# --- 8..14: wedge_mesh -------------------------------------------------------


@pytest.mark.parametrize("heading", [0.0, 90.0, 30.0])
@pytest.mark.parametrize("side", [1, -1])
def test_08_wedge_mesh_matches_ramp_aabb(heading: float, side: int) -> None:
    ramp = _ramp(center=(120.0, -80.0, 64.0), length=512.0, base_width=256.0, slope_deg=48.0, heading=heading, side=side)
    mesh = wedge_mesh(PROTOTYPE, ramp)
    box = Aabb.from_bounds(*mesh_world_aabb(mesh))
    for axis in range(3):
        assert box.min[axis] == pytest.approx(ramp.aabb.min[axis], abs=1e-6)
        assert box.max[axis] == pytest.approx(ramp.aabb.max[axis], abs=1e-6)
    origin = tuple(float(part) for part in mesh.get("origin").split())
    assert origin == pytest.approx(ramp.center, abs=1e-9)


@pytest.mark.parametrize("slope", [45.0, 55.0])
def test_09_normals_and_tangents(slope: float) -> None:
    ramp = _ramp(length=512.0, base_width=256.0, slope_deg=slope, heading=0.0, side=1)
    mesh = wedge_mesh(PROTOTYPE, ramp)
    normals = _vectors(mesh, "faceVertexData", "normal")
    tangents = _vectors(mesh, "faceVertexData", "tangent")
    assert len(normals) == 18
    assert len(tangents) == 18
    for normal in normals:
        assert len(normal) == 3
        assert sqrt(sum(component * component for component in normal)) == pytest.approx(1.0, abs=1e-9)
    for normal, tangent in zip(normals, tangents):
        assert len(tangent) == 4
        assert tangent[3] in (-1.0, 1.0)
        xyz = (tangent[0], tangent[1], tangent[2])
        assert sqrt(_dot(xyz, xyz)) == pytest.approx(1.0, abs=1e-9)
        assert _dot(normal, xyz) == pytest.approx(0.0, abs=1e-9)

    slope_normal = _sloped_normal(mesh)
    assert slope_normal == pytest.approx((0.0, sin(radians(slope)), cos(radians(slope))), abs=1e-9)
    # The surf normal rises (90 - slope) degrees above the horizontal plane: its
    # angle to (0, 0, 1) is slope, so 90 - angle == 90 - slope (spec: ~0.5 deg).
    angle_to_up = degrees(acos(slope_normal[2]))
    assert angle_to_up == pytest.approx(slope, abs=1e-9)
    assert 90.0 - angle_to_up == pytest.approx(90.0 - slope, abs=0.5)


def test_09_sloped_normal_anchor_at_55_degrees() -> None:
    ramp = _ramp(length=512.0, base_width=256.0, slope_deg=55.0, heading=0.0, side=1)
    mesh = wedge_mesh(PROTOTYPE, ramp)
    assert _sloped_normal(mesh) == pytest.approx(
        (0.0, 0.8191520442889918, 0.5735764363510460), abs=1e-9
    )


@pytest.mark.parametrize(("heading", "side"), [(0.0, 1), (90.0, 1), (30.0, -1)])
def test_10_uv_density_per_face(heading: float, side: int) -> None:
    ramp = _ramp(
        center=(40.0, 20.0, 10.0),
        length=512.0,
        base_width=256.0,
        slope_deg=52.0,
        heading=heading,
        side=side,
    )
    mesh = wedge_mesh(PROTOTYPE, ramp)
    positions = _vectors(mesh, "vertexData", "position")
    texcoords = _vectors(mesh, "faceVertexData", "texcoord")
    loops = _loops(mesh)
    assert len(loops) == 5
    for loop in loops:
        for index in range(len(loop)):
            row_a, vertex_a = loop[index]
            row_b, vertex_b = loop[(index + 1) % len(loop)]
            delta_u = texcoords[row_b][0] - texcoords[row_a][0]
            delta_v = texcoords[row_b][1] - texcoords[row_a][1]
            delta_p = _sub(positions[vertex_b], positions[vertex_a])
            uv_distance = sqrt(delta_u * delta_u + delta_v * delta_v)
            position_distance = sqrt(_dot(delta_p, delta_p))
            assert position_distance > 0.0
            assert uv_distance == pytest.approx(position_distance / 64.0, abs=1e-6)


def test_11_wedge_mesh_is_deterministic_and_prototype_is_untouched() -> None:
    ramp = _ramp(center=(10.0, 20.0, 30.0), slope_deg=50.0, heading=37.0, side=-1)
    before = write([PROTOTYPE])
    first = wedge_mesh(PROTOTYPE, ramp)
    second = wedge_mesh(PROTOTYPE, ramp)
    for key, attribute in (
        ("vertexData", "position"),
        ("faceVertexData", "normal"),
        ("faceVertexData", "texcoord"),
    ):
        assert _stream(first, key, attribute) == _stream(second, key, attribute)
    assert write([PROTOTYPE]) == before


def test_12_wedge_mesh_round_trips_through_kv3() -> None:
    ramp = _ramp(
        center=(12.0, -34.0, 56.0),
        length=384.0,
        base_width=192.0,
        slope_deg=53.0,
        heading=25.0,
        side=-1,
    )
    mesh = wedge_mesh(PROTOTYPE, ramp)
    text = write([mesh])
    assert dump([mesh]) == text
    elements = parse(text)
    assert len(elements) == 1
    restored = elements[0]
    assert restored.type == "CMapMesh"
    for key, attribute in (
        ("vertexData", "position"),
        ("faceVertexData", "texcoord"),
        ("faceVertexData", "normal"),
        ("faceVertexData", "tangent"),
    ):
        assert _stream(restored, key, attribute) == _stream(mesh, key, attribute)
    for key in INDEX_ARRAYS:
        assert _int_array(restored, key) == _int_array(mesh, key)
    assert restored.get("origin") == mesh.get("origin")
    assert restored.get("meshData").get("materials") == mesh.get("meshData").get("materials")
    assert write(parse(write([restored]))) == text


def test_13_heading_rotates_slope_normal() -> None:
    slope = 50.0
    normal0 = _sloped_normal(wedge_mesh(PROTOTYPE, _ramp(slope_deg=slope, heading=0.0, side=1)))
    normal90 = _sloped_normal(wedge_mesh(PROTOTYPE, _ramp(slope_deg=slope, heading=90.0, side=1)))
    # +90 deg around Z: (x, y, z) -> (-y, x, z).
    assert normal90 == pytest.approx((-normal0[1], normal0[0], normal0[2]), abs=1e-9)
    assert normal0 == pytest.approx((0.0, sin(radians(slope)), cos(radians(slope))), abs=1e-9)
    assert normal90 == pytest.approx((-sin(radians(slope)), 0.0, cos(radians(slope))), abs=1e-9)


def test_14_clearance_to_platform() -> None:
    ramp = _ramp(center=(0.0, 0.0, 0.0), length=512.0, base_width=256.0, slope_deg=45.0, heading=0.0, side=1)
    assert ramp.aabb.size == pytest.approx((512.0, 256.0, 256.0), abs=1e-9)
    # ramp x in [-256, 256]; platform x in [320, 832] -> 64 units of gap.
    platform = Aabb.from_center_size((576.0, 0.0, 0.0), (512.0, 512.0, 64.0))
    gap = clearance(ramp.aabb, platform)
    assert gap >= 64.0
    assert gap == pytest.approx(64.0, abs=1e-9)


# --- 15..16: prototype frame and winding -------------------------------------


def test_15_prototype_frame() -> None:
    assert PROTOTYPE_ROTATION == ((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    positions = _vectors(PROTOTYPE, "vertexData", "position")
    assert len(positions) == 6
    xs = [point[0] for point in positions]
    ys = [point[1] for point in positions]
    zs = [point[2] for point in positions]
    c0: Vec3 = (
        (min(xs) + max(xs)) / 2.0,
        (min(ys) + max(ys)) / 2.0,
        (min(zs) + max(zs)) / 2.0,
    )
    canonical = [_apply(PROTOTYPE_ROTATION, _sub(point, c0)) for point in positions]
    canonical_xs = [point[0] for point in canonical]
    canonical_ys = [point[1] for point in canonical]
    canonical_zs = [point[2] for point in canonical]
    width = max(canonical_xs) - min(canonical_xs)
    length = max(canonical_ys) - min(canonical_ys)
    height = max(canonical_zs) - min(canonical_zs)
    max_z = max(canonical_zs)
    min_z = min(canonical_zs)
    assert max_z == pytest.approx(height / 2.0, abs=1e-9)
    assert min_z == pytest.approx(-height / 2.0, abs=1e-9)

    top = [point for point in canonical if abs(point[2] - max_z) < 1e-9]
    assert len(top) == 2
    for point in top:
        assert point[0] == pytest.approx(-width / 2.0, abs=1e-9)
    assert sorted(point[1] for point in top) == pytest.approx([-length / 2.0, length / 2.0], abs=1e-9)

    normals = _vectors(PROTOTYPE, "faceVertexData", "normal")
    slope_proto = max(normals, key=lambda normal: normal[2])
    canonical_normal = _apply(PROTOTYPE_ROTATION, slope_proto)
    unit_normal = (
        canonical_normal[0] / sqrt(_dot(canonical_normal, canonical_normal)),
        canonical_normal[1] / sqrt(_dot(canonical_normal, canonical_normal)),
        canonical_normal[2] / sqrt(_dot(canonical_normal, canonical_normal)),
    )
    assert unit_normal == pytest.approx((0.7071067811865476, 0.0, 0.7071067811865476), abs=1e-9)


def _winding_signs(mesh: Element) -> list[float]:
    positions = _vectors(mesh, "vertexData", "position")
    normals = _vectors(mesh, "faceVertexData", "normal")
    signs: list[float] = []
    for loop in _loops(mesh):
        row0, vertex0 = loop[0]
        _, vertex1 = loop[1]
        _, vertex2 = loop[2]
        edge1 = _sub(positions[vertex1], positions[vertex0])
        edge2 = _sub(positions[vertex2], positions[vertex0])
        normal = (normals[row0][0], normals[row0][1], normals[row0][2])
        triple = _dot(_cross(edge1, edge2), normal)
        assert abs(triple) > 1e-9
        signs.append(1.0 if triple > 0.0 else -1.0)
    return signs


def test_16_winding_stays_consistent() -> None:
    prototype_signs = _winding_signs(PROTOTYPE)
    assert len(prototype_signs) == 5
    assert len(set(prototype_signs)) == 1
    for heading in (0.0, 90.0, 30.0):
        for side in (1, -1):
            ramp = _ramp(length=512.0, base_width=256.0, slope_deg=47.0, heading=heading, side=side)
            mesh = wedge_mesh(PROTOTYPE, ramp)
            signs = _winding_signs(mesh)
            assert len(signs) == 5
            assert len(set(signs)) == 1
            assert signs == prototype_signs


def test_17_prototype_translation_invariance() -> None:
    offset = (123.5, -77.25, 300.0)
    shifted = clone(PROTOTYPE)
    stream = next(
        item
        for item in shifted.get("meshData").get("vertexData").get("streams")
        if item.get("standardAttributeName") == "position"
    )
    stream.set(
        "data",
        [
            " ".join(
                fmt_float(component + delta)
                for component, delta in zip(position, offset)
            )
            for position in _vectors(shifted, "vertexData", "position")
        ],
    )
    ramp = _ramp(length=900.0, base_width=320.0, slope_deg=50.0, heading=30.0, side=-1)
    original = wedge_mesh(PROTOTYPE, ramp)
    moved = wedge_mesh(shifted, ramp)
    for key, attribute in (
        ("vertexData", "position"),
        ("faceVertexData", "normal"),
        ("faceVertexData", "tangent"),
        ("faceVertexData", "texcoord"),
    ):
        assert _stream(moved, key, attribute) == _stream(original, key, attribute)
    moved_low, moved_high = mesh_world_aabb(moved)
    original_low, original_high = mesh_world_aabb(original)
    assert moved_low == pytest.approx(original_low, abs=1e-9)
    assert moved_high == pytest.approx(original_high, abs=1e-9)


# --- prototype helpers -------------------------------------------------------


def test_wedge_prototype_requires_exactly_one_mesh() -> None:
    with pytest.raises(ValueError):
        wedge_prototype(Element("CMapRootElement"))
    two = Element(
        "CMapRootElement",
        [Attr("children", "element_array", [PROTOTYPE, clone(PROTOTYPE)])],
    )
    with pytest.raises(ValueError):
        wedge_prototype(two)
    single = Element("CMapRootElement", [Attr("children", "element_array", [PROTOTYPE])])
    assert wedge_prototype(single) is PROTOTYPE


def test_wedge_mesh_rejects_non_wedge_prototype() -> None:
    broken = clone(PROTOTYPE)
    stream = next(
        item
        for item in broken.get("meshData").get("vertexData").get("streams")
        if item.get("standardAttributeName") == "position"
    )
    stream.set("data", stream.get("data")[:-1])
    with pytest.raises(ValueError, match="not a wedge prototype"):
        wedge_mesh(broken, _ramp())
