"""Emit decorative solids and the background skyline into a map document.

Decor pieces (:mod:`bhop_gen.layouts.decor`) take their material from the
theme role of each piece; skyline towers (:mod:`bhop_gen.layouts.skyline`)
take the theme's skyline material at the tower's variant index.
"""

from __future__ import annotations

from bhop_gen.geometry.mesh import Box
from bhop_gen.geometry.trajectory import Trajectory
from bhop_gen.kv3.schema import MapDocument
from bhop_gen.themes import ThemePreset

from .decor import (
    DECOR_GLOW,
    DECOR_GLOW_ACCENT,
    DECOR_GLOW_BEAM,
    DECOR_STRUCTURE,
    decor_pieces,
)
from .skyline import skyline_boxes


def _decor_material(role: str, preset: ThemePreset) -> str:
    """Theme material for one decor role."""
    materials = {
        DECOR_STRUCTURE: preset.base_alt,
        DECOR_GLOW: preset.glow,
        DECOR_GLOW_ACCENT: preset.glow_accent,
        DECOR_GLOW_BEAM: preset.glow_beam,
    }
    try:
        return materials[role]
    except KeyError:
        raise ValueError(f"unknown decor role {role!r}") from None


def emit_decor(
    document: MapDocument, trajectory: Trajectory, preset: ThemePreset, base_top: float
) -> None:
    """Add every decor piece as a platform brush with its role's material."""
    for piece in decor_pieces(trajectory, base_top):
        document.platform(piece.box, _decor_material(piece.role, preset))


def emit_skyline(
    document: MapDocument,
    trajectory: Trajectory,
    base: Box | None,
    seed: int,
    preset: ThemePreset,
) -> None:
    """Add every skyline tower box with its tower's theme skyline material."""
    if base is None:
        return

    for box, variant in skyline_boxes(trajectory, base, seed, len(preset.skyline)):
        document.platform(box, preset.skyline[variant])
