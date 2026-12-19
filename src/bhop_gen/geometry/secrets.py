"""Hidden side platforms ("secrets") placed off the main bhop path.

A secret is a small platform tucked to the side of a mid-run platform, one
hard-but-reachable lateral hop away, carrying a ``trigger_teleport`` volume
that warps the player into a secret room (built by :mod:`bhop_gen.layouts`).
Secrets are planned *after* the main chain is generated, so they consume the
seeded RNG only past the point the golden waves-off trajectory hash covers.

Reachability model
------------------
The hop is purely lateral (perpendicular to the source platform's leaving
heading).  The edge-to-edge gap ``g`` is drawn from
``[SECRET_GAP_AIM * upper, upper]`` with
``upper = min(1.4 * gap[1], max_gap_for(drop, gap[1], SECRET_GAP_MARGIN),
reach_limit(v_entry, drop))``: the "hard" 1.4x range, the design slope cap and
the ballistic reach bound, aimed at 0.92-1.0 of that limit so the hop is hard
but provably reachable.  The secret sits ``drop`` units below the source
(``SECRET_DROP``), so it reads as "lower and to the side" rather than an
obvious step on the heading line.

Clearance
---------
A candidate is rejected unless it clears every already-generated solid
(platforms, surf ramps, push shafts), the within-tier ``params.clearance`` and
the cross-tier ``params.clearance_z`` for XY-overlapping items of other tiers.
The per-tier fall teleport slabs, the support columns and the base slab are
built later in :mod:`bhop_gen.layouts` and take the secret boxes as obstacles,
so they are placed around the secrets instead of through them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Tuple

from .aabb import Aabb, Vec2, Vec3, min_clearance, overlap, overlap_mask, separation
from .ballistics import (
    CORRIDOR_SAMPLES,
    JUMP_VZ,
    PLAYER_SIZE,
    SV_GRAVITY,
    flight_time,
)
from .trajectory import (
    GAP_SLOPE_MARGIN,
    max_gap_for,
    ray_exit,
    reach_limit,
    unit_direction,
)

if TYPE_CHECKING:  # trajectory imports this module lazily, so keep it type-only
    from .trajectory import Trajectory

#: Secret platform footprint and height (no support column is built under it).
SECRET_SIZE: Vec3 = (192.0, 192.0, 64.0)

#: ``trigger_teleport`` volume standing on the secret platform top.
SECRET_TRIGGER_SIZE: Vec3 = (128.0, 128.0, 128.0)

#: Vertical drop from the source platform top to the secret platform top.
SECRET_DROP: Tuple[float, float] = (16.0, 64.0)

#: Lateral edge gap as a multiple of the base max flat gap (nominal range).
SECRET_OFFSET_MIN: float = 1.0
SECRET_OFFSET_MAX: float = 1.4

#: Reachability margin, ~10% tighter than the ordinary slope margin.
SECRET_GAP_MARGIN: float = GAP_SLOPE_MARGIN * 0.9

#: The drawn gap aims at this fraction of the reach bound (0.92-1.0 of it).
SECRET_GAP_AIM: float = 0.92

#: Placement attempts per source platform before the secret is skipped.
SECRET_ATTEMPTS: int = 32

_CLEARANCE_EPS: float = 1e-6


@dataclass(frozen=True)
class Secret:
    """One accepted secret platform and its teleport volume.

    ``segment_index`` is the source platform index the secret hangs off (the
    platform whose leaving segment the player jumps from); ``box`` is the
    secret platform AABB; ``trigger_aabb`` is the ``trigger_teleport`` volume on
    its top; ``checkpoint_platform`` is the checkpoint the secret room warps
    back to.
    """

    segment_index: int
    box: Aabb
    trigger_aabb: Aabb
    checkpoint_platform: int


def _support(size: Vec3, direction: Vec2) -> float:
    """Half-extent of a box of ``size`` projected onto ``direction`` (unit vector)."""
    return abs(direction[0]) * size[0] / 2.0 + abs(direction[1]) * size[1] / 2.0


def _xy_overlap(a: Aabb, b: Aabb) -> bool:
    mask = overlap_mask(a, b)
    return mask[0] and mask[1]


def _draw_count(value: int | Tuple[int, int] | None, rng) -> int:
    """Resolve ``secrets_count`` (drawing once from ``rng`` only for a range)."""
    if value is None:
        return 0
    if isinstance(value, int):
        return value
    return rng.randint(int(value[0]), int(value[1]))


def _tier_maps(trajectory: "Trajectory") -> tuple[dict[int, int], dict[int, int]]:
    platform_tier: dict[int, int] = {}
    segment_tier: dict[int, int] = {}
    for tier in trajectory.tiers:
        for index in tier.platforms:
            platform_tier[index] = tier.index
        for index in tier.segments:
            segment_tier[index] = tier.index
    return platform_tier, segment_tier


def _cross_tier_clear(
    trajectory: "Trajectory",
    source_tier: int,
    platform_tier: dict[int, int],
    segment_tier: dict[int, int],
    candidate: Aabb,
) -> bool:
    """Reject ``candidate`` overlapping in XY with another tier closer than ``clearance_z``."""
    clearance_z = trajectory.params.clearance_z
    for platform in trajectory.platforms:
        if platform_tier.get(platform.index) == source_tier:
            continue
        if not _xy_overlap(candidate, platform.aabb):
            continue
        if separation(candidate, platform.aabb)[2] < clearance_z + _CLEARANCE_EPS:
            return False
    for segment, ramp in trajectory.ramp_solids:
        if segment_tier.get(segment) == source_tier:
            continue
        if not _xy_overlap(candidate, ramp.aabb):
            continue
        if separation(candidate, ramp.aabb)[2] < clearance_z + _CLEARANCE_EPS:
            return False
    return True


def _secret_ok(
    trajectory: "Trajectory",
    source_index: int,
    box: Aabb,
    trigger: Aabb,
    platform_tier: dict[int, int],
    segment_tier: dict[int, int],
) -> bool:
    params = trajectory.params
    solids = [platform.aabb for platform in trajectory.platforms]
    solids.extend(ramp.aabb for _, ramp in trajectory.ramp_solids)
    solids.extend(
        ascent.shaft_aabb
        for ascent in trajectory.ascents
        if ascent.shaft_aabb is not None
    )
    for solid in solids:
        if overlap(box, solid) or overlap(trigger, solid):
            return False
    for index, platform in enumerate(trajectory.platforms):
        if index == source_index:
            continue
        if min_clearance(box, [platform.aabb]) < params.clearance:
            return False
    for _, ramp in trajectory.ramp_solids:
        if min_clearance(box, [ramp.aabb]) < params.clearance:
            return False
    if trajectory.tiers:
        source_tier = platform_tier.get(source_index, 0)
        if not _cross_tier_clear(trajectory, source_tier, platform_tier, segment_tier, box):
            return False
        if not _cross_tier_clear(trajectory, source_tier, platform_tier, segment_tier, trigger):
            return False
    return True


def _corridor_clear(
    trajectory: "Trajectory",
    source_index: int,
    lateral: Vec2,
    gap: float,
    drop: float,
) -> bool:
    """Sweep the player AABB along the lateral hop; ``True`` when nothing is hit.

    Mirrors the validator's secret-corridor rule: the rider leaves the source
    platform's edge along ``lateral`` and follows the jump parabola down to the
    secret, so a predecessor/ramp/shaft sitting on that line would block it.
    """
    source = trajectory.platforms[source_index]
    distance = ray_exit((source.size[0] / 2.0, source.size[1] / 2.0), lateral)
    takeoff = (
        source.center[0] + lateral[0] * distance,
        source.center[1] + lateral[1] * distance,
        source.center[2],
    )
    t = flight_time(drop)
    if t is None:
        return False
    solids = [
        platform.aabb
        for index, platform in enumerate(trajectory.platforms)
        if index != source_index
    ]
    solids.extend(ramp.aabb for _, ramp in trajectory.ramp_solids)
    solids.extend(
        ascent.shaft_aabb
        for ascent in trajectory.ascents
        if ascent.shaft_aabb is not None
    )
    half = PLAYER_SIZE[0] / 2.0
    for step in range(CORRIDOR_SAMPLES):
        fraction = step / (CORRIDOR_SAMPLES - 1)
        elapsed = t * fraction
        px = takeoff[0] + lateral[0] * gap * fraction
        py = takeoff[1] + lateral[1] * gap * fraction
        pz = takeoff[2] + JUMP_VZ * elapsed - 0.5 * SV_GRAVITY * elapsed * elapsed
        player = Aabb(
            (px - half, py - half, pz),
            (px + half, py + half, pz + PLAYER_SIZE[2]),
        )
        for solid in solids:
            if overlap(player, solid):
                return False
    return True


def _checkpoint_at_or_after(trajectory: "Trajectory", source_index: int) -> int:
    checkpoints = trajectory.checkpoints
    if not checkpoints:
        return 0
    return next((index for index in checkpoints if index >= source_index), checkpoints[-1])


def _try_secret(
    trajectory: "Trajectory",
    source_index: int,
    rng,
    platform_tier: dict[int, int],
    segment_tier: dict[int, int],
) -> Secret | None:
    params = trajectory.params
    source = trajectory.platforms[source_index]
    direction = unit_direction(source.heading)
    perp: Vec2 = (-direction[1], direction[0])
    base = params.gap[1]
    drop = rng.uniform(SECRET_DROP[0], SECRET_DROP[1])
    reach = reach_limit(params.v_entry, drop)
    if reach is None:
        return None
    upper = min(
        SECRET_OFFSET_MAX * base,
        max_gap_for(drop, base, margin=SECRET_GAP_MARGIN),
        reach,
    )
    if upper <= 0.0:
        return None
    for _ in range(SECRET_ATTEMPTS):
        gap = rng.uniform(SECRET_GAP_AIM * upper, upper)
        side = rng.choice((1.0, -1.0))
        lateral: Vec2 = (perp[0] * side, perp[1] * side)
        distance = (
            _support(source.size, lateral)
            + gap
            + _support(SECRET_SIZE, lateral)
        )
        top_z = source.center[2] - drop
        center_x = source.center[0] + lateral[0] * distance
        center_y = source.center[1] + lateral[1] * distance
        box = Aabb.from_center_size(
            (center_x, center_y, top_z - SECRET_SIZE[2] / 2.0), SECRET_SIZE
        )
        trigger = Aabb.from_center_size(
            (center_x, center_y, top_z + SECRET_TRIGGER_SIZE[2] / 2.0),
            SECRET_TRIGGER_SIZE,
        )
        if not _corridor_clear(trajectory, source_index, lateral, gap, drop):
            continue
        if _secret_ok(trajectory, source_index, box, trigger, platform_tier, segment_tier):
            return Secret(
                source_index,
                box,
                trigger,
                _checkpoint_at_or_after(trajectory, source_index),
            )
    return None


def plan_secrets(trajectory: "Trajectory", rng) -> Tuple[Secret, ...]:
    """Plan 0..``secrets_count`` secrets for ``trajectory`` using ``rng``.

    ``params.secrets_count`` is ``None``/``0`` (off), an int, or a ``(low, high)``
    pair drawn once.  Candidate source platforms are the mid-run platforms
    (platform 0 and the finish platform are excluded) that have a checkpoint at
    or after them, so the room back-teleport always lands on a real checkpoint;
    a source that yields no clearance-safe candidate is skipped, so a map may
    carry fewer secrets.  A trajectory without checkpoints gets no secrets.
    """
    params = trajectory.params
    target = _draw_count(params.secrets_count, rng)
    if target <= 0:
        return ()
    platforms = trajectory.platforms
    if len(platforms) < 3 or not trajectory.checkpoints:
        return ()
    platform_tier, segment_tier = _tier_maps(trajectory)
    last_checkpoint = trajectory.checkpoints[-1]
    candidates = [
        index for index in range(1, len(platforms) - 1) if index <= last_checkpoint
    ]
    rng.shuffle(candidates)
    secrets: list[Secret] = []
    for source_index in candidates:
        if len(secrets) >= target:
            break
        secret = _try_secret(trajectory, source_index, rng, platform_tier, segment_tier)
        if secret is not None:
            secrets.append(secret)
    return tuple(secrets)
