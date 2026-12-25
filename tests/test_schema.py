from __future__ import annotations

import re
from pathlib import Path

import pytest

from bhop_gen.cli import build_document, main
from bhop_gen.geometry.aabb import Aabb, overlap
from bhop_gen.geometry.mesh import Box, aabb_box, mesh_world_aabb
from bhop_gen.geometry.ramps import SurfRamp
from bhop_gen.geometry.trajectory import TrajectoryParams, generate
from bhop_gen.kv3 import Element, parse, validate, walk, write
from bhop_gen.kv3.schema import MapDocument, template_text
from bhop_gen.layouts import (
    DESTINATION_HEIGHT,
    TELEPORT_MARGIN,
    architecture_boxes,
    decor_pieces,
    linear_map,
    push_pad_boxes,
    room_supports,
    skyline_boxes,
    trajectory_map,
    zone_boxes,
)
from bhop_gen.layouts import SPAWN_HEIGHT as LAYOUT_SPAWN_HEIGHT

COUNT = 5
SIZE = (512.0, 512.0, 64.0)
STRIDE = 640.0
SPAWN_HEIGHT = 0.4147644043
TARGET_NAME = "tp_startB"


def _vec3(value: str) -> tuple[float, float, float]:
    x, y, z = (float(part) for part in value.split())
    return (x, y, z)


def _properties(entity: Element) -> Element:
    properties = entity.get("entity_properties")
    assert isinstance(properties, Element)
    return properties


@pytest.fixture(scope="module")
def document() -> MapDocument:
    return linear_map(COUNT)


@pytest.fixture(scope="module")
def text(document: MapDocument) -> str:
    return document.dump()


# --- (1) document is well-formed KV3 and round-trips ------------------------


def test_dump_is_valid_and_roundtrips(text: str) -> None:
    validate(text)
    assert write(parse(text)) == text


# --- (2) five platforms with tops on Z = 0 ----------------------------------


def test_platforms(document: MapDocument) -> None:
    meshes = document.world_meshes()
    assert len(meshes) == COUNT
    for index, mesh in enumerate(meshes):
        box = aabb_box(mesh)
        assert box.center[0] == pytest.approx(index * STRIDE)
        assert box.center[1] == pytest.approx(0.0)
        assert box.center[2] == pytest.approx(-SIZE[2] / 2)
        assert box.size == pytest.approx(SIZE)
        assert mesh_world_aabb(mesh)[1][2] == pytest.approx(0.0)


# --- (3) unique ids ---------------------------------------------------------


def test_ids_are_unique(text: str) -> None:
    nodes = [node for element in parse(text) for node in walk(element)]
    element_ids = [
        attr.value for node in nodes for attr in node.attrs if attr.key == "id"
    ]
    node_ids = [node.get("nodeID") for node in nodes if node.get("nodeID") is not None]
    assert len(element_ids) == len(set(element_ids))
    assert len(node_ids) == len(set(node_ids))


# --- (4) spawn / teleport wiring --------------------------------------------


def test_spawn_and_teleport_targets(document: MapDocument) -> None:
    spawns = document.entities("info_player_terrorist")
    assert len(spawns) == 1
    platform_top = mesh_world_aabb(document.world_meshes()[0])[1][2]
    origin = spawns[0].get("origin")
    assert isinstance(origin, str)
    assert _vec3(origin)[2] - platform_top == pytest.approx(SPAWN_HEIGHT, abs=1e-9)

    destinations = document.entities("info_teleport_destination")
    triggers = document.entities("trigger_teleport")
    assert len(destinations) == 1
    assert len(triggers) == 1
    assert _properties(destinations[0]).get("targetname") == TARGET_NAME
    assert _properties(triggers[0]).get("target") == TARGET_NAME


# --- (5) trigger volume covers the footprint and sits below the platforms ---


