from __future__ import annotations

import hashlib

import pytest

from bhop_gen.geometry.aabb import Aabb, min_clearance, overlap, overlap_mask, separation
from bhop_gen.geometry.ramps import flight_time, landing_point
from bhop_gen.geometry.reachability import PUSH_EXIT_CLEARANCE_Z, PUSH_EXIT_GAP_MAX
from bhop_gen.geometry.trajectory import (
    ASCENT_RAMP_MIN_RISE,
    ASCENT_RAMP_STEP_RISE_MAX,
    ASCENT_SHAFT_MIN_SIZE,
    ASCENT_SHAFT_SIZE,
    CLEARANCE_Z_MAX,
    CLEARANCE_Z_MIN,
    DEFAULT_FIRST_GAP_MIN,
    DEFAULT_WAVE_LEN,
    PUSH_EXIT_GAP,
    PUSH_GAP_STEP,
    PUSH_RECEIVER_SIZE,
    Difficulty,
    TrajectoryParams,
    generate,
    max_gap_for,
    unit_direction,
    wrap_angle,
)
from bhop_gen.layouts import (
    architecture_boxes,
    decor_pieces,
    push_pad_boxes,
    room_supports,
    skyline_boxes,
    trajectory_map,
    zone_boxes,
)


def _wave_params(preset: Difficulty, ascent: str, seed: int, count: int = 25, **overrides):
    return TrajectoryParams.for_preset(
        preset,
        count=count,
        seed=seed,
        wave_len=DEFAULT_WAVE_LEN,
        ascent=ascent,
        **overrides,
    )


def _segment_tiers(traj) -> dict[int, int]:
    return {seg_index: tier.index for tier in traj.tiers for seg_index in tier.segments}


def _items(traj):
    """(kind, index, tier_index, aabb) for every platform and surf ramp."""
    items = []
    for tier in traj.tiers:
        for platform_index in tier.platforms:
            items.append(("platform", platform_index, tier.index, traj.platforms[platform_index].aabb))
    segment_tier = _segment_tiers(traj)
    for seg_index, ramp in traj.ramps:
        items.append(("ramp", seg_index, segment_tier[seg_index], ramp.aabb))
    return items


def test_tier_structure_and_ascent_records() -> None:
    for preset in Difficulty:
        for ascent in ("push", "ramp"):
            for seed in range(8):
                params = _wave_params(preset, ascent, seed, count=31)
                traj = generate(params)
                assert traj == generate(params)  # deterministic
                assert len(traj.platforms) == 31
                assert len(traj.segments) == 30

                assert traj.tiers
                assert [tier.index for tier in traj.tiers] == list(range(len(traj.tiers)))
                assert traj.ascents == tuple(
                    tier.ascent for tier in traj.tiers if tier.ascent is not None
                )
                covered_segments: list[int] = []
                owned_platforms: list[int] = []
                for tier in traj.tiers:
                    assert tier.segments and tier.ascent is not None
                    assert list(tier.segments) == list(range(tier.segments[0], tier.segments[-1] + 1))
                    covered_segments.extend(tier.segments)
                    expected_owned = [i + 1 for i in tier.segments]
                    if tier.index == 0:
                        expected_owned = [0] + expected_owned
                    assert list(tier.platforms) == expected_owned
                    owned_platforms.extend(tier.platforms)

                    record = tier.ascent
                    assert record.kind == ascent
                    assert tier.segments[0] <= record.entry_segment <= record.receiving_segment == tier.segments[-1]
                    ascent_segments = list(
                        range(record.entry_segment, record.receiving_segment + 1)
                    )
                    for seg_index in tier.segments:
                        segment = traj.segments[seg_index]
                        assert segment.is_ascent == (seg_index in ascent_segments)
                    descent_len = len(tier.segments) - len(ascent_segments)
                    assert params.wave_len[0] <= descent_len <= params.wave_len[1]
                    if ascent == "push":
                        assert record.receiving_segment == record.entry_segment
                        assert record.shaft_aabb is not None
                    else:
                        assert 2 <= len(ascent_segments) <= 16
                        assert record.shaft_aabb is None
                assert covered_segments == list(range(30))
                assert owned_platforms == list(range(31))


