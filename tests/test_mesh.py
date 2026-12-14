from __future__ import annotations

import copy
from importlib.resources import files

import pytest

from bhop_gen.geometry.mesh import (
    Box,
    aabb_box,
    find_meshes,
    fmt_float,
    mesh_world_aabb,
    scale_box,
)
from bhop_gen.kv3 import Element, parse

TEMPLATE_TEXT = (files("bhop_gen") / "data" / "template_ref.vmap.txt").read_text(encoding="utf-8")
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


def _world() -> Element:
    root = next(element for element in parse(TEMPLATE_TEXT) if element.type == "CMapRootElement")
    return root.get("world")


def _platform() -> Element:
    return next(child for child in _world().get("children") if child.type == "CMapMesh")


def _trigger() -> Element:
    for child in _world().get("children"):
        props = child.get("entity_properties")
        if isinstance(props, Element) and props.get("classname") == "trigger_teleport":
            return next(element for element in child.iter_elements() if element.type == "CMapMesh")
    raise AssertionError("trigger_teleport brush not found in template")


def _stream(mesh: Element, key: str, attribute: str) -> list[str]:
    for stream in mesh.get("meshData").get(key).get("streams"):
        if stream.get("standardAttributeName") == attribute:
            return stream.get("data")
    raise AssertionError(f"{key}/{attribute} stream not found")


def _vectors(mesh: Element, key: str, attribute: str) -> list[tuple[float, ...]]:
    return [tuple(float(part) for part in value.split()) for value in _stream(mesh, key, attribute)]


def _extents(mesh: Element) -> tuple[float, float, float]:
    positions = _vectors(mesh, "vertexData", "position")
    return tuple(  # type: ignore[return-value]
        max(position[axis] for position in positions) - min(position[axis] for position in positions)
        for axis in range(3)
    )


def _face_spans(mesh: Element) -> dict[str, tuple[float, float]]:
    """Per face normal: (u span, v span) of its four texcoord rows."""
    normals = _stream(mesh, "faceVertexData", "normal")
    texcoords = _vectors(mesh, "faceVertexData", "texcoord")
    groups: dict[str, list[int]] = {}
    for index, normal in enumerate(normals):
        groups.setdefault(normal, []).append(index)
    spans = {}
    for normal, indices in groups.items():
        us = [texcoords[index][0] for index in indices]
        vs = [texcoords[index][1] for index in indices]
        spans[normal] = (max(us) - min(us), max(vs) - min(vs))
    return spans


# --- measurements -----------------------------------------------------------


def test_find_meshes_returns_both_brushes() -> None:
    root = next(element for element in parse(TEMPLATE_TEXT) if element.type == "CMapRootElement")
    meshes = find_meshes(root)
    assert len(meshes) == 2
    # document order: the entity-owned trigger brush precedes the world brush
    assert [mesh.get("nodeID") for mesh in meshes] == ["13", "5"]


def test_platform_aabb_box() -> None:
    assert aabb_box(_platform()) == Box(
        center=(-96.0, 704.0, 160.0),
        size=(1472.0, 1152.0, 320.0),
    )


# --- scaling ----------------------------------------------------------------


def test_scale_box_moves_and_resizes_platform() -> None:
    mesh = scale_box(_platform(), Box((100, 200, 300), (512, 512, 64)))

    assert mesh_world_aabb(mesh) == ((-156.0, -56.0, 268.0), (356.0, 456.0, 332.0))
    assert mesh.get("origin") == "100 200 300"

    positions = _vectors(mesh, "vertexData", "position")
    assert len(positions) == 8
    assert sorted({abs(position[0]) for position in positions}) == [256.0]
    assert sorted({abs(position[1]) for position in positions}) == [256.0]
    assert sorted({abs(position[2]) for position in positions}) == [32.0]


def test_texture_density_tracks_per_axis_factors() -> None:
    template = _platform()
    box = Box((0.0, 0.0, 0.0), (512.0, 256.0, 48.0))
    scaled = scale_box(template, box)
    extents = _extents(template)
    factors = [box.size[axis] / extents[axis] for axis in range(3)]

    old_spans = _face_spans(template)
    new_spans = _face_spans(scaled)
    assert set(old_spans) == set(new_spans)

    for normal, (old_u, old_v) in old_spans.items():
        new_u, new_v = new_spans[normal]
        perpendicular = [axis for axis in range(3) if float(normal.split()[axis]) == 0.0]
        assert len(perpendicular) == 2
        expected = sorted(factors[axis] for axis in perpendicular)
        measured = sorted((new_u / old_u, new_v / old_v))
        assert measured == pytest.approx(expected, rel=1e-6)


def test_non_uniform_box_keeps_topology_and_uv_streams() -> None:
    template = _platform()
    scaled = scale_box(template, Box((0.0, 0.0, 0.0), (512.0, 256.0, 48.0)))

    template_data = template.get("meshData")
    scaled_data = scaled.get("meshData")
    for key in INDEX_ARRAYS:
        assert scaled_data.get(key) == template_data.get(key)
    for attribute in ("normal", "tangent"):
        assert _stream(scaled, "faceVertexData", attribute) == _stream(template, "faceVertexData", attribute)
    assert scaled_data.get("materials") == template_data.get("materials")

    positions = _vectors(scaled, "vertexData", "position")
    assert sorted({abs(position[0]) for position in positions}) == [256.0]
    assert sorted({abs(position[1]) for position in positions}) == [128.0]
    assert sorted({abs(position[2]) for position in positions}) == [24.0]
    assert scaled.get("origin") == "0 0 0"


def test_template_element_is_not_mutated() -> None:
    template = _platform()
    snapshot = copy.deepcopy(template)

    scale_box(template, Box((100.0, 200.0, 300.0), (512.0, 256.0, 48.0)))

    assert template == snapshot


@pytest.mark.parametrize(
    "size",
    [(0.0, 512.0, 64.0), (-1.0, 512.0, 64.0), (512.0, 0.0, 64.0), (512.0, 512.0, -32.0)],
)
def test_non_positive_size_raises(size: tuple[float, float, float]) -> None:
    with pytest.raises(ValueError):
        scale_box(_platform(), Box((0.0, 0.0, 0.0), size))


def test_trigger_brush_under_floor() -> None:
    mesh = scale_box(_trigger(), Box((0.0, 0.0, -500.0), (4096.0, 2048.0, 128.0)))

    assert mesh_world_aabb(mesh) == ((-2048.0, -1024.0, -564.0), (2048.0, 1024.0, -436.0))
    assert mesh.get("origin") == "0 0 -500"


# --- formatting -------------------------------------------------------------


def test_fmt_float() -> None:
    assert fmt_float(256.0) == "256"
    assert fmt_float(-0.0) == "0"
    assert fmt_float(0.0) == "0"
    assert fmt_float(-13.0) == "-13"
    assert fmt_float(0.5) == "0.5"
    assert fmt_float(-4.521739130434782) == "-4.521739130434782"