def test_trigger_volume(document: MapDocument) -> None:
    trigger = document.entities("trigger_teleport")[0]
    children = trigger.get("children")
    assert isinstance(children, list) and len(children) == 1
    low, high = mesh_world_aabb(children[0])
    assert high[2] <= -64.0
    for mesh in document.world_meshes():
        platform_low, platform_high = mesh_world_aabb(mesh)
        assert low[0] <= platform_low[0] and low[1] <= platform_low[1]
        assert high[0] >= platform_high[0] and high[1] >= platform_high[1]


# --- (6) prefix asset metadata ---------------------------------------------


def test_prefix_metadata(document: MapDocument, text: str) -> None:
    prefix = parse(text)[0]
    classnames = [_properties(entity).get("classname") for entity in document.entities()]
    names = sorted({str(name) for name in classnames})

    assert prefix.get("map_subasset_reference_names") == names
    assert prefix.get("map_subasset_reference_types") == ["entity"] * len(classnames)
    assert prefix.get("map_subasset_reference_counts") == [
        str(classnames.count(name)) for name in names
    ]
    references = prefix.get("map_asset_references")
    assert isinstance(references, list)
    assert references == sorted(set(references))
    assert "materials/tools/toolstrigger.vmat" in references


# --- (7) CLI ---------------------------------------------------------------


def test_cli_gen(tmp_path: Path) -> None:
    target = tmp_path / "maps" / "bhop_test_v1.vmap"
    assert main(["gen", "--name", "bhop_test_v1", "--out", str(target)]) == 0
    assert target.is_file()
    validate(target.read_text(encoding="utf-8"))


def test_cli_rejects_invalid_name(tmp_path: Path) -> None:
    target = tmp_path / "Bad-Name.vmap"
    assert main(["gen", "--name", "Bad-Name", "--out", str(target)]) == 2
    assert not target.exists()


# --- (8) surf ramps --------------------------------------------------------


RAMP = SurfRamp(
    center=(600.0, 0.0, -64.0),
    length=384.0,
    base_width=128.0,
    slope_deg=50.0,
    heading=0.0,
    side=1,
)


def _positions(mesh: Element) -> list[str]:
    """The mesh's ``vertexData`` position stream (one ``"x y z"`` string per row)."""
    mesh_data = mesh.get("meshData")
    assert isinstance(mesh_data, Element)
    vertex_data = mesh_data.get("vertexData")
    assert isinstance(vertex_data, Element)
    streams = vertex_data.get("streams")
    assert isinstance(streams, list)
    for stream in streams:
        assert isinstance(stream, Element)
        if stream.get("standardAttributeName") == "position":
            data = stream.get("data")
            assert isinstance(data, list)
            return data
    raise AssertionError("no position stream")


def _node_ids(text: str) -> list[str]:
    nodes = [node for element in parse(text) for node in walk(element)]
    return [node.get("nodeID") for node in nodes if node.get("nodeID") is not None]


@pytest.fixture
def ramp_document() -> MapDocument:
    """An empty world (template prototypes kept) for ramp-only assertions."""
    document = MapDocument.from_template()
    document.clear_world()
    return document


def test_ramp_mesh_aabb(ramp_document: MapDocument) -> None:
    mesh = ramp_document.ramp(RAMP)
    assert mesh in ramp_document.world_meshes()
    low, high = mesh_world_aabb(mesh)
    assert low == pytest.approx(RAMP.aabb.min, abs=1e-9)
    assert high == pytest.approx(RAMP.aabb.max, abs=1e-9)


def test_ramp_materials_are_asset_references(ramp_document: MapDocument) -> None:
    mesh = ramp_document.ramp(RAMP)
    mesh_data = mesh.get("meshData")
    assert isinstance(mesh_data, Element)
    materials = mesh_data.get("materials")
    assert isinstance(materials, list) and materials
    prefix = parse(ramp_document.dump())[0]
    references = prefix.get("map_asset_references")
    assert isinstance(references, list)
    for material in materials:
        assert material in references


