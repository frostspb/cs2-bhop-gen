"""Emit the chute wedges (slab + both curbs) into the map document."""

from __future__ import annotations

from bhop_gen.geometry.trajectory import Trajectory
from bhop_gen.kv3.schema import MapDocument
from bhop_gen.themes import ThemePreset


def emit_chutes(document: MapDocument, trajectory: Trajectory, preset: ThemePreset) -> None:
    """Add every committed chute's wedges (``slab``, ``curb_a``, ``curb_b``)."""
    for _, chute in trajectory.chutes:
        for wedge in chute.ramps:
            document.ramp(wedge, preset.ramp)
