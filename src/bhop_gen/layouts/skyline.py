"""Background skyline: decorative silhouette towers outside the playable map.

Towers stand in a ring around :func:`route_box` (the union of every playable
solid, secret, shaft and the base slab), at least ``SKYLINE_MARGIN`` away in
X/Y and up to ``SKYLINE_RING_WIDTH`` beyond that padding.  Each tower is 1-3
stacked boxes whose top rises ``SKYLINE_HEIGHT_MIN..SKYLINE_HEIGHT_MAX``
above the base slab top and whose bottom rests on the base slab bottom.  The
module is pure geometry: it returns ``(box, material_index)`` pairs and never
emits KV3.
"""

from __future__ import annotations

import random
from typing import Tuple

from bhop_gen.geometry.aabb import Aabb, overlap
from bhop_gen.geometry.mesh import Box
from bhop_gen.geometry.trajectory import Trajectory

#: Minimum X/Y gap between the route box and any tower.
SKYLINE_MARGIN: float = 512.0

#: Placement band width beyond the padded route box (the ring towers fill).
SKYLINE_RING_WIDTH: float = 900.0

#: Tower top range measured above the base slab top.
SKYLINE_HEIGHT_MIN: float = 768.0
SKYLINE_HEIGHT_MAX: float = 2048.0

#: Per-tower footprint side range (X and Y sides drawn independently).
SKYLINE_FOOTPRINT_MIN: float = 128.0
SKYLINE_FOOTPRINT_MAX: float = 384.0

#: Tower count bounds; the padded route perimeter picks the actual count.
SKYLINE_COUNT_MIN: int = 10
SKYLINE_COUNT_MAX: int = 18
SKYLINE_PERIMETER_PER_TOWER: float = 1024.0

#: Minimum X/Y gap between any two towers.
SKYLINE_SPACING: float = 96.0

#: Placement attempts per tower before the tower is skipped.
SKYLINE_ATTEMPTS: int = 96

#: Maximum stacked boxes per tower (a tower has 1..SKYLINE_TIERS_MAX).
SKYLINE_TIERS_MAX: int = 3

#: Taper ratio of an upper box footprint relative to the box below it.
SKYLINE_TAPER_MIN: float = 0.55
SKYLINE_TAPER_MAX: float = 0.85

#: Seed namespace (``Random(f"skyline:{seed}")``) and default material count.
SKYLINE_SEED_NAMESPACE: str = "skyline"
SKYLINE_VARIANT_COUNT: int = 3


def route_box(trajectory: Trajectory, base: Aabb) -> Aabb:
    """Union of the playable geometry: bounds, base, platforms, ramp solids,
    chutes, secrets and non-``None`` ascent shafts."""
    box = trajectory.bounds.union(base)
    for platform in trajectory.platforms:
        box = box.union(platform.aabb)
    for _, solid in trajectory.ramp_solids:
        box = box.union(solid.aabb)
    for _, chute in trajectory.chutes:
        box = box.union(chute.aabb)
    for secret in trajectory.secrets:
        box = box.union(secret.box)
    for ascent in trajectory.ascents:
        if ascent.shaft_aabb is not None:
            box = box.union(ascent.shaft_aabb)
    return box


def _xy_separated(a: Aabb, b: Aabb, gap: float) -> bool:
    """True when ``a`` and ``b`` are at least ``gap`` apart on X or on Y."""
    return (
        a.min[0] >= b.max[0] + gap
        or b.min[0] >= a.max[0] + gap
        or a.min[1] >= b.max[1] + gap
        or b.min[1] >= a.max[1] + gap
    )


def _placement_span(low: float, high: float, size: float) -> Tuple[float, float]:
    """Inclusive origin range keeping a ``size``-long footprint inside ``low..high``."""
    slack = high - low - size
    if slack <= 0.0:
        centered = (low + high - size) / 2.0
        return (centered, centered)
    return (low, low + slack)


def _sample_xy(
    rng: random.Random,
    side: int,
    padded: Tuple[float, float, float, float],
    width: float,
    depth: float,
) -> Tuple[float, float]:
    """Bottom-left XY of a tower on ``side`` (0=+Y, 1=+X, 2=-Y, 3=-X) of ``padded``."""
    low_x, low_y, high_x, high_y = padded
    if side == 0:
        x_low, x_high = _placement_span(low_x, high_x, width)
        return (
            rng.uniform(x_low, x_high),
            high_y + rng.uniform(0.0, max(0.0, SKYLINE_RING_WIDTH - depth)),
        )
    if side == 2:
        x_low, x_high = _placement_span(low_x, high_x, width)
        return (
            rng.uniform(x_low, x_high),
            low_y - depth - rng.uniform(0.0, max(0.0, SKYLINE_RING_WIDTH - depth)),
        )
    y_low, y_high = _placement_span(low_y, high_y, depth)
    if side == 1:
        return (
            high_x + rng.uniform(0.0, max(0.0, SKYLINE_RING_WIDTH - width)),
            rng.uniform(y_low, y_high),
        )
    return (
        low_x - width - rng.uniform(0.0, max(0.0, SKYLINE_RING_WIDTH - width)),
        rng.uniform(y_low, y_high),
    )


