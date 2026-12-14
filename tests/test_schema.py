from __future__ import annotations

from pathlib import Path

import pytest

from bhop_gen.cli import main
from bhop_gen.geometry.mesh import aabb_box, mesh_world_aabb
from bhop_gen.kv3 import Element, parse, validate, walk, write
from bhop_gen.kv3.schema import MapDocument
from bhop_gen.layouts import linear_map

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
