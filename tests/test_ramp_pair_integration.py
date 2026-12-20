"""Integration tests for mirrored surf ramp pairs in the default wave generator.

The feature is uncommitted work in the working tree: ``geometry/ramp_pair.py``
(:class:`RampPair`), ``geometry/trajectory/plan_kinds.py::_plan_ramp_pairs`` and
``geometry/trajectory/pair_hop.py``.  These tests pin the pair planning rules,
the byte-identity of a pair-less trajectory against the pre-feature chain, the
cleanliness of the trajectories that *do* contain a pair and the extra world
meshes every pair adds to :func:`bhop_gen.layouts.trajectory_map`.
"""

from __future__ import annotations

import random

import pytest

from bhop_gen.geometry.aabb import Aabb, min_clearance, overlap
from bhop_gen.geometry.ramp_pair import PAIR_CROSS_GAP
from bhop_gen.geometry.reachability import check_trajectory
from bhop_gen.geometry.trajectory import (
    Difficulty,
    TrajectoryError,
    TrajectoryParams,
    _draw_spawn_count,
    _flatten_tier_plan,
    _plan_checkpoints,
    _plan_ramp_pairs,
    _plan_wave_kinds,
    _plan_wave_tiers,
    generate,
)
from bhop_gen.geometry.trajectory import waves as _waves
from bhop_gen.layouts import (
    architecture_boxes,
    push_pad_boxes,
    room_supports,
    support_columns,
    teleport_volumes,
    trajectory_map,
    zone_boxes,
)

PRESETS = (Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD)


def _planned_plan(params: TrajectoryParams) -> tuple[tuple[bool, ...], tuple[object, ...]]:
    """Replay the wave plan exactly as ``waves._generate_waves`` builds it.

    ``_plan_ramp_pairs`` takes the planned kinds and per-segment specs; the RNG
    draw order (spawn count, checkpoints, tier plan, wave kinds) matches
    ``generate`` so the pair positions are the ones the real generator sees.
    """
    rng = random.Random(params.seed)
    _draw_spawn_count(params, rng)
    _plan_checkpoints(params, rng)
    total = params.count - 1
    plans = _plan_wave_tiers(total, params, rng)
    specs, _ = _flatten_tier_plan(plans, params)
    kinds, _ = _plan_wave_kinds(total, params, specs, rng)
    return kinds, specs


def _pair_seeds(preset: Difficulty, count: int, wanted: int, max_seed: int = 40) -> list[int]:
    """First ``wanted`` seeds of ``preset``/``count`` that plan at least one pair."""
    seeds: list[int] = []
    for seed in range(max_seed):
        params = TrajectoryParams.for_preset(preset, count=count, seed=seed)
        kinds, specs = _planned_plan(params)
        if _plan_ramp_pairs(kinds, specs, params):
            seeds.append(seed)
            if len(seeds) >= wanted:
                break
    return seeds


def test_plan_ramp_pairs_statistics_and_rules() -> None:
    pairs_total = 0
    ramp_positions = 0
    for seed in range(200):
        params = TrajectoryParams.for_preset("medium", count=40, seed=seed)
        kinds, specs = _planned_plan(params)
        planned = _plan_ramp_pairs(kinds, specs, params)
        assert planned == _plan_ramp_pairs(kinds, specs, params)  # deterministic

        assert 0 not in planned  # segment 0 is the flat warm-up hop
        for pos in planned:
            assert kinds[pos], f"seed {seed}: pair on a flat position {pos}"
            assert specs[pos].descent, f"seed {seed}: pair on an ascent position {pos}"
        for earlier, later in zip(planned, planned[1:]):
            assert later != earlier + 1, f"seed {seed}: consecutive pairs at {earlier}/{later}"

        pairs_total += len(planned)
        ramp_positions += sum(1 for kind in kinds if kind)

    share = pairs_total / ramp_positions
    assert 0.08 < share < 0.22, f"pair share {share:.3f} outside (0.08, 0.22)"


