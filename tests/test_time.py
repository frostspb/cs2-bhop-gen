"""Stage 3.4: time-of-day lighting (day = theme values, night = night preset)."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

from bhop_gen.cli import build_document, main
from bhop_gen.kv3 import Element, validate
from bhop_gen.kv3.schema import MapDocument
from bhop_gen.layouts import linear_map, trajectory_map
from bhop_gen.themes import (
    DEFAULT_TIME,
    NIGHT_SKY_TARGETNAME,
    TIME_DAY,
    TIME_NAMES,
    TIME_NIGHT,
    TimePreset,
    get_theme,
    get_time,
    load_themes,
)

SKY_EXPECTED = {
    "targetname": NIGHT_SKY_TARGETNAME,
    "skyname": "materials/skybox/sky_rain_night_01.vmat",
    "tint_color": "255 255 255 255",
    "brightnessscale": ".25",
}
SUN_EXPECTED = {
    "color": "170 195 255",
    "brightness": "0.6",
    "skycolor": "110 130 170",
    "skyintensity": "0.8",
    "skytexture": NIGHT_SKY_TARGETNAME,
    "skytexturescale": "1.0",
}


def _properties(entity: Element) -> Element:
    properties = entity.get("entity_properties")
    assert isinstance(properties, Element)
    return properties


def _mask_ids(text: str) -> str:
    """Replace fresh per-document GUIDs and reference ids with placeholders."""
    text = re.sub(
        r'"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"',
        '"<guid>"',
        text,
    )
    return re.sub(r'("referenceID" "uint64" )"0x[0-9a-fA-F]+"', r'\1"<ref>"', text)


def _sample_trajectory():
    from bhop_gen.geometry.trajectory import TrajectoryParams, generate

    return generate(TrajectoryParams.for_preset("medium", count=25, seed=1))


# --- night preset -----------------------------------------------------------


def test_time_constants_and_night_preset() -> None:
    assert TIME_DAY == "day"
    assert TIME_NIGHT == "night"
    assert TIME_NAMES == ("day", "night")
    assert DEFAULT_TIME == TIME_DAY
    day = get_time(TIME_DAY)
    night = get_time(TIME_NIGHT)
    assert isinstance(day, TimePreset) and day.name == TIME_DAY
    # Day leaves every sky/light field to the theme and the template.
    assert all(
        getattr(day, field) is None
        for field in (
            "skyname",
            "sky_targetname",
            "tint_color",
            "brightnessscale",
            "color",
            "brightness",
            "skycolor",
            "skyintensity",
            "skytexturescale",
        )
    )
    assert night.skyname == SKY_EXPECTED["skyname"]
    assert night.sky_targetname == SKY_EXPECTED["targetname"]
    assert night.tint_color == SKY_EXPECTED["tint_color"]
    assert night.brightnessscale == SKY_EXPECTED["brightnessscale"]
    assert night.color == SUN_EXPECTED["color"]
    assert night.brightness == SUN_EXPECTED["brightness"]
    assert night.skycolor == SUN_EXPECTED["skycolor"]
    assert night.skyintensity == SUN_EXPECTED["skyintensity"]
    assert night.skytexturescale == SUN_EXPECTED["skytexturescale"]
    for value in (night.color, night.skycolor):
        assert len(value.split()) == 3
    with pytest.raises(ValueError, match="time must be one of"):
        get_time("dusk")


def _assert_night_entities(document: MapDocument) -> None:
    sky = document.entities("env_sky")[0]
    sky_props = _properties(sky)
    for key, expected in SKY_EXPECTED.items():
        assert sky_props.get(key) == expected, key
    sun = document.entities("light_environment")[0]
    sun_props = _properties(sun)
    for key, expected in SUN_EXPECTED.items():
        assert sun_props.get(key) == expected, key
    # light_environment.skytexture references the env_sky targetname.
    assert sun_props.get("skytexture") == sky_props.get("targetname")
    for entity in (sky, sun):
        for attr in _properties(entity).attrs:
            if attr.key != "id":
                assert isinstance(attr.value, str), attr.key
    text = document.dump()
    validate(text)
    assert SKY_EXPECTED["skyname"] in text


def test_night_linear_map_and_trajectory_map() -> None:
    # Linear layout with an explicit theme.
    _assert_night_entities(linear_map(5, theme="concrete_facility", time=TIME_NIGHT))
    # Default trajectory layout.
    _assert_night_entities(build_document(12, 1, 4, time=TIME_NIGHT))
    # Every theme takes the same night sky and light, only the materials differ.
    for name in sorted(load_themes()):
        document = trajectory_map(_sample_trajectory(), name, time=TIME_NIGHT)
        _assert_night_entities(document)


# --- day identity -----------------------------------------------------------


def test_day_is_template_and_theme_values() -> None:
    template = MapDocument.from_template()
    tpl_sky = _properties(template.entities("env_sky")[0])
    tpl_sun = _properties(template.entities("light_environment")[0])
    for name in sorted(load_themes()):
        theme = get_theme(name)
        document = linear_map(5, theme=name)
        sky = _properties(document.entities("env_sky")[0])
        sun = _properties(document.entities("light_environment")[0])
        assert sky.get("skyname") == theme.skyname
        assert sky.get("targetname") == tpl_sky.get("targetname") == ""
        assert sky.get("tint_color") == tpl_sky.get("tint_color")
        assert sky.get("brightnessscale") == tpl_sky.get("brightnessscale")
        assert sun.get("color") == theme.light.color == "255 255 255"
        assert sun.get("brightness") == theme.light.brightness
        assert sun.get("skyintensity") == theme.light.skyintensity
        assert sun.get("skycolor") == tpl_sun.get("skycolor")
        assert sun.get("skytexture") == tpl_sun.get("skytexture") == ""
        assert sun.get("skytexturescale") == tpl_sun.get("skytexturescale")
        # Default time is day, and explicit day matches.
        assert _mask_ids(linear_map(5, theme=name, time="day").dump()) == _mask_ids(
            document.dump()
        )


def test_day_output_matches_pre_stage_3_4_anchor() -> None:
    """Masked day dumps are byte-identical to the output before Stage 3.4."""
    anchors = [
        ("linear_default", build_document(5, 0, 0), "b92d66bd0412bd104a92ab3d40b00371bee6c1bb53ceffc0bf0e9149fc81150a"),
        # All four anchors re-pinned 2026-12-20 for the bhop cvar chain: every map
        # now carries logic_auto + point_servercommand (7 OnMapSpawn links).
        # traj_default re-anchored 2026-12-19 (safety trigger spans the whole base
        # slab) and again the same day for the push lab port: push zones are now
        # 64 u tall, spawnflags 4225, triggeronstarttouch 1, speed * 1.10; and 2026-12-20
        # for the ground slot: the base slab takes a per-seed theme variant.
        # Re-pinned 2026-12-23: preset gap/drop lower bounds; platform materials
        # now alternate base / base_alt (linear anchors; traj_default both);
        # again for the first-gap floor (DEFAULT_FIRST_GAP_MIN = 48).
        # Re-pinned 2026-12-24: mirrored pair base gap / lateral shift, top-tier
        # chute guarantee, push receiver footprint fixed at PUSH_RECEIVER_SIZE
        # and per-preset ascent heights (medium 672, hard 832).
        # Re-pinned 2026-12-25: decor + skyline brushes joined trajectory maps.
        (
            "traj_default",
            build_document(12, 1, 4),
            "e7724f830050468a4c10bb6f348a0e2a13d81f479fc3d456f88851d73a3aae87",
        ),
        (
            "linear_concrete",
            build_document(5, 0, 0, theme="concrete_facility"),
            "fe70c9c28369d6b5fd92be4a3bab89010eaba4543c0f6bd4aef22949929a005a",
        ),
        (
            "linear_greybox",
            build_document(5, 0, 0, theme="greybox_dev"),
            "a33ffca98f0cb4e5ac8c01e83b69fce8da0e11a5e8fb83b0d25af65bd743bb63",
        ),
    ]
    for name, document, expected in anchors:
        masked = _mask_ids(document.dump())
        assert hashlib.sha256(masked.encode()).hexdigest() == expected, name


# --- unknown keys are never written ----------------------------------------


def test_night_entities_only_use_template_keys() -> None:
    template = MapDocument.from_template()
    document = build_document(12, 1, 4, time=TIME_NIGHT)
    for cls in ("env_sky", "light_environment"):
        tpl_keys = {attr.key for attr in _properties(template.entities(cls)[0]).attrs}
        doc_keys = {attr.key for attr in _properties(document.entities(cls)[0]).attrs}
        assert doc_keys == tpl_keys, cls
    # No point-light entities are ever added.
    classnames = {
        _properties(entity).get("classname") for entity in document.entities()
    }
    assert "light_rect" not in classnames and "light_omni2" not in classnames
    # logic_auto + point_servercommand: the bhop cvar chain (2026-12-20).
    assert classnames == {
        "env_sky",
        "info_player_terrorist",
        "info_teleport_destination",
        "light_environment",
        "trigger_push",
        "trigger_teleport",
        "logic_auto",
        "point_servercommand",
    }


# --- CLI --------------------------------------------------------------------


def test_cli_time_argument_and_print(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "night.vmap"
    assert (
        main(
            [
                "gen",
                "--name",
                "night_t",
                "--count",
                "5",
                "--ramp-every",
                "0",
                "--time",
                "night",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    stdout = capsys.readouterr().out
    assert "time: night" in stdout
    text = out.read_text(encoding="utf-8")
    validate(text)
    assert SKY_EXPECTED["skyname"] in text
    assert f'"skytexture" "string" "{NIGHT_SKY_TARGETNAME}"' in text

    out_day = tmp_path / "day.vmap"
    assert (
        main(
            [
                "gen",
                "--name",
                "day_t",
                "--count",
                "5",
                "--ramp-every",
                "0",
                "--out",
                str(out_day),
            ]
        )
        == 0
    )
    assert "time: day" in capsys.readouterr().out
    assert SKY_EXPECTED["skyname"] not in out_day.read_text(encoding="utf-8")


def test_cli_rejects_invalid_time(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "bad_time.vmap"
    assert main(["gen", "--name", "bad_t", "--time", "dusk", "--out", str(target)]) == 2
    assert not target.exists()
    with pytest.raises(ValueError, match="time must be one of"):
        build_document(5, 0, 0, time="dusk")
