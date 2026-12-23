"""Emit the two V-chute wedges (left then right) into the map document."""

from __future__ import annotations

from bhop_gen.geometry.trajectory import Trajectory
from bhop_gen.kv3.schema import MapDocument
from bhop_gen.themes import ThemePreset


def emit_chutes(document: MapDocument, trajectory: Trajectory, preset: ThemePreset) -> None:
    """Add every committed chute's two wedges (``side=-1`` and ``side=+1``)."""
    for _, chute in trajectory.chutes:
        for wedge in chute.ramps:
            document.ramp(wedge, preset.ramp)