def test_partial_tail_is_allowed_when_no_full_tier_fits() -> None:
    params = TrajectoryParams(count=8, seed=1, wave_len=DEFAULT_WAVE_LEN, ascent="push")
    traj = generate(params)
    assert len(traj.segments) == 7
    for tier in traj.tiers[:-1]:
        assert tier.ascent is not None
    tail = traj.tiers[-1]
    if tail.ascent is None:
        assert len(tail.segments) < 4
    assert sum(len(tier.segments) for tier in traj.tiers) == 7

    single = generate(TrajectoryParams(count=1, seed=0, wave_len=DEFAULT_WAVE_LEN))
    assert single.segments == ()
    assert single.tiers[0].platforms == (0,)
    assert single.ascents == ()


@pytest.mark.parametrize("preset", [Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD])
@pytest.mark.parametrize("ascent", ["push", "ramp"])
def test_clearance_50_seeds(preset: Difficulty, ascent: str) -> None:
    for seed in range(50):
        params = _wave_params(preset, ascent, seed, count=25)
        traj = generate(params)
        items = _items(traj)

        for i in range(len(items)):
            _, _, tier_a, a = items[i]
            for j in range(i + 1, len(items)):
                _, _, tier_b, b = items[j]
                assert not overlap(a, b)
                if tier_a == tier_b:
                    continue
                if overlap_mask(a, b)[0] and overlap_mask(a, b)[1]:
                    assert separation(a, b)[2] >= params.clearance_z

        # Existing within-tier clearance property: non-adjacent items keep clearance.
        for tier in traj.tiers:
            platforms = [traj.platforms[i] for i in tier.platforms]
            for i in range(len(platforms)):
                for j in range(i + 2, len(platforms)):
                    assert min_clearance(platforms[i].aabb, [platforms[j].aabb]) >= params.clearance
                    assert not overlap(platforms[i].aabb, platforms[j].aabb)
            tier_segments = set(tier.segments)
            tier_ramps = [ramp for seg, ramp in traj.ramps if seg in tier_segments]
            for ramp in tier_ramps:
                for platform in platforms:
                    assert not overlap(ramp.aabb, platform.aabb)
            for i in range(len(tier_ramps)):
                for j in range(i + 1, len(tier_ramps)):
                    assert not overlap(tier_ramps[i].aabb, tier_ramps[j].aabb)
                    assert min_clearance(tier_ramps[i].aabb, [tier_ramps[j].aabb]) >= params.clearance


