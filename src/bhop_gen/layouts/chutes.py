"""Emit each U chute's three inclined brushes (floor, left wall, right wall)."""

from __future__ import annotations

from bhop_gen.geometry.trajectory import Trajectory
from bhop_gen.kv3.schema import MapDocument
from bhop_gen.themes import ThemePreset


def emit_chutes(document: MapDocument, trajectory: Trajectory, preset: ThemePreset) -> None:
    """Add every committed chute's three sheared box brushes in trough order."""
    for _, chute in trajectory.chutes:
        for brush in chute.brushes:
            document.sheared_box(
                brush.center,
                (brush.along, brush.lateral, brush.vertical),
                preset.ramp,
            )