def test_ramps_get_unique_ids_and_keep_the_prototype(ramp_document: MapDocument) -> None:
    before = _positions(ramp_document.wedge_prototype)
    ramp_document.ramp(RAMP)
    ramp_document.ramp(
        SurfRamp(
            center=(-600.0, 256.0, 0.0),
            length=256.0,
            base_width=192.0,
            slope_deg=45.0,
            heading=90.0,
            side=-1,
        )
    )
    ramp_document.platform(Box(center=(0.0, 0.0, -64.0), size=(256.0, 256.0, 128.0)))
    assert _positions(ramp_document.wedge_prototype) == before
    # The prototype itself never enters the world.
    assert ramp_document.wedge_prototype not in ramp_document.world_meshes()

    node_ids = _node_ids(ramp_document.dump())
    assert len(node_ids) == len(set(node_ids))


def test_dump_with_ramps_is_valid_and_roundtrips(ramp_document: MapDocument) -> None:
    ramp_document.ramp(RAMP)
    text = ramp_document.dump()
    validate(text)
    assert write(parse(text)) == text


def test_from_template_rejects_a_wedge_without_exactly_one_mesh() -> None:
    # The plain template: a root, but not exactly one CMapMesh.
    with pytest.raises(ValueError):
        MapDocument.from_template(wedge=template_text())
    # The template's prefix element alone: no CMapRootElement at all.
    with pytest.raises(ValueError):
        MapDocument.from_template(wedge=write([parse(template_text())[0]]))


# --- (9) trajectory layouts -------------------------------------------------

TRAJECTORY_BOUNDS_FLOOR_DROP = 512.0
TRAJECTORY_TRIGGER_TOP_OFFSET = 16.0


def _entity_origin(document: MapDocument, classname: str) -> tuple[float, float, float]:
    entities = document.entities(classname)
    assert len(entities) == 1
    origin = entities[0].get("origin")
    assert isinstance(origin, str)
    return _vec3(origin)


def test_trajectory_map_platforms_only() -> None:
    trajectory = generate(count=8, seed=1, finish=False, secrets_count=0)
    document = trajectory_map(trajectory)

    meshes = document.world_meshes()
    architecture = architecture_boxes(trajectory)
    base = architecture[0]
    base_top = base.center[2] + base.size[2] / 2.0
    assert len(architecture) == 2  # base slab + the start-platform column
    assert len(meshes) == (
        len(trajectory.platforms)
        + len(architecture)
        + len(decor_pieces(trajectory, base_top))
        + len(skyline_boxes(trajectory, base, 0))
    )
    for mesh, platform in zip(meshes, trajectory.platforms):
        low, high = mesh_world_aabb(mesh)
        assert low == pytest.approx(platform.aabb.min, abs=1e-9)
        assert high == pytest.approx(platform.aabb.max, abs=1e-9)

    first = trajectory.platforms[0]
    assert first.center == pytest.approx((0.0, 0.0, 0.0))
    spawn = _entity_origin(document, "info_player_terrorist")
    assert spawn[0] == pytest.approx(first.center[0], abs=1e-9)
    assert spawn[1] == pytest.approx(first.center[1], abs=1e-9)
    assert spawn[2] == pytest.approx(first.center[2] + LAYOUT_SPAWN_HEIGHT, abs=1e-9)

    destination = _entity_origin(document, "info_teleport_destination")
    assert destination[0] == pytest.approx(first.center[0], abs=1e-9)
    assert destination[1] == pytest.approx(first.center[1], abs=1e-9)
    assert destination[2] == pytest.approx(first.center[2] + DESTINATION_HEIGHT, abs=1e-9)

    # Sun and sky follow the trajectory bounds unioned with the base slab; the
    # slab sits below every solid and is concentric, so the top Z and the X/Y
    # centre are unchanged.
    bounds = trajectory.bounds
    base = architecture[0]
    lit_bounds = bounds.union(Aabb.from_center_size(base.center, base.size))
    center_x, center_y, _ = lit_bounds.center
    sun = _entity_origin(document, "light_environment")
    assert sun == pytest.approx((center_x, center_y, lit_bounds.max[2] + 256.0), abs=1e-9)
    sky = _entity_origin(document, "env_sky")
    assert sky == pytest.approx((center_x, center_y, lit_bounds.max[2]), abs=1e-9)

    triggers = document.entities("trigger_teleport")
    # One per-tier fall volume plus the whole-map safety net (Bug 1-2); the
    # safety trigger reuses the tier-0 destination as its target.
    assert len(triggers) == 2
    tier_trigger = triggers[0]
    assert _properties(tier_trigger).get("target") == "bh_tp_tier_0"
    assert _properties(triggers[1]).get("target") == "bh_tp_tier_0"
    children = tier_trigger.get("children")
    assert isinstance(children, list) and len(children) == 1
    low, high = mesh_world_aabb(children[0])
    # Per-tier fall volumes keep the tier footprint + margin in XY and are
    # trimmed in Z to a free slab below the tier solids.
    assert low[0] == pytest.approx(bounds.min[0] - TELEPORT_MARGIN, abs=1e-9)
    assert low[1] == pytest.approx(bounds.min[1] - TELEPORT_MARGIN, abs=1e-9)
    assert high[0] == pytest.approx(bounds.max[0] + TELEPORT_MARGIN, abs=1e-9)
    assert high[1] == pytest.approx(bounds.max[1] + TELEPORT_MARGIN, abs=1e-9)
    lowest_top = min(platform.center[2] for platform in trajectory.platforms)
    lowest_bottom = min(item.min[2] for item in [p.aabb for p in trajectory.platforms] + [r.aabb for _, r in trajectory.ramps])
    assert high[2] <= lowest_top - TRAJECTORY_TRIGGER_TOP_OFFSET + 1e-9
    assert low[2] >= lowest_bottom - TRAJECTORY_BOUNDS_FLOOR_DROP - 1e-9
    for aabb in [p.aabb for p in trajectory.platforms] + [r.aabb for _, r in trajectory.ramps]:
        assert not overlap(Aabb(low, high), aabb)

    text = document.dump()
    validate(text)
    assert write(parse(text)) == text