@pytest.mark.parametrize("preset", [Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD])
def test_push_ascent_reserves_shaft(preset: Difficulty) -> None:
    for seed in range(5):
        params = _wave_params(preset, "push", seed, count=25)
        traj = generate(params)
        shafts = []
        for tier in traj.tiers:
            record = tier.ascent
            assert record is not None and record.kind == "push"
            shaft = record.shaft_aabb
            assert shaft is not None
            shafts.append(shaft)
            seg_index = record.entry_segment
            segment = traj.segments[seg_index]
            entry = traj.platforms[segment.start]
            receiver = traj.platforms[segment.end]
            assert segment.is_ascent and not segment.is_ramp
            assert segment.drop == pytest.approx(-params.ascent_height)
            assert segment.gap == pytest.approx(0.0)
            assert receiver.center[2] - entry.center[2] == pytest.approx(params.ascent_height)

            assert shaft.min[2] == pytest.approx(entry.center[2])
            assert shaft.max[2] == pytest.approx(receiver.center[2] - receiver.size[2])
            center = shaft.center
            assert center[0] == pytest.approx(entry.center[0])
            assert center[1] == pytest.approx(entry.center[1])
            assert entry.center[2] < center[2] < receiver.center[2]
            assert ASCENT_SHAFT_MIN_SIZE - 1e-6 <= shaft.size[0] <= ASCENT_SHAFT_SIZE + 1e-6
            assert shaft.size[0] == pytest.approx(shaft.size[1])

            # The receiver never covers the shaft exit: it is shifted forward
            # along the push heading's dominant XY axis so its near edge keeps
            # at least PUSH_EXIT_GAP from the shaft footprint, widened in
            # PUSH_GAP_STEP increments (up to PUSH_EXIT_GAP_MAX) when the wider
            # receiver needs more run for the directed arc to clear its edge.
            direction = unit_direction(entry.heading)
            axis = 0 if abs(direction[0]) >= abs(direction[1]) else 1
            sign = 1.0 if direction[axis] >= 0.0 else -1.0
            offset = sign * (receiver.center[axis] - entry.center[axis])
            gap = offset - shaft.size[axis] / 2.0 - receiver.size[axis] / 2.0
            assert PUSH_EXIT_GAP - 1e-6 <= gap <= PUSH_EXIT_GAP_MAX + 1e-6
            step_rem = (gap - PUSH_EXIT_GAP) % PUSH_GAP_STEP
            assert min(step_rem, PUSH_GAP_STEP - step_rem) == pytest.approx(0.0, abs=1e-6)
            assert receiver.center[1 - axis] == pytest.approx(entry.center[1 - axis])
            assert receiver.size[axis] >= PUSH_RECEIVER_SIZE - 1e-6
            dx = max(
                receiver.aabb.min[0] - shaft.max[0],
                shaft.min[0] - receiver.aabb.max[0],
                0.0,
            )
            dy = max(
                receiver.aabb.min[1] - shaft.max[1],
                shaft.min[1] - receiver.aabb.max[1],
                0.0,
            )
            assert (dx * dx + dy * dy) ** 0.5 == pytest.approx(gap)

            # The prism above the shaft exit stays free of every solid.
            prism = Aabb(
                (shaft.min[0], shaft.min[1], shaft.max[2]),
                (shaft.max[0], shaft.max[1], receiver.aabb.max[2] + PUSH_EXIT_CLEARANCE_Z),
            )
            for platform in traj.platforms:
                assert not overlap(prism, platform.aabb)

            for platform in traj.platforms:
                assert not overlap(shaft, platform.aabb)
            for _, ramp in traj.ramp_solids:
                assert not overlap(shaft, ramp.aabb)
                assert not overlap(prism, ramp.aabb)
            for other in shafts[:-1]:
                assert not overlap(shaft, other)
            assert traj.bounds.contains(shaft)


@pytest.mark.parametrize("preset", [Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD])
def test_ramp_ascent_is_stepped_uphill_with_yaw_change(preset: Difficulty) -> None:
    for seed in range(5):
        params = _wave_params(preset, "ramp", seed, count=25)
        traj = generate(params)
        for tier in traj.tiers:
            record = tier.ascent
            assert record is not None and record.kind == "ramp"
            assert record.shaft_aabb is None
            steps = record.receiving_segment - record.entry_segment + 1
            assert 2 <= steps <= 16
            first = traj.segments[record.entry_segment]
            entry = traj.platforms[first.start]
            receiver = traj.platforms[traj.segments[record.receiving_segment].end]

            # Real yaw change on the first step (relative to the previous segment).
            assert first.turn != 0
            assert entry.heading != (0.0 if first.start == 0 else traj.platforms[first.start - 1].heading)
            assert abs(
                wrap_angle(
                    entry.heading
                    - (0.0 if first.start == 0 else traj.platforms[first.start - 1].heading)
                )
            ) == pytest.approx(abs(first.turn))

            total_rise = 0.0
            for offset in range(steps):
                seg_index = record.entry_segment + offset
                segment = traj.segments[seg_index]
                assert segment.is_ascent and not segment.is_ramp
                assert segment.drop < 0
                assert segment.drop == pytest.approx(-params.ascent_ramp_rise / steps)
                # No step rises more than the per-step cap (the jump apex is ~57 u).
                assert -segment.drop <= ASCENT_RAMP_STEP_RISE_MAX + 1e-9
                # An uphill step cannot reach gap[0], so it aims lower instead.
                assert 0.0 < segment.gap <= max_gap_for(segment.drop, params.gap[1])
                if offset > 0:
                    assert segment.turn == 0.0
                total_rise += -segment.drop
                start_platform = traj.platforms[segment.start]
                end_platform = traj.platforms[segment.end]
                assert end_platform.center[2] - start_platform.center[2] == pytest.approx(-segment.drop)
            assert total_rise == pytest.approx(params.ascent_ramp_rise)
            assert total_rise >= ASCENT_RAMP_MIN_RISE > 0
            assert receiver.center[2] - entry.center[2] == pytest.approx(total_rise)


