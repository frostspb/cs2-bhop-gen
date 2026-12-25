"""Stage 3.5: whole-map themes (materials, sky, day light, push pads)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import pytest

from bhop_gen.cli import build_document, main
from bhop_gen.geometry.mesh import mesh_world_aabb
from bhop_gen.geometry.trajectory import TrajectoryParams, generate
from bhop_gen.kv3 import Element, validate
from bhop_gen.layouts import (
    ALT_PLATFORM_EVERY,
    ALT_PLATFORM_OFFSET,
    PUSH_PAD_MARGIN,
    PUSH_PAD_THICKNESS,
    architecture_boxes,
    decor_pieces,
    linear_map,
    push_pad_boxes,
    room_supports,
    skyline_boxes,
    trajectory_map,
    zone_boxes,
)
from bhop_gen.themes import (
    DEFAULT_THEME,
    GROUND_MAX,
    GROUND_MIN,
    MATERIAL_PATTERN,
    SLOT_NAMES,
    ThemePreset,
    get_theme,
    load_themes,
    resolve_theme,
    validate_themes,
)
from vpk_tree import cs2_root, read_vpk_tree

EXPECTED_THEMES = {
    "greybox_dev",
    "flat_plastic_lab",
    "concrete_facility",
    "hazard_industrial",
}
EXPECTED_MATERIALS = {
    "greybox_dev": {
        "base": "materials/dev/csgo_grey.vmat",
        "base_alt": "materials/tools/toolsgrey.vmat",
        "ramp": "materials/dev/graygrid.vmat",
        "checkpoint": "materials/pbr_defaults/default_orange001.vmat",
        "finish": "materials/de_inferno/ground/inferno_stone_floor_04b_red.vmat",
        "push": "materials/props/hazardstrip001a.vmat",
        "room": "materials/pbr_defaults/default_concrete_wall002.vmat",
        "sky": "materials/skybox/sky_cs15_daylight01_hdr.vmat",
        "ground": [
            "materials/asphalt/hr_c/hr_asphalt_001.vmat",
            "materials/dev/cobblestone_001.vmat",
        ],
    },
    "flat_plastic_lab": {
        "base": "materials/de_overpass/misc/gray_50.vmat",
        "base_alt": "materials/cs_italy/black.vmat",
        "ramp": "materials/dev/pbr_reflectivity_80b.vmat",
        "checkpoint": "materials/concrete/hr_c/hr_concrete_wall_painted_001_green_light.vmat",
        "finish": "materials/concrete/hr_c/hr_concrete_wall_painted_001_blue_light.vmat",
        "push": "materials/de_overpass/misc/orange_blend.vmat",
        "room": "materials/plaster/plasterceiling_int_01.vmat",
        "sky": "materials/skybox/sky_csgo_cloudy01.vmat",
        "ground": [
            "materials/ground/hr_g/hr_gravel_001.vmat",
            "materials/stone/hr_stone/hr_pebbledash_001.vmat",
        ],
    },
    "concrete_facility": {
        "base": "materials/concrete/hr_c/hr_concrete_floor_001.vmat",
        "base_alt": "materials/concrete/hr_c/hr_concrete_polished_001.vmat",
        "ramp": "materials/shared_base/metal/metal_diamondplate_001.vmat",
        "checkpoint": "materials/concrete/hr_c/hr_concrete_wall_painted_001_green.vmat",
        "finish": "materials/concrete/hr_c/hr_concrete_wall_painted_001_blue.vmat",
        "push": "materials/de_nuke/hr_nuke/hazard_stripe_001.vmat",
        "room": "materials/concrete/hr_c/hr_concrete_wall_001.vmat",
        "sky": "materials/skybox/sky_de_overpass_01.vmat",
        "ground": [
            "materials/nature/hr_c/hr_grass_dirt_blend_001.vmat",
            "materials/shared_base/grass/grass_001.vmat",
        ],
    },
    "hazard_industrial": {
        "base": "materials/metal/hr_metal/hr_metal_panel_001.vmat",
        "base_alt": "materials/metal/hr_metal/hr_metal_floor_001.vmat",
        "ramp": "materials/metal/hr_metal/hr_metal_grating_001.vmat",
        "checkpoint": "materials/metal/hr_metal/hr_metal_corrugated_001.vmat",
        "finish": "materials/concrete/hr_c/hr_concrete_wall_painted_002_blue_light.vmat",
        "push": "materials/pbr_defaults/default_orange001.vmat",
        "room": "materials/trim/metal_trim_painted_01.vmat",
        "sky": "materials/skybox/sky_de_nuke.vmat",
        "ground": [
            "materials/asphalt/hr_c/hr_asphalt_001.vmat",
            "materials/asphalt/hr_c/hr_asphalt_gravel_blend_001_cheap.vmat",
            "materials/shared_base/grass/grass_001.vmat",
        ],
    },
}


# --- themes.json / themes.py ------------------------------------------------


def test_packaged_themes_json_format() -> None:
    payload = json.loads(
        (
            Path(__file__).resolve().parents[1] / "src" / "bhop_gen" / "data" / "themes.json"
        ).read_text(encoding="utf-8")
    )
    assert payload["version"] == 1
    assert payload["default"] == DEFAULT_THEME == "hazard_industrial"
    assert set(payload["themes"]) == EXPECTED_THEMES
    themes = load_themes()
    assert isinstance(themes, dict)
    for name, expected in EXPECTED_MATERIALS.items():
        theme = themes[name]
        assert isinstance(theme, ThemePreset)
        assert theme.name == name
        assert theme.label
        for slot in SLOT_NAMES:
            assert getattr(theme, slot) == expected[slot]
            assert MATERIAL_PATTERN.match(getattr(theme, slot))
        assert theme.skyname == expected["sky"]
        assert MATERIAL_PATTERN.match(theme.skyname)
        # The base-slab variants: a per-seed choice, unique within the theme.
        assert theme.ground == tuple(expected["ground"])
        assert GROUND_MIN <= len(theme.ground) <= GROUND_MAX
        assert not set(theme.ground) & set(theme.slots.values())
        assert theme.light.color == "255 255 255"
        assert theme.light.brightness == "0.7"
        assert theme.light.skyintensity == "1.0"
        # Every slot path is unique within a theme.
        assert len(set(theme.slots.values())) == len(SLOT_NAMES)
        assert theme.base != theme.ramp != theme.finish
        assert theme.base != theme.finish


def test_get_theme_and_unknown_name() -> None:
    assert get_theme("greybox_dev").ramp == "materials/dev/graygrid.vmat"
    with pytest.raises(ValueError, match="unknown theme"):
        get_theme("missing_theme")


def test_resolve_theme_is_deterministic_per_seed() -> None:
    themes = load_themes()
    for seed in range(20):
        first = resolve_theme("random", seed)
        second = resolve_theme("random", seed)
        assert first == second
        assert first.name in themes
        assert resolve_theme(None, seed).name == DEFAULT_THEME
        assert resolve_theme("greybox_dev", seed).name == "greybox_dev"
    picks = {resolve_theme("random", seed).name for seed in range(30)}
    assert len(picks) > 1
    with pytest.raises(ValueError, match="unknown theme"):
        resolve_theme("nope", 0)


def _valid_payload() -> dict:
    return {
        "version": 1,
        "default": "greybox_dev",
        "themes": {
            "greybox_dev": {
                "label": "Greybox",
                "base": "materials/a/base.vmat",
                "base_alt": "materials/a/base_alt.vmat",
                "ramp": "materials/a/ramp.vmat",
                "checkpoint": "materials/a/checkpoint.vmat",
                "finish": "materials/a/finish.vmat",
                "push": "materials/a/push.vmat",
                "room": "materials/a/room.vmat",
                "ground": ["materials/a/ground_a.vmat", "materials/a/ground_b.vmat"],
                "glow": "materials/a/glow.vmat",
                "glow_accent": "materials/a/glow_accent.vmat",
                "glow_beam": "materials/a/glow_beam.vmat",
                "skyline": ["materials/a/skyline_a.vmat", "materials/a/skyline_b.vmat"],
                "sky": {"skyname": "materials/sky/sky.vmat"},
                "light": {"color": "255 255 255", "brightness": "0.7", "skyintensity": "1.0"},
            }
        },
    }


def test_validation_rejects_bad_payloads() -> None:
    assert set(validate_themes(_valid_payload())) == {"greybox_dev"}

    missing_slot = _valid_payload()
    del missing_slot["themes"]["greybox_dev"]["room"]
    with pytest.raises(ValueError, match="missing slot 'room'"):
        validate_themes(missing_slot)

    bad_pattern = _valid_payload()
    bad_pattern["themes"]["greybox_dev"]["base"] = "materials/a/bad path.vmat"
    with pytest.raises(ValueError, match="must match"):
        validate_themes(bad_pattern)

    backslash = _valid_payload()
    backslash["themes"]["greybox_dev"]["base"] = "materials\\a\\base.vmat"
    with pytest.raises(ValueError, match="must match"):
        validate_themes(backslash)

    duplicate = _valid_payload()
    duplicate["themes"]["greybox_dev"]["room"] = "materials/a/base.vmat"
    with pytest.raises(ValueError, match="reuses material"):
        validate_themes(duplicate)

    same_role = _valid_payload()
    same_role["themes"]["greybox_dev"]["ramp"] = "materials/a/base.vmat"
    with pytest.raises(ValueError):
        validate_themes(same_role)

    ground_missing = _valid_payload()
    del ground_missing["themes"]["greybox_dev"]["ground"]
    with pytest.raises(ValueError, match="slot 'ground' must be a list"):
        validate_themes(ground_missing)

    ground_one = _valid_payload()
    ground_one["themes"]["greybox_dev"]["ground"] = ["materials/a/ground_a.vmat"]
    with pytest.raises(ValueError, match="slot 'ground' must be a list"):
        validate_themes(ground_one)

    ground_reuse = _valid_payload()
    ground_reuse["themes"]["greybox_dev"]["ground"] = [
        "materials/a/base.vmat",
        "materials/a/ground_b.vmat",
    ]
    with pytest.raises(ValueError, match="reuses material"):
        validate_themes(ground_reuse)

    ground_twice = _valid_payload()
    ground_twice["themes"]["greybox_dev"]["ground"] = [
        "materials/a/ground_a.vmat",
        "materials/a/ground_a.vmat",
    ]
    with pytest.raises(ValueError, match="reuses material"):
        validate_themes(ground_twice)

    no_default = _valid_payload()
    no_default["default"] = "other"
    with pytest.raises(ValueError, match="default theme"):
        validate_themes(no_default)

    copy_payload = _valid_payload()
    copy_payload["version"] = 2
    with pytest.raises(ValueError, match="version"):
        validate_themes(copy_payload)


# --- materials reaching the document ---------------------------------------


def _mesh_material(mesh: Element) -> str:
    mesh_data = mesh.get("meshData")
    assert isinstance(mesh_data, Element)
    materials = mesh_data.get("materials")
    assert isinstance(materials, list) and len(materials) == 1
    return materials[0]


def _properties(entity: Element) -> Element:
    properties = entity.get("entity_properties")
    assert isinstance(properties, Element)
    return properties


def _sample_trajectory():
    params = TrajectoryParams.for_preset("medium", count=25, seed=1)
    return generate(params)


def test_ground_material_is_reproducible_per_seed() -> None:
    theme = get_theme("hazard_industrial")
    # Reproducible, always one of the theme variants, off the trajectory stream.
    picks = {seed: theme.ground_material(seed) for seed in range(60)}
    assert set(picks.values()) <= set(theme.ground)
    assert len(set(picks.values())) == len(theme.ground)
    assert theme.ground_material(7) == theme.ground_material(7)
    # The choice never touches the geometry: same seed, same meshes, other slab material.
    traj = _sample_trajectory()
    first = trajectory_map(traj, theme.name, seed=0)
    second = trajectory_map(traj, theme.name, seed=next(s for s in picks if picks[s] != picks[0]))
    slab_index = (
        len(traj.platforms)
        + len(traj.ramps)
        + 2 * len(traj.ramp_pairs)
        + 3 * len(traj.chutes)
    )
    slab_a = first.world_meshes()[slab_index]
    slab_b = second.world_meshes()[slab_index]
    assert _mesh_material(slab_a) == picks[0]
    assert _mesh_material(slab_b) != _mesh_material(slab_a)
    assert mesh_world_aabb(slab_a) == mesh_world_aabb(slab_b)


def test_platform_material_alternates_base_and_base_alt() -> None:
    from bhop_gen.layouts.linear import _platform_material

    theme = get_theme("greybox_dev")
    materials = [_platform_material(index, theme, set(), None) for index in range(6)]
    assert materials == [
        theme.base,
        theme.base_alt,
        theme.base,
        theme.base_alt,
        theme.base,
        theme.base_alt,
    ]
    # Checkpoint and finish override the alternation; finish wins on a clash.
    assert _platform_material(1, theme, {1}, None) == theme.checkpoint
    assert _platform_material(2, theme, set(), 2) == theme.finish
    assert _platform_material(1, theme, {1}, 1) == theme.finish
    linear = linear_map(6, theme="greybox_dev")
    assert [_mesh_material(mesh) for mesh in linear.world_meshes()] == materials


def test_linear_map_uses_theme_materials_sky_and_light() -> None:
    theme = get_theme("concrete_facility")
    document = linear_map(7, theme="concrete_facility")
    meshes = document.world_meshes()
    assert len(meshes) == 7
    for index, mesh in enumerate(meshes):
        expected = (
            theme.base_alt
            if index % ALT_PLATFORM_EVERY == ALT_PLATFORM_OFFSET
            else theme.base
        )
        assert _mesh_material(mesh) == expected
    assert theme.base_alt in {_mesh_material(mesh) for mesh in meshes}

    sky = document.entities("env_sky")[0]
    assert _properties(sky).get("skyname") == theme.skyname
    sun = document.entities("light_environment")[0]
    props = _properties(sun)
    assert props.get("color") == "255 255 255"
    assert props.get("brightness") == "0.7"
    assert props.get("skyintensity") == "1.0"


def test_trajectory_map_uses_all_theme_slots() -> None:
    traj = _sample_trajectory()
    assert traj.ascents and any(a.kind == "push" for a in traj.ascents)
    assert traj.ramps
    assert traj.checkpoints
    assert traj.finish_platform is not None
    assert traj.secrets
    theme = get_theme("hazard_industrial")
    document = trajectory_map(traj, theme.name)

    platform_count = len(traj.platforms)
    ramp_count = len(traj.ramps)
    architecture = architecture_boxes(traj)
    base = architecture[0]
    base_top = base.center[2] + base.size[2] / 2.0
    rooms = zone_boxes(traj)
    supports = room_supports(traj)
    decor = decor_pieces(traj, base_top)
    skyline = skyline_boxes(traj, base, 0)
    pads = push_pad_boxes(traj)
    assert len(pads) == sum(
        1 for ascent in traj.ascents if ascent.kind == "push" and ascent.shaft_aabb
    )
    meshes = document.world_meshes()
    assert len(meshes) == (
        platform_count
        + ramp_count
        + 2 * len(traj.ramp_pairs)
        + 3 * len(traj.chutes)
        + len(architecture)
        + len(rooms)
        + len(supports)
        + len(decor)
        + len(skyline)
        + len(pads)
    )

    checkpoints = set(traj.checkpoints)
    for index in range(platform_count):
        material = _mesh_material(meshes[index])
        if index == traj.finish_platform:
            assert material == theme.finish
        elif index in checkpoints:
            assert material == theme.checkpoint
        elif index % ALT_PLATFORM_EVERY == ALT_PLATFORM_OFFSET:
            assert material == theme.base_alt
        else:
            assert material == theme.base
        if index not in checkpoints and index != traj.finish_platform:
            continue

    offset = platform_count
    for mesh in meshes[offset : offset + ramp_count]:
        assert _mesh_material(mesh) == theme.ramp
    offset += ramp_count
    # Pair wedges and chute meshes are emitted before the architecture.
    offset += 2 * len(traj.ramp_pairs) + 3 * len(traj.chutes)
    # The base slab is architecture[0] and takes the per-seed ground variant.
    assert _mesh_material(meshes[offset]) == theme.ground_material(0)
    for mesh in meshes[offset + 1 : offset + len(architecture)]:
        assert _mesh_material(mesh) == theme.base_alt
    offset += len(architecture)
    for mesh in meshes[offset : offset + len(rooms)]:
        assert _mesh_material(mesh) == theme.room
    offset += len(rooms)
    for mesh in meshes[offset : offset + len(supports)]:
        assert _mesh_material(mesh) == theme.room
    offset += len(supports)
    role_materials = {
        "structure": theme.base_alt,
        "glow": theme.glow,
        "glow_accent": theme.glow_accent,
        "glow_beam": theme.glow_beam,
    }
    for mesh, piece in zip(meshes[offset : offset + len(decor)], decor):
        assert _mesh_material(mesh) == role_materials[piece.role]
    offset += len(decor)
    for mesh, (_, variant) in zip(meshes[offset : offset + len(skyline)], skyline):
        assert _mesh_material(mesh) == theme.skyline[variant]
    offset += len(skyline)
    for mesh in meshes[offset : offset + len(pads)]:
        assert _mesh_material(mesh) == theme.push

    # Plain base is used too (alternation is a subset, not every platform).
    ordinary = [
        _mesh_material(meshes[i])
        for i in range(platform_count)
        if i not in checkpoints and i != traj.finish_platform
    ]
    assert theme.base in ordinary

    # Triggers keep the trigger material.
    trigger = document.entities("trigger_teleport")[0]
    children = trigger.get("children")
    assert isinstance(children, list) and len(children) == 1
    assert _mesh_material(children[0]) == "materials/tools/toolstrigger.vmat"

    # Sky and day light carry the theme values.
    sky = document.entities("env_sky")[0]
    assert _properties(sky).get("skyname") == theme.skyname
    sun = document.entities("light_environment")[0]
    props = _properties(sun)
    assert props.get("color") == theme.light.color
    assert props.get("brightness") == theme.light.brightness
    assert props.get("skyintensity") == theme.light.skyintensity

    text = document.dump()
    validate(text)
    assert theme.skyname in text


def test_every_theme_can_be_built_and_referenced() -> None:
    traj = _sample_trajectory()
    for name in sorted(load_themes()):
        document = trajectory_map(traj, name)
        text = document.dump()
        validate(text)
        prefix_text = text.split("CMapRootElement", 1)[0]
        for slot, material in get_theme(name).slots.items():
            assert material in prefix_text, (name, slot)


# --- push pads --------------------------------------------------------------


def test_push_pads_sit_on_entry_platform_under_shaft() -> None:
    traj = _sample_trajectory()
    pads = push_pad_boxes(traj)
    push_ascents = [
        ascent
        for ascent in traj.ascents
        if ascent.kind == "push" and ascent.shaft_aabb is not None
    ]
    assert len(pads) == len(push_ascents) > 0
    for pad, ascent in zip(pads, push_ascents):
        shaft = ascent.shaft_aabb
        segment = traj.segments[ascent.receiving_segment]
        entry = traj.platforms[segment.start]
        assert pad.size[2] == PUSH_PAD_THICKNESS
        assert pad.size[0] == shaft.size[0] + 2 * PUSH_PAD_MARGIN
        assert pad.size[1] == shaft.size[1] + 2 * PUSH_PAD_MARGIN
        assert pad.center[0] == pytest.approx(shaft.center[0], abs=1e-9)
        assert pad.center[1] == pytest.approx(shaft.center[1], abs=1e-9)
        # Bottom sits on the entry platform top.
        bottom = pad.center[2] - pad.size[2] / 2
        assert bottom == pytest.approx(entry.center[2], abs=1e-9)

    # The pad brushes in the document match the planned boxes.
    document = trajectory_map(traj)
    meshes = document.world_meshes()
    pad_meshes = meshes[-len(pads) :]
    for mesh, pad in zip(pad_meshes, pads):
        low, high = mesh_world_aabb(mesh)
        assert low == pytest.approx(
            tuple(pad.center[i] - pad.size[i] / 2 for i in range(3)), abs=1e-9
        )
        assert high == pytest.approx(
            tuple(pad.center[i] + pad.size[i] / 2 for i in range(3)), abs=1e-9
        )


# --- CLI --------------------------------------------------------------------


def test_cli_theme_argument_and_print(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "themed.vmap"
    assert main(
        [
            "gen",
            "--name",
            "themed_t",
            "--theme",
            "concrete_facility",
            "--out",
            str(out),
        ]
    ) == 0
    assert "theme: concrete_facility" in capsys.readouterr().out
    theme = get_theme("concrete_facility")
    text = out.read_text(encoding="utf-8")
    assert theme.skyname in text
    for slot in ("base", "ramp", "checkpoint", "finish", "room"):
        assert getattr(theme, slot) in text

    out_random = tmp_path / "random.vmap"
    seed = 7
    assert main(
        [
            "gen",
            "--name",
            "random_t",
            "--seed",
            str(seed),
            "--theme",
            "random",
            "--out",
            str(out_random),
        ]
    ) == 0
    chosen = resolve_theme("random", seed)
    assert f"theme: {chosen.name}" in capsys.readouterr().out
    assert main(
        ["gen", "--name", "bad_t", "--theme", "nope", "--out", str(tmp_path / "x.vmap")]
    ) == 1

    default_doc = build_document(5, 0, 0)
    assert _mesh_material(default_doc.world_meshes()[0]) == get_theme(DEFAULT_THEME).base


# --- assets exist in pak01_dir.vpk (skipped when CS2 is not installed) ------


@lru_cache(maxsize=1)
def _pak01_entries() -> set[str]:
    vpk = cs2_root() / "game" / "csgo" / "pak01_dir.vpk"
    if not vpk.is_file():
        pytest.skip(f"pak01_dir.vpk not found under {cs2_root()}")
    return read_vpk_tree(vpk)


@lru_cache(maxsize=1)
def _core_pak01_entries() -> set[str]:
    vpk = cs2_root() / "game" / "core" / "pak01_dir.vpk"
    if not vpk.is_file():
        pytest.skip(f"core pak01_dir.vpk not found under {cs2_root()}")
    return read_vpk_tree(vpk)


def test_every_theme_material_and_sky_exists_in_pak01() -> None:
    entries = _pak01_entries()
    core_entries = _core_pak01_entries()
    themes = load_themes()
    for theme in themes.values():
        paths = list(theme.slots.values()) + list(theme.ground) + [theme.skyname]
        for path in paths:
            assert f"{path}_c" in entries, f"{theme.name}: {path} missing from pak01_dir.vpk"
        decor = [theme.glow, theme.glow_accent, theme.glow_beam, *theme.skyline]
        for path in decor:
            # materials/dev lives in game/core or game/csgo depending on the asset.
            archive = (core_entries | entries) if path.startswith("materials/dev/") else entries
            assert f"{path}_c" in archive, f"{theme.name}: {path} missing from pak01_dir.vpk"