def test_trajectory_map_with_ramps() -> None:
    trajectory = generate(count=13, seed=1, ramp_every=4, finish=False, secrets_count=0)
    assert [segment for segment, _ in trajectory.ramps] == [3, 7, 11]
    document = trajectory_map(trajectory)

    meshes = document.world_meshes()
    architecture = architecture_boxes(trajectory)
    assert len(architecture) == 2
    base = architecture[0]
    base_top = base.center[2] + base.size[2] / 2.0
    assert len(meshes) == (
        13
        + 3
        + len(architecture)
        + len(decor_pieces(trajectory, base_top))
        + len(skyline_boxes(trajectory, base, 0))
    )
    for mesh, platform in zip(meshes[:13], trajectory.platforms):
        low, high = mesh_world_aabb(mesh)
        assert low == pytest.approx(platform.aabb.min, abs=1e-9)
        assert high == pytest.approx(platform.aabb.max, abs=1e-9)
    for mesh, (_, ramp) in zip(meshes[13:16], trajectory.ramps):
        low, high = mesh_world_aabb(mesh)
        assert low == pytest.approx(ramp.aabb.min, abs=1e-9)
        assert high == pytest.approx(ramp.aabb.max, abs=1e-9)

    trigger = document.entities("trigger_teleport")[0]
    children = trigger.get("children")
    assert isinstance(children, list) and len(children) == 1
    low, high = mesh_world_aabb(children[0])
    all_aabbs = [platform.aabb for platform in trajectory.platforms]
    all_aabbs.extend(ramp.aabb for _, ramp in trajectory.ramps)
    for aabb in all_aabbs:
        assert low[0] <= aabb.min[0] and low[1] <= aabb.min[1]
        assert high[0] >= aabb.max[0] and high[1] >= aabb.max[1]

    text = document.dump()
    validate(text)
    assert write(parse(text)) == text


def _mask_ids(text: str) -> str:
    """Replace fresh per-document GUIDs and reference ids with placeholders."""
    text = re.sub(
        r'"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"',
        '"<guid>"',
        text,
    )
    return re.sub(r'("referenceID" "uint64" )"0x[0-9a-fA-F]+"', r'\1"<ref>"', text)


