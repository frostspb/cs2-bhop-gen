"""Tests for background skyline towers (``layouts/skyline.py``)."""

from __future__ import annotations

from functools import lru_cache

import pytest

from bhop_gen.cli import build_trajectory
from bhop_gen.geometry.aabb import Aabb
from bhop_gen.geometry.mesh import Box
from bhop_gen.layouts import base_slab
from bhop_gen.layouts.skyline import (
    SKYLINE_ATTEMPTS,
    SKYLINE_COUNT_MAX,
    SKYLINE_COUNT_MIN,
    SKYLINE_FOOTPRINT_MAX,
    SKYLINE_FOOTPRINT_MIN,
    SKYLINE_HEIGHT_MAX,
    SKYLINE_HEIGHT_MIN,
    SKYLINE_MARGIN,
    SKYLINE_RING_WIDTH,
    SKYLINE_SEED_NAMESPACE,
    SKYLINE_SPACING,
    SKYLINE_TAPER_MIN,
    SKYLINE_TIERS_MAX,
    SKYLINE_VARIANT_COUNT,
    route_box,
    skyline_boxes,
)


@lru_cache(maxsize=None)
def _case(preset: str, seed: int, count: int = 24):
    traj = build_trajectory(count=count, seed=seed, preset=preset)
    assert traj is not None
    base = base_slab(traj)
    assert base is not None
    return traj, base


# Minimum size of an upper box after repeated tapering of the minimum footprint.
SKYLINE_TAPER_FLOOR = SKYLINE_TAPER_MIN ** (SKYLINE_TIERS_MAX - 1)


def _xy_overlap(a: Aabb, b: Aabb) -> bool:
    return not (
        a.max[0] <= b.min[0]
        or b.max[0] <= a.min[0]
        or a.max[1] <= b.min[1]
        or b.max[1] <= a.min[1]
    )


def _xy_separated(a: Aabb, b: Aabb, gap: float) -> bool:
    return (
        a.min[0] >= b.max[0] + gap - 1e-9
        or b.min[0] >= a.max[0] + gap - 1e-9
        or a.min[1] >= b.max[1] + gap - 1e-9
        or b.min[1] >= a.max[1] + gap - 1e-9
    )


def _xy_distance(a: Aabb, b: Aabb) -> float:
    return max(
        a.min[0] - b.max[0],
        b.min[0] - a.max[0],
        a.min[1] - b.max[1],
        b.min[1] - a.max[1],
    )


