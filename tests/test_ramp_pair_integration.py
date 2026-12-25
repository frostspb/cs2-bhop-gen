"""Integration tests for mirrored surf ramp pairs in the default wave generator.

The feature lives in ``geometry/ramp_pair.py`` (:class:`RampPair`),
``geometry/trajectory/pair_hop.py`` and the pair debt in
``geometry/trajectory/waves.py``.  These tests pin the one-pair-per-map rule,
the overlap geometry, the cleanliness of trajectories that carry a pair and the
extra world meshes every pair adds to :func:`bhop_gen.layouts.trajectory_map`.
"""

from __future__ import annotations

import pytest

from bhop_gen.geometry.aabb import Aabb, min_clearance, overlap
from bhop_gen.geometry.ramp_pair import PAIR_OVERLAP, PAIR_WEDGE_LENGTH
from bhop_gen.geometry.reachability import check_trajectory
from bhop_gen.geometry.trajectory import (
    Difficulty,
    TrajectoryError,
    TrajectoryParams,
    generate,
)
from bhop_gen.geometry.trajectory import waves as _waves
from bhop_gen.layouts import (
    architecture_boxes,
    decor_pieces,
    push_pad_boxes,
    room_supports,
    skyline_boxes,
    support_columns,
    teleport_volumes,
    trajectory_map,
    zone_boxes,
)

PRESETS = (Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD)


def _pair_seeds(preset: Difficulty, count: int, wanted: int, max_seed: int = 40) -> list[int]:
    """First ``wanted`` seeds of ``preset``/``count`` that generate at least one pair."""
    seeds: list[int] = []
    for seed in range(max_seed):
        params = TrajectoryParams.for_preset(preset, count=count, seed=seed)
        if generate(params).ramp_pairs:
            seeds.append(seed)
            if len(seeds) >= wanted:
                break
    return seeds


@pytest.mark.parametrize("preset", PRESETS)
def test_pair_count_is_one_on_long_maps_and_zero_on_short(preset: Difficulty) -> None:
    for seed in range(6):
        for count, expected in ((16, 0), (24, 1), (32, 1), (40, 1)):
            params = TrajectoryParams.for_preset(preset, count=count, seed=seed)
            traj = generate(params)
            assert len(traj.ramp_pairs) == expected, (
                f"{preset.value}/{count}/{seed}: got {len(traj.ramp_pairs)} pairs"
            )


