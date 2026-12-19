"""Trajectory dataclasses: platforms, segments, ascents, tiers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Tuple

from ..aabb import Aabb, Vec3
from .params import TrajectoryParams

if TYPE_CHECKING:  # ramps / secrets import this package, so the runtime import stays local
    from ..chute import Chute
    from ..ramp_pair import RampPair
    from ..ramps import SurfRamp
    from ..secrets import Secret


@dataclass(frozen=True)
class Platform:
    index: int
    center: Vec3
    size: Vec3
    heading: float
    aabb: Aabb


@dataclass(frozen=True)
class Segment:
    start: int
    end: int
    gap: float
    drop: float
    turn: float
    is_ramp: bool = False
    is_ascent: bool = False
    is_pair: bool = False
    is_chute: bool = False


@dataclass(frozen=True)
class Ascent:
    """One tier-to-tier transition.

    ``entry_segment`` is the first segment of the ascent (for ``push`` it is
    the only one, the entry-to-receiving hop) and ``receiving_segment`` is the
    last segment ending on the receiving platform. ``shaft_aabb`` is the
    reserved vertical trigger-push shaft for ``kind == "push"`` and ``None``
    for the stepped ``"ramp"`` ascent.
    """

    kind: str
    entry_segment: int
    receiving_segment: int
    shaft_aabb: Aabb | None = None


@dataclass(frozen=True)
class Tier:
    """A wave tier: its contiguous segment indices and owned platform indices.

    Platform ownership is disjoint: the first tier includes platform ``0``;
    every tier owns the landing platform of each of its own segments (so the
    receiving platform of tier ``t`` is the start platform of tier ``t + 1``
    but belongs to tier ``t``). ``ascent`` is ``None`` only for a trailing
    partial descent tail that cannot fit a full tier.
    """

    index: int
    segments: Tuple[int, ...]
    platforms: Tuple[int, ...]
    ascent: Ascent | None = None


@dataclass(frozen=True)
class Trajectory:
    params: TrajectoryParams
    platforms: Tuple[Platform, ...]
    segments: Tuple[Segment, ...]
    restarts: int
    bounds: Aabb
    ramps: Tuple[Tuple[int, "SurfRamp"], ...] = ()
    decks: Tuple[Tuple[int, ...], ...] = ()
    tiers: Tuple[Tier, ...] = ()
    checkpoints: Tuple[int, ...] = ()
    spawn_count: int = 1
    secrets: Tuple["Secret", ...] = ()
    finish_platform: int | None = None
    ramp_pairs: Tuple[Tuple[int, "RampPair"], ...] = ()
    chutes: Tuple[Tuple[int, "Chute"], ...] = ()

    @property
    def ascents(self) -> Tuple[Ascent, ...]:
        """All tier ascents in order (tiers without an ascent are skipped)."""
        return tuple(tier.ascent for tier in self.tiers if tier.ascent is not None)

    @property
    def ramp_solids(self) -> Tuple[Tuple[int, "SurfRamp"], ...]:
        """Singles, both wedges of each pair and every committed chute (clearance solids)."""
        pair_wedges = tuple(
            (index, wedge) for index, pair in self.ramp_pairs for wedge in pair.ramps
        )

        return self.ramps + pair_wedges + self.chutes


class TrajectoryError(ValueError):
    """Raised when trajectory generation fails due to too many restarts."""
    pass
