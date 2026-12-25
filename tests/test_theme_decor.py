"""Theme decor slots: glow lamps and skyline tower materials."""

from __future__ import annotations

import copy

import pytest

from bhop_gen.themes import GROUND_MAX, GROUND_MIN, SLOT_NAMES, load_themes, validate_themes

EXPECTED_DECOR = {
    "greybox_dev": {
        "glow": "materials/dev/primary_white_emissive.vmat",
        "glow_accent": "materials/de_nuke/hr_nuke/officelight_emitter_001_orange.vmat",
        "glow_beam": "materials/de_nuke/hr_nuke/officelight_emitter_001_bright.vmat",
        "skyline": (
            "materials/dev/csgo_grey.vmat",
            "materials/tools/toolsgrey.vmat",
        ),
    },
    "flat_plastic_lab": {
        "glow": "materials/de_nuke/hr_nuke/officelight_emitter_001_white.vmat",
        "glow_accent": "materials/de_nuke/hr_nuke/officelight_emitter_001_strip.vmat",
        "glow_beam": "materials/de_nuke/hr_nuke/officelight_emitter_001_bright.vmat",
        "skyline": (
            "materials/de_overpass/misc/gray_50.vmat",
            "materials/plaster/plasterceiling_int_01.vmat",
            "materials/cs_italy/black.vmat",
        ),
    },
    "concrete_facility": {
        "glow": "materials/de_nuke/hr_nuke/officelight_emitter_001_white.vmat",
        "glow_accent": "materials/de_nuke/hr_nuke/officelight_emitter_001_blue.vmat",
        "glow_beam": "materials/de_nuke/hr_nuke/officelight_emitter_001_bright.vmat",
        "skyline": (
            "materials/concrete/hr_c/hr_concrete_wall_painted_001_green.vmat",
            "materials/concrete/hr_c/hr_concrete_floor_001.vmat",
            "materials/concrete/hr_c/hr_concrete_polished_001.vmat",
        ),
    },
    "hazard_industrial": {
        "glow": "materials/de_nuke/hr_nuke/officelight_emitter_001_white.vmat",
        "glow_accent": "materials/de_nuke/hr_nuke/officelight_emitter_001_orange.vmat",
        "glow_beam": "materials/de_nuke/hr_nuke/officelight_emitter_001_bright.vmat",
        "skyline": (
            "materials/concrete/hr_c/hr_concrete_wall_001.vmat",
            "materials/metal/hr_metal/hr_metal_corrugated_001.vmat",
            "materials/concrete/hr_c/hr_concrete_polished_001.vmat",
        ),
    },
}


def test_packaged_themes_decor_values() -> None:
    themes = load_themes()
    assert set(themes) == set(EXPECTED_DECOR)
    for name, expected in EXPECTED_DECOR.items():
        theme = themes[name]
        assert theme.glow == expected["glow"]
        assert theme.glow_accent == expected["glow_accent"]
        assert theme.glow_beam == expected["glow_beam"]
        assert theme.skyline == expected["skyline"]
        # Glow slots are pairwise distinct, skyline entries distinct, non-empty.
        assert len({theme.glow, theme.glow_accent, theme.glow_beam}) == 3
        assert theme.skyline and len(set(theme.skyline)) == len(theme.skyline)
        assert GROUND_MIN <= len(theme.ground) <= GROUND_MAX
        assert len(set(theme.slots.values())) == len(SLOT_NAMES)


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


def _raw(payload: dict) -> dict:
    return payload["themes"]["greybox_dev"]


def test_glow_may_repeat_scalar_slots_and_skyline_may_repeat_others() -> None:
    payload = _valid_payload()
    raw = _raw(payload)
    raw["glow"] = raw["base"]
    raw["glow_accent"] = raw["room"]
    raw["skyline"] = [raw["push"], raw["ground"][0]]
    themes = validate_themes(payload)
    assert themes["greybox_dev"].glow == "materials/a/base.vmat"
    assert themes["greybox_dev"].skyline == ("materials/a/push.vmat", "materials/a/ground_a.vmat")


def test_missing_decor_keys_rejected() -> None:
    for key in ("glow", "glow_accent", "glow_beam", "skyline"):
        payload = _valid_payload()
        del _raw(payload)[key]
        with pytest.raises(ValueError, match=f"theme 'greybox_dev'.*{key}"):
            validate_themes(payload)


def test_bad_decor_material_patterns_rejected() -> None:
    for key in ("glow", "glow_accent", "glow_beam"):
        payload = _valid_payload()
        _raw(payload)[key] = "materials/a/bad path.vmat"
        with pytest.raises(ValueError, match=f"slot {key!r} must match"):
            validate_themes(payload)

    bad_skyline = _valid_payload()
    _raw(bad_skyline)["skyline"] = ["materials\\a\\skyline.vmat"]
    with pytest.raises(ValueError, match="skyline.*must match"):
        validate_themes(bad_skyline)


def test_duplicate_glow_slots_rejected() -> None:
    pairs = (
        ("glow", "glow_accent"),
        ("glow", "glow_beam"),
        ("glow_accent", "glow_beam"),
    )
    for first, second in pairs:
        payload = _valid_payload()
        _raw(payload)[second] = _raw(payload)[first]
        with pytest.raises(ValueError, match="reuses material"):
            validate_themes(payload)


def test_duplicate_or_empty_skyline_rejected() -> None:
    duplicate = _valid_payload()
    _raw(duplicate)["skyline"] = ["materials/a/skyline_a.vmat", "materials/a/skyline_a.vmat"]
    with pytest.raises(ValueError, match="reuses material.*skyline"):
        validate_themes(duplicate)

    empty = _valid_payload()
    _raw(empty)["skyline"] = []
    with pytest.raises(ValueError, match="slot 'skyline' must be a non-empty list"):
        validate_themes(empty)

    not_list = _valid_payload()
    _raw(not_list)["skyline"] = "materials/a/skyline_a.vmat"
    with pytest.raises(ValueError, match="slot 'skyline' must be a non-empty list"):
        validate_themes(not_list)


def test_ground_rules_unchanged_with_decor() -> None:
    payload = copy.deepcopy(_valid_payload())
    _raw(payload)["ground"] = ["materials/a/base.vmat", "materials/a/ground_b.vmat"]
    with pytest.raises(ValueError, match="reuses material"):
        validate_themes(payload)
