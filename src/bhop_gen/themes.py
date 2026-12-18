"""Whole-map material/lighting themes (Stage 3.5).

The packaged ``data/themes.json`` lists every theme with its material slots,
sky material and day-light values.  ``resolve_theme`` maps the CLI argument
(``random`` picks one theme deterministically from the map seed).
"""

from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass
from importlib.resources import files
from typing import Any, Mapping

THEMES_RESOURCE = "data/themes.json"
DEFAULT_THEME = "hazard_industrial"
RANDOM_THEME = "random"
SLOT_NAMES = ("base", "base_alt", "ramp", "checkpoint", "finish", "push", "room")
MATERIAL_PATTERN = re.compile(r"^materials/[^\s\\]+\.vmat$")

# --- time of day (Stage 3.4) ------------------------------------------------
TIME_DAY = "day"
TIME_NIGHT = "night"
TIME_NAMES = (TIME_DAY, TIME_NIGHT)
DEFAULT_TIME = TIME_DAY
NIGHT_SKY_TARGETNAME = "bh_sky"


@dataclass(frozen=True)
class LightPreset:
    """Day-light values patched onto the map's ``light_environment``."""

    color: str
    brightness: str
    skyintensity: str


@dataclass(frozen=True)
class ThemePreset:
    """One complete map theme: material slots, sky and day light."""

    name: str
    label: str
    base: str
    base_alt: str
    ramp: str
    checkpoint: str
    finish: str
    push: str
    room: str
    skyname: str
    light: LightPreset

    @property
    def slots(self) -> dict[str, str]:
        """Mapping of the seven material slot names to their vmat paths."""
        return {name: getattr(self, name) for name in SLOT_NAMES}


def _require_string(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{where} must be a non-empty string, got {value!r}")
    return value


def _validate_material(value: Any, where: str) -> str:
    text = _require_string(value, where)
    if not MATERIAL_PATTERN.match(text):
        raise ValueError(
            f"{where} must match {MATERIAL_PATTERN.pattern} (forward slashes, no spaces), got {text!r}"
        )
    return text


def _parse_theme(name: Any, raw: Any) -> ThemePreset:
    if not isinstance(name, str) or not name:
        raise ValueError(f"theme name must be a non-empty string, got {name!r}")
    if not isinstance(raw, Mapping):
        raise ValueError(f"theme {name!r} must be an object")
    where = f"theme {name!r}"
    slots: dict[str, str] = {}
    for slot in SLOT_NAMES:
        if slot not in raw:
            raise ValueError(f"{where} is missing slot {slot!r}")
        slots[slot] = _validate_material(raw[slot], f"{where} slot {slot!r}")

    seen: dict[str, str] = {}
    for slot, path in slots.items():
        if path in seen:
            raise ValueError(
                f"{where} reuses material {path!r} in slots {seen[path]!r} and {slot!r}"
            )
        seen[path] = slot
    if slots["base"] == slots["ramp"] or slots["base"] == slots["finish"] or slots["ramp"] == slots["finish"]:
        raise ValueError(f"{where} must use distinct base, ramp and finish materials")

    sky = raw.get("sky")
    if not isinstance(sky, Mapping) or "skyname" not in sky:
        raise ValueError(f"{where} must define sky.skyname")
    skyname = _validate_material(sky["skyname"], f"{where} sky.skyname")

    light = raw.get("light")
    if not isinstance(light, Mapping):
        raise ValueError(f"{where} must define a light object")
    color = _require_string(light.get("color"), f"{where} light.color")
    brightness = _require_string(light.get("brightness"), f"{where} light.brightness")
    skyintensity = _require_string(light.get("skyintensity"), f"{where} light.skyintensity")

    return ThemePreset(
        name=name,
        label=_require_string(raw.get("label"), f"{where} label"),
        skyname=skyname,
        light=LightPreset(color=color, brightness=brightness, skyintensity=skyintensity),
        **slots,
    )


def validate_themes(payload: Any) -> dict[str, ThemePreset]:
    """Validate a decoded ``themes.json`` payload and build the theme table."""
    if not isinstance(payload, Mapping):
        raise ValueError("themes payload must be an object")
    version = payload.get("version")
    if version != 1:
        raise ValueError(f"unsupported themes version {version!r} (expected 1)")
    raw_themes = payload.get("themes")
    if not isinstance(raw_themes, Mapping) or not raw_themes:
        raise ValueError("themes payload must contain a non-empty 'themes' object")
    themes = {name: _parse_theme(name, raw) for name, raw in raw_themes.items()}
    default = payload.get("default")
    if not isinstance(default, str) or default not in themes:
        raise ValueError(f"default theme {default!r} is not defined in themes")
    return themes


def load_themes() -> dict[str, ThemePreset]:
    """Read and validate the packaged ``data/themes.json``."""
    text = (files("bhop_gen") / THEMES_RESOURCE).read_text(encoding="utf-8")
    return validate_themes(json.loads(text))


def get_theme(name: str) -> ThemePreset:
    """Theme by name; raises ``ValueError`` with the available names."""
    themes = load_themes()
    try:
        return themes[name]
    except KeyError:
        available = ", ".join(sorted(themes))
        raise ValueError(f"unknown theme {name!r}; available: {available}") from None


def resolve_theme(arg: str | None, seed: int) -> ThemePreset:
    """Resolve a CLI theme argument; ``None`` uses the default theme.

    ``"random"`` picks one theme from the available names with
    ``random.Random(seed)`` so the choice is deterministic per map seed.
    """
    name = DEFAULT_THEME if arg is None else arg
    if name == RANDOM_THEME:
        names = sorted(load_themes())
        name = random.Random(seed).choice(names)
    return get_theme(name)


@dataclass(frozen=True)
class TimePreset:
    """Sky/light overrides for a time of day, layered on top of a theme.

    ``None`` fields keep the template/theme value (day keeps the theme skyname
    and theme light values).  Night overrides the ``env_sky`` material,
    targetname, tint_color and brightnessscale plus the ``light_environment``
    color, brightness, skycolor, skyintensity, skytexture (referencing the
    ``env_sky`` targetname) and skytexturescale.  Values are entity_properties
    strings exactly as they appear in a Hammer ``.vmap``.
    """

    name: str
    label: str
    skyname: str | None = None
    sky_targetname: str | None = None
    tint_color: str | None = None
    brightnessscale: str | None = None
    color: str | None = None
    brightness: str | None = None
    skycolor: str | None = None
    skyintensity: str | None = None
    skytexturescale: str | None = None


#: Named time-of-day presets.  Night is a first pass to be tuned in game:
#: ``skyname`` is verified to exist in pak01_dir.vpk; readability comes from
#: the cold sky ambient (skycolor/skyintensity) plus the theme materials.
TIME_PRESETS: dict[str, TimePreset] = {
    TIME_DAY: TimePreset(name=TIME_DAY, label="Day"),
    TIME_NIGHT: TimePreset(
        name=TIME_NIGHT,
        label="Night",
        skyname="materials/skybox/sky_rain_night_01.vmat",
        sky_targetname=NIGHT_SKY_TARGETNAME,
        tint_color="255 255 255 255",
        brightnessscale=".25",
        color="170 195 255",
        brightness="0.6",
        skycolor="110 130 170",
        skyintensity="0.8",
        skytexturescale="1.0",
    ),
}


def get_time(name: str) -> TimePreset:
    """Time-of-day preset by name; raises ``ValueError`` for unknown values."""
    try:
        return TIME_PRESETS[name]
    except KeyError:
        raise ValueError(f"time must be one of {TIME_NAMES}, got {name!r}") from None