def test_plan_ramp_pairs_empty_when_ramps_off() -> None:
    for seed in range(5):
        params = TrajectoryParams.for_preset("medium", count=40, seed=seed, ramp_every=0)
        kinds, specs = _planned_plan(params)
        assert not any(kinds)
        assert _plan_ramp_pairs(kinds, specs, params) == ()


@pytest.mark.parametrize("preset", PRESETS)
def test_unplanned_seeds_match_pairless_chain(preset: Difficulty, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a planned pair the map differs from the pairless one by the owed pair only."""
    count = 30
    checked = 0
    for seed in range(40):
        params = TrajectoryParams.for_preset(preset, count=count, seed=seed)
        kinds, specs = _planned_plan(params)
        if _plan_ramp_pairs(kinds, specs, params):
            continue  # a pair changes the chain by design; keep it out of this test
        base = generate(params)
        assert base.ramp_pairs, f"{preset.value}/{seed}: the first pair is owed on a 30-platform map"
        with monkeypatch.context() as patch:
            patch.setattr(_waves, "_plan_ramp_pairs", lambda *_args, **_kwargs: ())
            patch.setattr(_waves, "_pair_due", lambda *_args, **_kwargs: False)
            patched = generate(params)
        assert patched.ramp_pairs == ()
        # One owed pair replaces one single ramp; the rest of the chain is the same.
        assert len(patched.ramps) == len(base.ramps) + len(base.ramp_pairs)
        assert patched.segments[-1].end == base.segments[-1].end
        checked += 1

    assert checked >= 4, f"{preset.value}: only {checked} pair-less seeds found"


def test_small_maps_are_not_forced_a_pair() -> None:
    without = 0
    for preset in PRESETS:
        for seed in range(12):
            traj = generate(TrajectoryParams.for_preset(preset, count=12, seed=seed))
            without += not traj.ramp_pairs
    assert without >= 20, f"pairs stopped being rare on 12-platform maps: {without} without"


@pytest.mark.parametrize("preset", PRESETS)
def test_default_sized_maps_carry_one_pair(preset: Difficulty) -> None:
    # The 2026-12-20 trough widening moved A's ridge off the travel axis, which
    # freed the fat AABB that used to clip the departure platform: the old
    # easy/24 residual (seeds 9, 21) is gone, so a 24-platform map always
    # carries its owed pair too.  32/40 are kept as the larger-map sweep.
    for count in (24, 32, 40):
        for seed in range(10):
            params = TrajectoryParams.for_preset(preset, count=count, seed=seed)
            traj = generate(params)
            assert traj.ramp_pairs, f"{preset.value}/{count}/{seed}: no pair on a {count}-platform map"
            # The debt buys at most one extra pair: the planned ones are unchanged.
            kinds, specs = _planned_plan(params)
            planned = _plan_ramp_pairs(kinds, specs, params)
            assert len(traj.ramp_pairs) <= len(planned) + 1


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
            # The committed drop includes PAIR_CROSS_DROP, so the landing top is
            # the departure top minus segment.drop.
            assert landing.center[2] == pytest.approx(departure.center[2] - segment.drop)

            ignored = {segment.start, segment.end}
            for wedge in pair.ramps:
                for platform in traj.platforms:
                    if platform.index in ignored:
                        continue
                    assert min_clearance(wedge.aabb, [platform.aabb]) >= params.clearance, (
                        f"{preset.value}/{seed}: wedge clips platform {platform.index}"
                    )
            # The wedges never touch: B's near ridge end sits PAIR_CROSS_GAP past
            # A's far ridge end along the travel axis. (Their AABBs may overlap:
            # a rotated wedge's box is fat, the trough bases face each other.)
            travel = pair.first.ridge_dir
            a_end = pair.first.vertices()[1]
            b_start = pair.second.vertices()[0]
            assert (b_start[0] - a_end[0]) * travel[0] + (b_start[1] - a_end[1]) * travel[1] == (
                pytest.approx(PAIR_CROSS_GAP, abs=1e-6)
            )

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
    expected = (
        len(traj.platforms)
        + len(traj.ramps)
        + 2 * len(traj.ramp_pairs)
        + 3 * len(traj.chutes)
        + len(architecture_boxes(traj))
        + len(zone_boxes(traj))
        + len(room_supports(traj))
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
