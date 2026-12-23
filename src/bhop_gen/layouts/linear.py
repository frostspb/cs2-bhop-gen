"""The simplest layout: ``count`` platforms in a row, plus the theme helpers
(role material per platform, sun/sky for a time preset) every layout shares.
"""

from __future__ import annotations

from typing import Tuple

from bhop_gen.geometry.mesh import Box
from bhop_gen.kv3.schema import MapDocument
from bhop_gen.themes import (
    DEFAULT_THEME,
    DEFAULT_TIME,
    ThemePreset,
    TimePreset,
    get_theme,
    get_time,
)

from .geom import DESTINATION_HEIGHT
from .teleports import TELEPORT_HIGH_Z, TELEPORT_LOW_Z, TELEPORT_MARGIN

SPAWN_HEIGHT: float = 0.4147644043  # player origin above the platform top

#: Every Nth ordinary platform uses the theme's ``base_alt`` material so the
#: base look alternates base / base_alt instead of being uniform (seed-stable,
#: purely a function of the index).  Platform 0 (start) stays ``base``:
#: ordinary platforms are base at even indices, base_alt at odd indices.
ALT_PLATFORM_EVERY: int = 2


ALT_PLATFORM_OFFSET: int = 1


def _coerce_theme(theme: ThemePreset | str | None) -> ThemePreset:
    if isinstance(theme, ThemePreset):
        return theme
    if theme is None:
        return get_theme(DEFAULT_THEME)
    return get_theme(theme)


def _platform_material(
    index: int,
    theme: ThemePreset,
    checkpoints: set[int],
    finish_platform: int | None,
) -> str:
    """Role material for trajectory platform ``index`` (finish > checkpoint > base)."""
    if finish_platform is not None and index == finish_platform:
        return theme.finish
    if index in checkpoints:
        return theme.checkpoint
    if index % ALT_PLATFORM_EVERY == ALT_PLATFORM_OFFSET:
        return theme.base_alt
    return theme.base


def _coerce_time(time: TimePreset | str) -> TimePreset:
    if isinstance(time, TimePreset):
        return time
    return get_time(time)


def _apply_light(
    document: MapDocument,
    theme: ThemePreset,
    sun_origin: Tuple[float, float, float],
    sky_origin: Tuple[float, float, float],
    time: TimePreset | str = DEFAULT_TIME,
) -> None:
    """Sun and sky entities for ``time`` (day = theme values, night = preset overrides)."""
    preset = _coerce_time(time)
    document.sun(
        sun_origin,
        "45 45 0",
        color=preset.color if preset.color is not None else theme.light.color,
        brightness=preset.brightness if preset.brightness is not None else theme.light.brightness,
        skyintensity=(
            preset.skyintensity if preset.skyintensity is not None else theme.light.skyintensity
        ),
        skycolor=preset.skycolor,
        skytexture=preset.sky_targetname,
        skytexturescale=preset.skytexturescale,
    )
    document.sky(
        sky_origin,
        preset.skyname if preset.skyname is not None else theme.skyname,
        targetname=preset.sky_targetname,
        tint_color=preset.tint_color,
        brightnessscale=preset.brightnessscale,
    )


def linear_map(
    count: int = 5,
    size: tuple[float, float, float] = (512, 512, 64),
    gap: float = 128.0,
    theme: ThemePreset | str | None = None,
    time: TimePreset | str = DEFAULT_TIME,
    cvars: bool = True,
) -> MapDocument:
    """``count`` platforms in a row along +X, tops at Z = 0, with a fell-off teleport.

    Platform ``i`` is centred at ``(i * (size_x + gap), 0, -size_z / 2)`` so that
    every top surface sits on the Z = 0 plane; the single ``trigger_teleport``
    spans the whole XY footprint (plus a margin) below the platforms.
    """
    if count < 1:
        raise ValueError(f"count must be at least 1, got {count!r}")
    size_x, size_y, size_z = (float(value) for value in size)
    if size_x <= 0 or size_y <= 0 or size_z <= 0:
        raise ValueError(f"size must be positive, got {size!r}")

    preset = _coerce_theme(theme)
    document = MapDocument.from_template()
    document.clear_world()

    stride = size_x + float(gap)
    for index in range(count):
        material = (
            preset.base_alt
            if index % ALT_PLATFORM_EVERY == ALT_PLATFORM_OFFSET
            else preset.base
        )
        document.platform(
            Box(
                center=(index * stride, 0.0, -size_z / 2),
                size=(size_x, size_y, size_z),
            ),
            material,
        )

    document.spawn_point((0.0, 0.0, SPAWN_HEIGHT))
    _apply_light(
        document,
        preset,
        (0.0, 0.0, 256.0),
        (0.0, 4096.0, 0.0),
        time,
    )
    document.teleport_destination((0.0, 0.0, DESTINATION_HEIGHT), "tp_startB")

    low_x = -size_x / 2 - TELEPORT_MARGIN
    high_x = (count - 1) * stride + size_x / 2 + TELEPORT_MARGIN
    low_y = -size_y / 2 - TELEPORT_MARGIN
    high_y = size_y / 2 + TELEPORT_MARGIN
    document.trigger_teleport(
        Box(
            center=((low_x + high_x) / 2, (low_y + high_y) / 2, (TELEPORT_LOW_Z + TELEPORT_HIGH_Z) / 2),
            size=(high_x - low_x, high_y - low_y, TELEPORT_HIGH_Z - TELEPORT_LOW_Z),
        ),
        "tp_startB",
    )
    if cvars:
        document.multiplayer_cvars()
    return document