def test_build_document_layout_selection() -> None:
    # Two separate documents get fresh GUIDs, so compare them modulo ids.
    # The plain linear row survives only for an explicit ramp_every=0 at the default seed.
    assert _mask_ids(build_document(5, 0, 0).dump()) == _mask_ids(linear_map(5).dump())

    # The default call follows the Medium preset, so it now carries ramps.
    medium = TrajectoryParams.for_preset("medium", count=13, seed=1)
    assert medium.ramp_every == 4
    default_document = build_document(13, 1)
    medium_traj = generate(medium)
    assert _mask_ids(default_document.dump()) == _mask_ids(trajectory_map(medium_traj, seed=1).dump())
    # 13 platforms, the ramps for segments 2, 6 and 9, plus the architecture.
    medium_architecture = architecture_boxes(medium_traj)
    medium_base = medium_architecture[0]
    medium_base_top = medium_base.center[2] + medium_base.size[2] / 2.0
    assert len(default_document.world_meshes()) == 13 + 3 + len(medium_architecture) + len(zone_boxes(medium_traj)) + len(room_supports(medium_traj)) + len(decor_pieces(medium_traj, medium_base_top)) + len(skyline_boxes(medium_traj, medium_base, 1)) + len(push_pad_boxes(medium_traj))

    trajectory_document = build_document(12, 1, 4)
    trajectory = generate(TrajectoryParams.for_preset("medium", count=12, seed=1, ramp_every=4))
    assert [segment for segment, _ in trajectory.ramps] == [2, 6]
    # 12 platforms, the ramps for segments 2 and 6, plus the architecture.
    trajectory_architecture = architecture_boxes(trajectory)
    trajectory_base = trajectory_architecture[0]
    trajectory_base_top = trajectory_base.center[2] + trajectory_base.size[2] / 2.0
    assert len(trajectory_document.world_meshes()) == 12 + 2 + len(trajectory_architecture) + len(zone_boxes(trajectory)) + len(room_supports(trajectory)) + len(decor_pieces(trajectory, trajectory_base_top)) + len(skyline_boxes(trajectory, trajectory_base, 1)) + len(push_pad_boxes(trajectory))


def test_cli_gen_trajectory(tmp_path: Path) -> None:
    target = tmp_path / "traj_t.vmap"
    argv = [
        "gen",
        "--name",
        "traj_t",
        "--seed",
        "1",
        "--count",
        "12",
        "--ramp-every",
        "4",
        "--waves",
        "off",
        "--out",
        str(target),
    ]
    assert main(argv) == 0
    assert target.is_file()
    text = target.read_text(encoding="utf-8")
    validate(text)
    assert write(parse(text)) == text

    root = next(element for element in parse(text) if element.type == "CMapRootElement")
    world = root.get("world")
    assert isinstance(world, Element)
    children = world.get("children")
    assert isinstance(children, list)
    meshes = [child for child in children if isinstance(child, Element) and child.type == "CMapMesh"]
    trajectory = generate(
        TrajectoryParams.for_preset("medium", count=12, seed=1, ramp_every=4, wave_len=None)
    )
    assert [segment for segment, _ in trajectory.ramps] == [3, 7]
    architecture = architecture_boxes(trajectory)
    base = architecture[0]
    base_top = base.center[2] + base.size[2] / 2.0
    assert len(meshes) == 12 + 2 + len(architecture) + len(zone_boxes(trajectory)) + len(room_supports(trajectory)) + len(decor_pieces(trajectory, base_top)) + len(skyline_boxes(trajectory, base, 1)) + len(push_pad_boxes(trajectory))
    for mesh, platform in zip(meshes[:12], trajectory.platforms):
        low, high = mesh_world_aabb(mesh)
        assert low == pytest.approx(platform.aabb.min, abs=1e-9)
        assert high == pytest.approx(platform.aabb.max, abs=1e-9)
    for mesh, (_, ramp) in zip(meshes[12:14], trajectory.ramps):
        low, high = mesh_world_aabb(mesh)
        assert low == pytest.approx(ramp.aabb.min, abs=1e-9)
        assert high == pytest.approx(ramp.aabb.max, abs=1e-9)
