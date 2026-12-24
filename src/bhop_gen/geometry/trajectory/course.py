"""Mutable state of one chain attempt (the restart loop scope)."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Tuple

from ..aabb import Aabb, Vec3
from ..ballistics import PushSolution
from .model import Platform, Segment
from .params import TrajectoryParams


@dataclass
class _Course:
    """Mutable state of one chain attempt (the restart loop scope)."""

    params: TrajectoryParams
    rng: random.Random
    specs: list
    kinds: list
    checkpoints: Tuple[int, ...]
    size: Vec3
    landing_size: Vec3
    chute_segments: frozenset[int] = frozenset()
    chain: list[Platform] = field(default_factory=list)
    headings: list[float] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)
    ramps: list[tuple[int, object]] = field(default_factory=list)
    pairs: list[tuple[int, object]] = field(default_factory=list)
    chutes: list[tuple[int, object]] = field(default_factory=list)
    ramp_entries: list[tuple[int, object, int]] = field(default_factory=list)
    platform_tiers: list[int] = field(default_factory=list)
    shafts: list[tuple[int, Aabb]] = field(default_factory=list)
    shaft_prisms: list[tuple[int, Aabb]] = field(default_factory=list)
    push_arcs: list[tuple[int, PushSolution]] = field(default_factory=list)
    yaw_sign: int = 0
    yaw_run: int = 0

    @property
    def ramp_solids(self) -> list[tuple[int, object]]:
        """Singles, both wedges of every committed pair and every committed chute (clearance solids)."""
        pair_wedges = [
            (index, wedge) for index, pair in self.pairs for wedge in pair.ramps
        ]
        return list(self.ramps) + pair_wedges + list(self.chutes)