@pytest.mark.parametrize("preset", [Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD])
@pytest.mark.parametrize("ascent", ["push", "ramp"])
def test_deck_seam_and_yaw_rule_carry_across_ascent(preset: Difficulty, ascent: str) -> None:
    for seed in range(20):
        params = _wave_params(preset, ascent, seed, count=31)
        traj = generate(params)
        kinds = [segment.is_ramp for segment in traj.segments]
        ramp_indices = [i for i, k in enumerate(kinds) if k]
        single_ramps = {index for index, _ in traj.ramps}
        pair_ramps = {index for index, _ in traj.ramp_pairs}
        # Mirrored pairs live in ramp_pairs, so singles plus pair indices must
        # together cover exactly the planned ramp segments.
        assert sorted(single_ramps | pair_ramps) == ramp_indices
        assert not (single_ramps & pair_ramps)
        assert not any(a and b for a, b in zip(kinds, kinds[1:]))

        flat_run = 0
        same_sign_run = 0
        last_sign = 0
        for segment in traj.segments:
            # The ascent is a distinct phase: its flat steps reset the streak.
            flat_run = 0 if (segment.is_ramp or segment.is_ascent) else flat_run + 1
            assert flat_run <= params.max_flat_streak
            sign = (segment.turn > 0) - (segment.turn < 0)
            if sign == 0:
                same_sign_run = 0
                last_sign = 0
            elif sign == last_sign:
                same_sign_run += 1
            else:
                same_sign_run = 1
                last_sign = sign
            assert same_sign_run <= 2

        # Explicit seam check: the ascent segments are flat, so the streak state
        # sees them and the following tier's first segment without a reset.
        for tier in traj.tiers:
            record = tier.ascent
            if record is None:
                continue
            for seg_index in range(record.entry_segment, record.receiving_segment + 1):
                assert not traj.segments[seg_index].is_ramp


def test_waves_off_is_identical_to_previous_output() -> None:
    params = TrajectoryParams(count=12, seed=5, ramp_every=4)
    traj = generate(params)
    canonical = repr(
        (
            tuple(
                (
                    round(p.center[0], 6),
                    round(p.center[1], 6),
                    round(p.center[2], 6),
                    round(p.heading, 6),
                )
                for p in traj.platforms
            ),
            tuple(
                (round(g.gap, 6), round(g.drop, 6), round(g.turn, 6), g.is_ramp)
                for g in traj.segments
            ),
            len(traj.ramps),
        )
    )
    # Re-pinned 2026-12-23: preset gap/drop lower bounds (144/192, 48/96);
    # again for the first-gap floor (DEFAULT_FIRST_GAP_MIN = 48).
    assert hashlib.sha256(canonical.encode()).hexdigest() == (
        "398be1f7c47b61d0f918f17b423913c1619646c3e2801a7149efd4f22ca82e7c"
    )
    assert traj.tiers == ()
    assert traj.ascents == ()

    def geometry(t):
        return (t.platforms, t.segments, t.restarts, t.bounds, t.ramps, t.decks, t.tiers)

    # Two parameter sets with waves disabled must produce the same geometry;
    # unused wave settings do not affect the generated trajectory.
    off_explicit = TrajectoryParams(
        count=12,
        seed=5,
        ramp_every=4,
        wave_len=None,
        clearance_z=272.0,
        ascent="ramp",
        ascent_height=512.0,
        ascent_offset=128.0,
        ascent_ramp_rise=384.0,
        allow_uphill=False,
    )
    assert geometry(generate(off_explicit)) == geometry(traj)
    assert geometry(generate(TrajectoryParams(count=12, seed=5, ramp_every=4, wave_len=(0, 0)))) == geometry(traj)
    assert geometry(generate(TrajectoryParams(count=12, seed=5, ramp_every=4, wave_len=0))) == geometry(traj)
    same_params = TrajectoryParams(count=12, seed=5, ramp_every=4)
    assert generate(same_params) == traj