def _towers(pairs) -> list[list[tuple[Box, int]]]:
    """Group emitted boxes into towers by XY-connected components."""
    boxes = [Aabb.from_box(box) for box, _ in pairs]
    parent = list(range(len(pairs)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for i in range(len(pairs)):
        for j in range(i + 1, len(pairs)):
            if _xy_overlap(boxes[i], boxes[j]):
                parent[find(j)] = find(i)
    groups: dict[int, list[tuple[Box, int]]] = {}
    for index, pair in enumerate(pairs):
        groups.setdefault(find(index), []).append(pair)
    return [
        sorted(group, key=lambda item: item[0].center[2] - item[0].size[2] / 2.0)
        for group in groups.values()
    ]


def test_module_constants() -> None:
    assert SKYLINE_MARGIN == 512.0
    assert SKYLINE_HEIGHT_MIN == 768.0
    assert SKYLINE_HEIGHT_MAX == 2048.0
    assert 128.0 <= SKYLINE_FOOTPRINT_MIN < SKYLINE_FOOTPRINT_MAX <= 384.0
    assert 10 <= SKYLINE_COUNT_MIN < SKYLINE_COUNT_MAX <= 18
    assert SKYLINE_SPACING == 96.0
    assert SKYLINE_RING_WIDTH > SKYLINE_FOOTPRINT_MAX
    assert SKYLINE_ATTEMPTS > 0
    assert SKYLINE_TIERS_MAX == 3
    assert SKYLINE_SEED_NAMESPACE == "skyline"
    assert SKYLINE_VARIANT_COUNT == 3


def test_route_box_unions_every_solid() -> None:
    traj, base = _case("medium", 0)
    base_aabb = Aabb.from_box(base)
    route = route_box(traj, base_aabb)
    assert route.contains(traj.bounds)
    assert route.contains(base_aabb)
    for platform in traj.platforms:
        assert route.contains(platform.aabb)
    for _, solid in traj.ramp_solids:
        assert route.contains(solid.aabb)
    for _, chute in traj.chutes:
        assert route.contains(chute.aabb)
    for secret in traj.secrets:
        assert route.contains(secret.box)
    for ascent in traj.ascents:
        if ascent.shaft_aabb is not None:
            assert route.contains(ascent.shaft_aabb)


def test_skyline_none_base_returns_empty() -> None:
    traj, _ = _case("medium", 0)
    assert skyline_boxes(traj, None, 0) == ()


def test_skyline_deterministic() -> None:
    traj, base = _case("medium", 0)
    first = skyline_boxes(traj, base, 7)
    second = skyline_boxes(traj, base, 7)
    assert first == second
    assert isinstance(first, tuple)
    assert all(isinstance(pair, tuple) and len(pair) == 2 for pair in first)
    assert first


def test_skyline_seed_sensitivity() -> None:
    traj, base = _case("medium", 0)
    results = {skyline_boxes(traj, base, seed) for seed in range(5)}
    assert len(results) >= 4


@pytest.mark.parametrize("preset", ("easy", "medium", "hard"))
def test_skyline_outside_padded_route_box(preset: str) -> None:
    traj, base = _case(preset, 0)
    route = route_box(traj, Aabb.from_box(base))
    for seed in range(4):
        pairs = skyline_boxes(traj, base, seed)
        assert pairs
        for box, _ in pairs:
            aabb = Aabb.from_box(box)
            assert _xy_distance(aabb, route) >= SKYLINE_MARGIN - 1e-6


def test_skyline_towers_pairwise_spaced_and_counted() -> None:
    traj, base = _case("medium", 1)
    for seed in range(3):
        pairs = skyline_boxes(traj, base, seed)
        towers = _towers(pairs)
        assert SKYLINE_COUNT_MIN <= len(towers) <= SKYLINE_COUNT_MAX
        footprints = [
            Aabb.from_box(tower[0][0]) for tower in towers
        ]
        for i in range(len(footprints)):
            for j in range(i + 1, len(footprints)):
                assert _xy_separated(footprints[i], footprints[j], SKYLINE_SPACING), (
                    f"seed {seed}: towers {i} and {j} closer than {SKYLINE_SPACING}"
                )


def test_skyline_bottom_and_height_bounds() -> None:
    traj, base = _case("hard", 2)
    slab_bottom = base.center[2] - base.size[2] / 2.0
    slab_top = base.center[2] + base.size[2] / 2.0
    for seed in range(3):
        for box, _ in skyline_boxes(traj, base, seed):
            low = box.center[2] - box.size[2] / 2.0
            high = box.center[2] + box.size[2] / 2.0
            assert low >= slab_bottom - 1e-6
            assert high <= slab_top + SKYLINE_HEIGHT_MAX + 1e-6
        for tower in _towers(skyline_boxes(traj, base, seed)):
            bottom = tower[0][0].center[2] - tower[0][0].size[2] / 2.0
            top = tower[-1][0].center[2] + tower[-1][0].size[2] / 2.0
            assert bottom == pytest.approx(slab_bottom, abs=1e-9)
            assert SKYLINE_HEIGHT_MIN - 1e-6 <= top - slab_top <= SKYLINE_HEIGHT_MAX + 1e-6


def test_skyline_stacked_boxes_supported_and_narrower() -> None:
    traj, base = _case("medium", 3)
    for tower in _towers(skyline_boxes(traj, base, 0)):
        assert 1 <= len(tower) <= SKYLINE_TIERS_MAX
        for lower, upper in zip(tower, tower[1:]):
            low_box, low_mat = lower
            up_box, up_mat = upper
            assert low_mat == up_mat
            lower_top = low_box.center[2] + low_box.size[2] / 2.0
            upper_bottom = up_box.center[2] - up_box.size[2] / 2.0
            assert upper_bottom == pytest.approx(lower_top, abs=1e-9)
            assert up_box.size[0] < low_box.size[0]
            assert up_box.size[1] < low_box.size[1]
            lower_aabb = Aabb.from_box(low_box)
            upper_aabb = Aabb.from_box(up_box)
            assert lower_aabb.min[0] <= upper_aabb.min[0] + 1e-9
            assert lower_aabb.max[0] >= upper_aabb.max[0] - 1e-9
            assert lower_aabb.min[1] <= upper_aabb.min[1] + 1e-9
            assert lower_aabb.max[1] >= upper_aabb.max[1] - 1e-9
        for box, _ in tower:
            low = min(box.size[0], box.size[1])
            assert low >= SKYLINE_FOOTPRINT_MIN * SKYLINE_TAPER_FLOOR - 1e-6
            assert max(box.size[0], box.size[1]) <= SKYLINE_FOOTPRINT_MAX + 1e-6


def test_skyline_material_variant_indices() -> None:
    traj, base = _case("easy", 4)
    for variant_count in (1, 2, SKYLINE_VARIANT_COUNT, 5):
        pairs = skyline_boxes(traj, base, 0, variant_count)
        assert pairs
        assert all(0 <= material < variant_count for _, material in pairs)
        if variant_count > 1:
            seen = {material for _, material in pairs}
            assert len(seen) > 1
    with pytest.raises(ValueError):
        skyline_boxes(traj, base, 0, 0)
    with pytest.raises(ValueError):
        skyline_boxes(traj, base, 0, -1)


def test_skyline_spreads_over_all_four_sides() -> None:
    traj, base = _case("medium", 5)
    route = route_box(traj, Aabb.from_box(base))
    padded = route.expanded(SKYLINE_MARGIN)
    sides: set[str] = set()
    for tower in _towers(skyline_boxes(traj, base, 0)):
        aabb = Aabb.from_box(tower[0][0])
        if aabb.min[1] >= padded.max[1] - 1e-6:
            sides.add("north")
        elif aabb.max[1] <= padded.min[1] + 1e-6:
            sides.add("south")
        elif aabb.min[0] >= padded.max[0] - 1e-6:
            sides.add("east")
        elif aabb.max[0] <= padded.min[0] + 1e-6:
            sides.add("west")
    assert sides == {"north", "south", "east", "west"}


def test_skyline_sweep_seeds_and_presets() -> None:
    for preset in ("easy", "medium", "hard"):
        for seed in range(10):
            traj, base = _case(preset, seed)
            route = route_box(traj, Aabb.from_box(base))
            slab_bottom = base.center[2] - base.size[2] / 2.0
            slab_top = base.center[2] + base.size[2] / 2.0
            pairs = skyline_boxes(traj, base, seed)
            towers = _towers(pairs)
            assert SKYLINE_COUNT_MIN <= len(towers) <= SKYLINE_COUNT_MAX, (
                f"{preset}/{seed}: {len(towers)} towers"
            )
            footprints = [Aabb.from_box(tower[0][0]) for tower in towers]
            for i, footprint in enumerate(footprints):
                assert _xy_distance(footprint, route) >= SKYLINE_MARGIN - 1e-6
                for other in footprints[i + 1:]:
                    assert _xy_separated(footprint, other, SKYLINE_SPACING)
            for tower in towers:
                bottom = tower[0][0].center[2] - tower[0][0].size[2] / 2.0
                top = tower[-1][0].center[2] + tower[-1][0].size[2] / 2.0
                assert bottom == pytest.approx(slab_bottom, abs=1e-9)
                assert SKYLINE_HEIGHT_MIN - 1e-6 <= top - slab_top <= SKYLINE_HEIGHT_MAX + 1e-6
            assert all(0 <= material < SKYLINE_VARIANT_COUNT for _, material in pairs)
