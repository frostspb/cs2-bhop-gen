"""The ``trigger_push`` calibration lab (``python -m bhop_gen lab``)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

import bhop_gen.cli as cli
from bhop_gen.compiler.runner import CompileResult, CompileStats
from bhop_gen.geometry.aabb import Aabb
from bhop_gen.geometry.ballistics import emitted_push_speed
from bhop_gen.geometry.mesh import mesh_world_aabb
from bhop_gen.kv3 import Element, parse, validate, write
from bhop_gen.kv3.schema import format_vec3
from bhop_gen.push_lab import (
    LAB_LANE_PITCH,
    LAB_START_TARGETNAME,
    LAB_TRIGGER_HEIGHT,
    SPAWNFLAGS_ONCE_ONLY,
    SPAWNFLAGS_PRODUCTION,
    format_lab_report,
    lab_variants,
    push_lab_map,
)

LANE_KEYS = ("A", "B", "C")


def _properties(entity: Element) -> Element:
    properties = entity.get("entity_properties")
    assert isinstance(properties, Element)
    return properties


def _aabb(entity: Element) -> Aabb:
    children = entity.get("children")
    assert isinstance(children, list) and len(children) == 1
    return Aabb.from_bounds(*mesh_world_aabb(children[0]))


def test_lab_variants_share_geometry_and_differ_in_knobs() -> None:
    variants = lab_variants()
    assert tuple(variant.key for variant in variants) == LANE_KEYS
    a, b, c = variants
    assert (a.spawnflags, b.spawnflags, c.spawnflags) == (
        SPAWNFLAGS_ONCE_ONLY,
        SPAWNFLAGS_ONCE_ONLY,
        SPAWNFLAGS_PRODUCTION,
    )
    # Spawnflag 1 (Clients) is mandatory: a lane without it never fires (CS2 test).
    assert SPAWNFLAGS_PRODUCTION == 1 | 4096 == 4097
    assert SPAWNFLAGS_ONCE_ONLY == 1 | 4096 | 128 == 4225
    assert (a.triggeronstarttouch, b.triggeronstarttouch, c.triggeronstarttouch) == (
        True,
        True,
        False,
    )
    # Same analytic arc for every lane: same direction, same rise, same run.
    assert a.direction == b.direction == c.direction
    assert a.solution.rise == pytest.approx(512.0)
    # Pad flush with the slab edge (x 432), receiver 224 u beyond the shaft.
    assert a.solution.run == pytest.approx(400.0)
    vz = (2.0 * 800.0 * (512.0 + a.solution.apex_extra)) ** 0.5
    t = (vz + (2.0 * 800.0 * a.solution.apex_extra) ** 0.5) / 800.0
    assert a.solution.speed == pytest.approx((vz**2 + (400.0 / t) ** 2) ** 0.5)
    # Speeds: A full analytic speed, B 0.65, C 0.25 of it.
    assert (a.speed_scale, b.speed_scale, c.speed_scale) == (1.0, 0.65, 0.25)
    assert a.speed == emitted_push_speed(a.solution, 1.0)
    assert b.speed == emitted_push_speed(b.solution, 0.65)
    assert c.speed == emitted_push_speed(c.solution, 0.25)
    assert a.speed > b.speed > c.speed
    # Lanes side by side, receivers +512 u above the slab top (Z = 0).
    assert [variant.lane_y for variant in variants] == [
        -LAB_LANE_PITCH,
        0.0,
        LAB_LANE_PITCH,
    ]
    for variant in variants:
        assert variant.receiver.max[2] == pytest.approx(512.0)
        # A 64 u zone on the 8 u pad catches both a running and a jumped entry.
        assert variant.trigger_box.size[2] == pytest.approx(LAB_TRIGGER_HEIGHT)
        zone = Aabb.from_center_size(variant.trigger_box.center, variant.trigger_box.size)
        assert zone.min[2] == pytest.approx(8.0)
        assert zone.max[2] == pytest.approx(8.0 + LAB_TRIGGER_HEIGHT)
        assert variant.pad_box.center[2] - variant.pad_box.size[2] / 2.0 == pytest.approx(0.0)


def test_push_lab_map_emits_three_labelled_lanes() -> None:
    document = push_lab_map()
    pushes = document.entities("trigger_push")
    assert len(pushes) == 3
    for entity, variant in zip(pushes, lab_variants()):
        props = _properties(entity)
        assert props.get("classname") == "trigger_push"
        assert props.get("spawnflags") == str(variant.spawnflags)
        assert props.get("triggeronstarttouch") == str(int(variant.triggeronstarttouch))
        assert props.get("speed") == str(variant.speed)
        assert props.get("pushdir") == format_vec3(variant.direction)
        assert _aabb(entity).min == pytest.approx(Aabb.from_box(variant.trigger_box).min)
        assert _aabb(entity).max == pytest.approx(Aabb.from_box(variant.trigger_box).max)

    # Slab + 3 pads + 3 x 3 receiver strips, one fall catcher back to the start.
    assert len(document.world_meshes()) == 1 + 3 + 9
    teleports = document.entities("trigger_teleport")
    assert len(teleports) == 1
    assert _properties(teleports[0]).get("target") == LAB_START_TARGETNAME
    destinations = document.entities("info_teleport_destination")
    assert len(destinations) == 1
    assert _properties(destinations[0]).get("targetname") == LAB_START_TARGETNAME
    assert len(document.entities("info_player_terrorist")) == 3

    text = document.dump()
    validate(text)
    assert write(parse(text)) == text


def test_format_lab_report_lists_every_lane() -> None:
    report = format_lab_report(lab_variants())
    for key in LANE_KEYS:
        assert f" {key} " in report
    assert "4225" in report
    assert "analytic speed" in report


def test_cli_lab_writes_compiles_and_publishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    vmap = tmp_path / "lab.vmap"
    vpk = tmp_path / "addon" / "lab.vpk"
    vpk.parent.mkdir(parents=True)
    vpk.write_text("vpk")
    cs2_root = tmp_path / "cs2"
    monkeypatch.setattr(
        cli,
        "compile_map",
        lambda *a, **k: CompileResult(
            command=["resourcecompiler.exe"],
            returncode=0,
            duration_s=0.5,
            stdout="",
            stats=CompileStats(15, 0, 0),
            output_vpk=vpk,
            vmap=vmap,
        ),
    )
    calls: list[tuple[Path, Path]] = []

    def copy(src, dst):
        calls.append((Path(src), Path(dst)))

    monkeypatch.setattr(shutil, "copy2", copy)

    code = cli.main(
        [
            "lab",
            "--name",
            "lab_t",
            "--out",
            str(vmap),
            "--cs2-root",
            str(cs2_root),
        ]
    )

    assert code == 0
    out = capsys.readouterr().out
    assert "lane spawnflags" in out
    assert vmap.is_file()
    assert "trigger_push" in vmap.read_text(encoding="utf-8")
    assert calls == [(vpk, cs2_root / "game" / "csgo" / "maps" / "lab_t.vpk")]