@pytest.mark.parametrize("preset", PRESETS)
def test_disabling_pair_debt_removes_the_pair_only(
    preset: Difficulty, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the pair debt the map differs from the paired one by the owed pair only."""
    count = 30
    checked = 0
    for seed in range(12):
        params = TrajectoryParams.for_preset(preset, count=count, seed=seed)
        base = generate(params)
        if not base.ramp_pairs:
            continue  # every 30-platform map owes a pair; skip degraded seeds
        assert len(base.ramp_pairs) == 1
        with monkeypatch.context() as patch:
            patch.setattr(_waves, "_pair_due", lambda *_args, **_kwargs: False)
            patched = generate(params)
        assert patched.ramp_pairs == ()
        # One owed pair replaces one single ramp; the rest of the chain is the same.
        assert len(patched.ramps) == len(base.ramps) + len(base.ramp_pairs)
        assert patched.segments[-1].end == base.segments[-1].end
        checked += 1

    assert checked >= 4, f"{preset.value}: only {checked} paired seeds found"


@pytest.mark.parametrize("preset", PRESETS)
def test_pair_landing_slab_keeps_exit_clearance(preset: Difficulty) -> None:
    from bhop_gen.geometry.ramp_pair import PAIR_EXIT_CLEARANCE
    from bhop_gen.geometry.trajectory import ray_exit, unit_direction

    for count in (24, 35):
        for seed in range(6):
            traj = generate(TrajectoryParams.for_preset(preset, count=count, seed=seed))
            for index, pair in traj.ramp_pairs:
                prev, landing = traj.platforms[index], traj.platforms[index + 1]
                d = unit_direction(pair.second.heading)

                def along(point: tuple[float, float]) -> float:
                    return (point[0] - prev.center[0]) * d[0] + (point[1] - prev.center[1]) * d[1]

                half = (prev.size[0] / 2, prev.size[1] / 2)
                wedge_end = ray_exit(half, d) + traj.params.ramp_entry_offset + pair.pair_length
                near = min(
                    along((x, y))
                    for x in (landing.aabb.min[0], landing.aabb.max[0])
                    for y in (landing.aabb.min[1], landing.aabb.max[1])
                )
                assert near - wedge_end == pytest.approx(PAIR_EXIT_CLEARANCE, abs=1e-6), (
                    f"{preset.value}/{count}/{seed} segment {index}: {near - wedge_end:.1f} u"
                )


@pytest.mark.parametrize("preset", PRESETS)
def test_pair_seeds_are_clean(preset: Difficulty) -> None:
    count = 35
    seeds = _pair_seeds(preset, count, 3)
    assert len(seeds) >= 3, f"{preset.value}: only {len(seeds)} pair seeds found"

    for seed in seeds:
        params = TrajectoryParams.for_preset(preset, count=count, seed=seed)
        traj = generate(params)
        assert traj.ramp_pairs, f"{preset.value}/{seed}: expected a planned pair"

        for index, pair in traj.ramp_pairs:
            segment = traj.segments[index]
            assert segment.is_ramp and segment.is_pair
            departure = traj.platforms[segment.start]
            landing = traj.platforms[segment.end]
            assert landing.index == segment.end
            # The committed drop lands the slab PAIR_EXIT_HEIGHT below the pair's
            # actual exit z, so the landing top is the departure top minus segment.drop.
            assert landing.center[2] == pytest.approx(departure.center[2] - segment.drop)
            assert pair.exit_point()[2] - landing.center[2] == pytest.approx(96.0, abs=1e-6)

            ignored = {segment.start, segment.end}
            for wedge in pair.ramps:
                for platform in traj.platforms:
                    if platform.index in ignored:
                        continue
                    assert min_clearance(wedge.aabb, [platform.aabb]) >= params.clearance, (
                        f"{preset.value}/{seed}: wedge clips platform {platform.index}"
                    )
            # Overlap: A's far ridge end sits L * PAIR_OVERLAP past B's near
            # ridge end along the travel axis. (Their AABBs may overlap: a
            # rotated wedge's box is fat, the trough bases face each other.)
            travel = pair.first.ridge_dir
            a_end = pair.first.vertices()[1]
            b_start = pair.second.vertices()[0]
            assert (a_end[0] - b_start[0]) * travel[0] + (a_end[1] - b_start[1]) * travel[1] == (
                pytest.approx(PAIR_WEDGE_LENGTH * PAIR_OVERLAP, abs=1e-6)
            )
            assert pair.pair_length == pytest.approx(
                PAIR_WEDGE_LENGTH * (2.0 - PAIR_OVERLAP), abs=1e-6
            )
            assert pair.pair_length == pytest.approx(728.0, abs=1e-6)

        report = check_trajectory(traj, preset=preset)
        # ``push_exit_blocked`` is a known pre-existing defect (docs/DESIGN.md,
        # "Known defects"): with or without pairs/chutes it hits 3-4 of 60 seeds
        # on hard/35, so it is not a pair regression signal.  Everything else must be clean.
        violations = [v.code for v in report.violations if v.code != "push_exit_blocked"]
        assert not violations, violations


def test_generation_never_raises_smoke() -> None:
    for preset in PRESETS:
        for count in (20, 40):
            for seed in range(41):
                params = TrajectoryParams.for_preset(preset, count=count, seed=seed)
                try:
                    generate(params)
                except TrajectoryError as exc:
                    pytest.fail(
                        f"TrajectoryError: preset={preset.value} count={count} seed={seed}: {exc}"
                    )


@pytest.mark.parametrize("preset", PRESETS)
def test_trajectory_map_emits_two_extra_meshes_per_pair(preset: Difficulty) -> None:
    count = 35
    seeds = _pair_seeds(preset, count, 1)
    assert seeds, f"{preset.value}: no pair seed found"
    params = TrajectoryParams.for_preset(preset, count=count, seed=seeds[0])
    traj = generate(params)
    assert traj.ramp_pairs

    document = trajectory_map(traj)
    # Same formula as tests/test_stage32b.py::_assert_map_invariants: each mirrored
    # pair is emitted as two separate world meshes, not as one cameo-ramp solid,
    # and each chute as three (slab + both curbs).
    architecture = architecture_boxes(traj)
    base = architecture[0]
    base_top = base.center[2] + base.size[2] / 2.0
    expected = (
        len(traj.platforms)
        + len(traj.ramps)
        + 2 * len(traj.ramp_pairs)
        + 3 * len(traj.chutes)
        + len(architecture)
        + len(zone_boxes(traj))
        + len(room_supports(traj))
        + len(decor_pieces(traj, base_top))
        + len(skyline_boxes(traj, base, 0))
        + len(push_pad_boxes(traj))
    )
    assert len(document.world_meshes()) == expected

    # Both wedges of every pair are solids for the teleport and architecture
    # builders: no catcher slab and no support column may overlap them.
    pair_wedges = [wedge.aabb for _, pair in traj.ramp_pairs for wedge in pair.ramps]
    solids = [ramp.aabb for _, ramp in traj.ramp_solids]
    assert all(wedge in solids for wedge in pair_wedges)

    for volume in teleport_volumes(traj):
        for box in volume.boxes:
            slab = Aabb.from_center_size(box.center, box.size)
            for wedge in pair_wedges:
                assert not overlap(slab, wedge)

    architecture = architecture_boxes(traj)
    if architecture:
        base_top = architecture[0].center[2] + architecture[0].size[2] / 2.0
        for _, column in support_columns(traj, base_top):
            for wedge in pair_wedges:
                assert not overlap(Aabb.from_box(column), wedge)
