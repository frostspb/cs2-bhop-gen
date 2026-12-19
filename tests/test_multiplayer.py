"""Multiplayer cvars out of the box (``logic_auto`` -> ``point_servercommand``)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from bhop_gen.cli import build_document, main
from bhop_gen.geometry.trajectory import TrajectoryParams, generate
from bhop_gen.kv3 import Element
from bhop_gen.kv3.schema.multiplayer import (
    BHOP_CVARS,
    CONNECTION_DELAY,
    CONNECTION_FIRST_DELAY,
    LOGIC_AUTO_CLASSNAME,
    LOGIC_AUTO_SPAWNFLAGS,
    SERVER_COMMAND_CLASSNAME,
    SERVER_COMMAND_TARGETNAME,
)
from bhop_gen.layouts import linear_map, trajectory_map
from vpk_tree import cs2_root

#: The chain in execution order: cheats first, then the bhop and round cvars.
EXPECTED_CVARS = (
    "sv_cheats 1",
    "sv_enablebunnyhopping 1",
    "sv_autobunnyhopping 1",
    "sv_airaccelerate 150",
    "sv_staminamax 0",
    "mp_roundtime 60",
    "mp_freezetime 0",
)


def _properties(entity: Element) -> Element:
    properties = entity.get("entity_properties")
    assert isinstance(properties, Element)
    return properties


def _connections(entity: Element) -> list[Element]:
    connections = entity.get("connectionsData")
    assert isinstance(connections, list)
    return [item for item in connections if isinstance(item, Element)]


def _documents() -> dict[str, object]:
    params = TrajectoryParams.for_preset("medium", count=25, seed=1)
    return {
        "trajectory": trajectory_map(generate(params), "hazard_industrial"),
        "linear": linear_map(7, theme="concrete_facility"),
    }


def test_cvar_constants() -> None:
    assert BHOP_CVARS == EXPECTED_CVARS
    # sv_cheats first with no delay; the rest wait a couple of ticks behind it.
    assert CONNECTION_FIRST_DELAY == "0"
    assert CONNECTION_DELAY == "0.05"
    assert LOGIC_AUTO_CLASSNAME == "logic_auto"
    assert SERVER_COMMAND_CLASSNAME == "point_servercommand"
    assert SERVER_COMMAND_TARGETNAME == "bh_srv_cmd"
    assert LOGIC_AUTO_SPAWNFLAGS == "1"


@pytest.mark.parametrize("kind", ["trajectory", "linear"])
def test_every_map_carries_the_cvar_chain(kind: str) -> None:
    document = _documents()[kind]
    autos = document.entities(LOGIC_AUTO_CLASSNAME)
    commands = document.entities(SERVER_COMMAND_CLASSNAME)
    assert len(autos) == 1
    assert len(commands) == 1

    auto, command = autos[0], commands[0]
    assert _properties(auto).get("targetname") == ""
    assert _properties(auto).get("spawnflags") == LOGIC_AUTO_SPAWNFLAGS
    assert _properties(auto).get("globalstate") == ""
    assert _properties(command).get("targetname") == SERVER_COMMAND_TARGETNAME
    assert _connections(command) == []

    connections = _connections(auto)
    assert [item.get("overrideParam") for item in connections] == list(EXPECTED_CVARS)
    for index, item in enumerate(connections):
        # Field-for-field the Hammer reference (refs/io_sample.txt).
        assert item.type == "DmeConnectionData"
        assert item.get("outputName") == "OnMapSpawn"
        assert item.get("targetType") == "7"
        assert item.get("targetName") == SERVER_COMMAND_TARGETNAME
        assert item.get("inputName") == "Command"
        assert item.get("delay") == (CONNECTION_FIRST_DELAY if index == 0 else CONNECTION_DELAY)
        assert item.get("timesToFire") == "-1"
        assert re.fullmatch(r"[0-9a-f-]{36}", str(item.get("id")))


def test_dumped_connections_match_the_hammer_sample_layout() -> None:
    text = trajectory_map(generate(TrajectoryParams(count=12, seed=3))).dump()
    # Once as the entity classname and once in the prefix asset-reference names.
    assert text.count('"logic_auto"') == 2
    assert text.count('"point_servercommand"') == 2
    assert text.count('"DmeConnectionData"') == len(EXPECTED_CVARS)
    head = text.index('"classname" "string" "logic_auto"')
    assert head > 0
    for cvar in EXPECTED_CVARS:
        assert f'"overrideParam" "string" "{cvar}"' in text


def test_without_cvars_the_entities_are_absent() -> None:
    params = TrajectoryParams.for_preset("medium", count=25, seed=1)
    document = trajectory_map(generate(params), "hazard_industrial", cvars=False)
    assert document.entities(LOGIC_AUTO_CLASSNAME) == []
    assert document.entities(SERVER_COMMAND_CLASSNAME) == []
    linear = linear_map(7, cvars=False)
    assert linear.entities(LOGIC_AUTO_CLASSNAME) == []
    assert linear.entities(SERVER_COMMAND_CLASSNAME) == []


def test_cli_flag(tmp_path: Path) -> None:
    out = tmp_path / "with.vmap"
    assert main(["gen", "--name", "with_t", "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert '"logic_auto"' in text
    for cvar in EXPECTED_CVARS:
        assert f'"{cvar}"' in text

    out_off = tmp_path / "without.vmap"
    assert main(["gen", "--name", "without_t", "--out", str(out_off), "--no-cvars"]) == 0
    text_off = out_off.read_text(encoding="utf-8")
    assert "logic_auto" not in text_off
    assert "sv_cheats" not in text_off

    # build_document is the library entry point behind the CLI flag.
    assert build_document(5, 0, 0, cvars=False).entities(LOGIC_AUTO_CLASSNAME) == []
    assert len(build_document(5, 0, 0).entities(LOGIC_AUTO_CLASSNAME)) == 1


def test_classnames_and_io_match_base_fgd() -> None:
    fgd = cs2_root() / "game" / "core" / "base.fgd"
    if not fgd.is_file():
        pytest.skip(f"base.fgd not found at {fgd}")
    text = fgd.read_text(encoding="utf-8", errors="replace")

    def block(classname: str) -> str:
        match = re.search(rf"= {classname}\s*:\s*\n(.*?)\n\]", text, re.S)
        assert match, f"{classname} is not declared in base.fgd"
        return match.group(1)

    assert re.search(r"output OnMapSpawn\(void\)", block("logic_auto"))
    assert re.search(r"input Command\(string\)", block("point_servercommand"))