def _draw_tower(
    rng: random.Random,
    base_bottom: float,
    base_top: float,
    variant_count: int,
) -> Tuple[Tuple[Box, ...], float, float, int]:
    """One tower shape centred on XY ``(0, 0)`` with absolute Z coordinates.

    Returns ``(boxes bottom-to-top, base width, base depth, material_index)``.
    The height above the slab is squared-uniform so taller towers are rarer.
    """
    width = rng.uniform(SKYLINE_FOOTPRINT_MIN, SKYLINE_FOOTPRINT_MAX)
    depth = rng.uniform(SKYLINE_FOOTPRINT_MIN, SKYLINE_FOOTPRINT_MAX)
    ratio = rng.random()
    height = SKYLINE_HEIGHT_MIN + (SKYLINE_HEIGHT_MAX - SKYLINE_HEIGHT_MIN) * ratio * ratio
    total = base_top + height - base_bottom
    tiers = rng.randint(1, SKYLINE_TIERS_MAX)
    weights = [rng.uniform(0.5, 1.5) for _ in range(tiers)]
    weight_sum = sum(weights)
    material = rng.randrange(variant_count)

    boxes: list[Box] = []
    z_low = base_bottom
    center_x, center_y = 0.0, 0.0
    tier_width, tier_depth = width, depth
    for tier in range(tiers):
        if tier == 0:
            segment_height = total * weights[tier] / weight_sum
        elif tier == tiers - 1:
            segment_height = base_top + height - z_low
        else:
            segment_height = total * weights[tier] / weight_sum
        if tier > 0:
            factor = rng.uniform(SKYLINE_TAPER_MIN, SKYLINE_TAPER_MAX)
            next_width = tier_width * factor
            next_depth = tier_depth * rng.uniform(SKYLINE_TAPER_MIN, SKYLINE_TAPER_MAX)
            center_x += rng.uniform(-0.5, 0.5) * (tier_width - next_width)
            center_y += rng.uniform(-0.5, 0.5) * (tier_depth - next_depth)
            tier_width, tier_depth = next_width, next_depth
        boxes.append(
            Box(
                center=(center_x, center_y, z_low + segment_height / 2.0),
                size=(tier_width, tier_depth, segment_height),
            )
        )
        z_low += segment_height
    return tuple(boxes), width, depth, material


def skyline_boxes(
    trajectory: Trajectory,
    base: Box | None,
    seed: int,
    variant_count: int = SKYLINE_VARIANT_COUNT,
) -> Tuple[Tuple[Box, int], ...]:
    """Background towers around ``trajectory`` deterministically from ``seed``.

    Returns ``(box, material_index)`` pairs in placement order (towers
    side-interleaved, each tower bottom-to-top).  ``material_index`` is in
    ``range(variant_count)`` (the theme's skyline material tuple) and is shared
    by every box of one tower.  A tower whose footprint cannot be placed after
    ``SKYLINE_ATTEMPTS`` tries on its side is skipped, so the count may fall
    below ``SKYLINE_COUNT_MIN`` only when the geometry leaves no room.
    Returns ``()`` for ``base is None``.
    """
    if base is None:
        return ()
    if variant_count <= 0:
        raise ValueError("variant_count must be positive")
    rng = random.Random(f"{SKYLINE_SEED_NAMESPACE}:{seed}")
    route = route_box(trajectory, Aabb.from_box(base))
    padded = (
        route.min[0] - SKYLINE_MARGIN,
        route.min[1] - SKYLINE_MARGIN,
        route.max[0] + SKYLINE_MARGIN,
        route.max[1] + SKYLINE_MARGIN,
    )
    base_bottom = base.center[2] - base.size[2] / 2.0
    base_top = base.center[2] + base.size[2] / 2.0
    padded_box = Aabb(
        (padded[0], padded[1], base_bottom), (padded[2], padded[3], base_top)
    )
    perimeter = 2.0 * ((padded[2] - padded[0]) + (padded[3] - padded[1]))
    count = round(perimeter / SKYLINE_PERIMETER_PER_TOWER)
    count = max(SKYLINE_COUNT_MIN, min(SKYLINE_COUNT_MAX, count))

    placed: list[Aabb] = []
    result: list[Tuple[Box, int]] = []
    start_side = rng.randrange(4)
    for index in range(count):
        side = (start_side + index) % 4
        boxes, width, depth, material = _draw_tower(rng, base_bottom, base_top, variant_count)
        for _ in range(SKYLINE_ATTEMPTS):
            origin_x, origin_y = _sample_xy(rng, side, padded, width, depth)
            footprint = Aabb(
                (origin_x, origin_y, base_bottom),
                (origin_x + width, origin_y + depth, base_top),
            )
            if overlap(footprint, padded_box):
                continue
            if any(not _xy_separated(footprint, other, SKYLINE_SPACING) for other in placed):
                continue
            placed.append(footprint)
            shift_x = origin_x + width / 2.0
            shift_y = origin_y + depth / 2.0
            result.extend(
                (
                    Box(
                        center=(box.center[0] + shift_x, box.center[1] + shift_y, box.center[2]),
                        size=box.size,
                    ),
                    material,
                )
                for box in boxes
            )
            break
    return tuple(result)