def test_negative_drop_needs_allow_uphill() -> None:
    with pytest.raises(ValueError):
        generate(drop=(-1, 5))
    with pytest.raises(ValueError):
        TrajectoryParams(drop=(-10, 10)).validate()
    # Ramps still need a positive drop even when uphill jumps are allowed.
    with pytest.raises(ValueError):
        generate(ramp_every=2, drop=(-10, 0), allow_uphill=True)

    params = TrajectoryParams(count=10, seed=2, drop=(-96, -32), allow_uphill=True)
    traj = generate(params)
    # The straight warm-up hop off platform 0 is forced non-uphill and short.
    first = traj.segments[0]
    assert first.drop >= 0.0
    assert DEFAULT_FIRST_GAP_MIN <= first.gap <= params.first_gap_max
    for segment in traj.segments[1:]:
        assert params.drop[0] <= segment.drop <= params.drop[1] < 0
        # An uphill hop cannot reach gap[0], so it aims at the lower half instead.
        assert 0.0 < segment.gap <= max_gap_for(segment.drop, params.gap[1])
    for start, end in zip(traj.platforms[1:], traj.platforms[2:]):
        assert end.center[2] > start.center[2]

    mixed = generate(count=10, seed=3, ramp_every=4, drop=(-64, 64), allow_uphill=True)
    for segment in mixed.segments:
        if segment.is_ramp:
            assert segment.drop >= 0
        else:
            assert -64 <= segment.drop <= 64
            assert segment.gap <= max_gap_for(segment.drop, mixed.params.gap[1])


def test_wave_param_validation() -> None:
    base = dict(count=9, seed=0, wave_len=DEFAULT_WAVE_LEN)
    for bad in (
        {"wave_len": (2, 5)},
        {"wave_len": (3, 6)},
        {"wave_len": (5, 3)},
        {"wave_len": 5},
        {"clearance_z": CLEARANCE_Z_MIN - 1},
        {"clearance_z": CLEARANCE_Z_MAX + 1},
        {"ascent": "teleport"},
        {"ascent_height": 0},
        {"ascent_offset": 0},
        {"ascent_ramp_rise": ASCENT_RAMP_MIN_RISE - 1},
        {"ascent": "ramp", "turn": (0, 0)},
    ):
        params = {**base, **bad}
        with pytest.raises(ValueError):
            TrajectoryParams(**params).validate()
    TrajectoryParams(count=9, seed=0, clearance_z=CLEARANCE_Z_MIN).validate()
    TrajectoryParams(count=9, seed=0, clearance_z=CLEARANCE_Z_MAX).validate()


def test_horizontal_ramp_exit_cannot_land_above_origin() -> None:
    with pytest.raises(ValueError):
        landing_point((0.0, 0.0, 0.0), (380.0, 0.0, 0.0), target_z=1.0)
    with pytest.raises(ValueError):
        flight_time((0.0, 0.0, 0.0), (380.0, 0.0, 0.0), target_z=1.0)


def test_bounds_and_trajectory_map_smoke() -> None:
    params = _wave_params(Difficulty.MEDIUM, "push", 4, count=25)
    traj = generate(params)
    for platform in traj.platforms:
        assert traj.bounds.contains(platform.aabb)
    for _, ramp in traj.ramp_solids:
        assert traj.bounds.contains(ramp.aabb)
    for ascent in traj.ascents:
        if ascent.shaft_aabb is not None:
            assert traj.bounds.contains(ascent.shaft_aabb)
    expected = traj.platforms[0].aabb
    for platform in traj.platforms[1:]:
        expected = expected.union(platform.aabb)
    for _, ramp in traj.ramp_solids:
        expected = expected.union(ramp.aabb)
    for ascent in traj.ascents:
        if ascent.shaft_aabb is not None:
            expected = expected.union(ascent.shaft_aabb)
    assert traj.bounds == expected

    document = trajectory_map(traj)
    architecture = architecture_boxes(traj)
    base = architecture[0]
    base_top = base.center[2] + base.size[2] / 2.0
    expected_meshes = (
        len(traj.platforms)
        + len(traj.ramps)
        # Each mirrored surf ramp pair is emitted as two separate world meshes.
        + 2 * len(traj.ramp_pairs)
        # Each chute is emitted as three separate world meshes.
        + 3 * len(traj.chutes)
        + len(architecture)
        + len(zone_boxes(traj))
        + len(room_supports(traj))
        + len(decor_pieces(traj, base_top))
        + len(skyline_boxes(traj, base, 0))
        + len(push_pad_boxes(traj))
    )
    assert len(document.world_meshes()) == expected_meshes
