from __future__ import annotations

import random
import re
from pathlib import Path

import pytest

import bhop_gen.cli as cli
from bhop_gen.geometry.aabb import min_clearance, overlap
from bhop_gen.geometry.ballistics import V_ENTRY
from bhop_gen.geometry.ramps import landing_point
from bhop_gen.geometry.trajectory import (
    DECK_MAX,
    DECK_MIN,
    DEFAULT_FIRST_GAP_MAX,
    DEFAULT_FIRST_GAP_MIN,
    GAP_REFERENCE_DROP,
    GAP_SLOPE_MARGIN,
    PRESETS,
    PUSH_RECEIVER_SIZE,
    RAMP_EDGE_CLEARANCE,
    Difficulty,
    TrajectoryParams,
    _deck_state_fits,
    generate,
    max_gap_for,
    plan_segment_kinds,
    ray_exit,
    unit_direction,
)
from bhop_gen.layouts import (
    architecture_boxes,
    decor_pieces,
    linear_map,
    push_pad_boxes,
    room_supports,
    skyline_boxes,
    zone_boxes,
)


def _mask_ids(text: str) -> str:
    text = re.sub(
        r'"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"',
        '"<guid>"',
        text,
    )
    return re.sub(r'("referenceID" "uint64" )"0x[0-9a-fA-F]+"', r'\1"<ref>"', text)


# --- Step 3.1a: presets, gap rule, ramp entry offset, landing widening ---


def test_preset_table_and_for_preset() -> None:
    assert [preset.value for preset in Difficulty] == ["easy", "medium", "hard"]
    assert set(PRESETS) == {Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD}
    for preset in Difficulty:
        params = TrajectoryParams.for_preset(preset)
        for key, value in PRESETS[preset].items():
            assert getattr(params, key) == value
        assert params.ramp_every in (3, 4, 5)
        assert params.max_flat_streak in (3, 4)
        assert params.ramp_entry_offset > 0
        assert params.landing_scale >= 1.5

    # Every field stays overridable, and string names work.
    custom = TrajectoryParams.for_preset(
        "hard",
        count=7,
        seed=4,
        gap=(150.0, 210.0),
        ramp_every=2,
        ramp_entry_offset=12.0,
        landing_scale=2.0,
        max_flat_streak=2,
    )
    assert custom == TrajectoryParams(
        **{
            **PRESETS[Difficulty.HARD],
            "v_entry": V_ENTRY["hard"],
            "count": 7,
            "seed": 4,
            "gap": (150.0, 210.0),
            "ramp_every": 2,
            "ramp_entry_offset": 12.0,
            "landing_scale": 2.0,
            "max_flat_streak": 2,
        }
    )
    with pytest.raises(ValueError):
        TrajectoryParams.for_preset("nightmare")


def test_default_gaps_match_the_medium_preset() -> None:
    params = TrajectoryParams()
    assert params.gap == PRESETS[Difficulty.MEDIUM]["gap"] == (144.0, 192.0)
    assert params.drop == PRESETS[Difficulty.MEDIUM]["drop"] == (48.0, 96.0)
    assert params.v_entry == V_ENTRY["medium"] == 275.0
    assert params.gap[0] <= params.gap[1]
    traj = generate(params)
    assert DEFAULT_FIRST_GAP_MIN <= traj.segments[0].gap <= params.first_gap_max
    for segment in traj.segments[1:]:
        if not segment.is_ramp and not (segment.is_pair or segment.is_chute):
            assert params.gap[0] <= segment.gap <= max_gap_for(segment.drop, params.gap[1])


def test_first_gap_floor_keeps_the_warm_up_hop_apart() -> None:
    assert DEFAULT_FIRST_GAP_MIN == 48.0
    assert DEFAULT_FIRST_GAP_MIN < DEFAULT_FIRST_GAP_MAX
    for preset in Difficulty:
        for seed in (0, 1, 2, 3, 4, 42):
            params = TrajectoryParams.for_preset(preset, count=24, seed=seed)
            traj = generate(params)
            first = traj.segments[0]
            assert DEFAULT_FIRST_GAP_MIN - 1e-9 <= first.gap <= params.first_gap_max


def test_preset_gap_and_drop_lower_bounds() -> None:
    expected = {
        Difficulty.EASY: ((128.0, 160.0), (32.0, 64.0)),
        Difficulty.MEDIUM: ((144.0, 192.0), (48.0, 96.0)),
        Difficulty.HARD: ((160.0, 232.0), (64.0, 128.0)),
    }
    assert {
        preset: (PRESETS[preset]["gap"], PRESETS[preset]["drop"]) for preset in Difficulty
    } == expected
    for preset, (gap_range, drop_range) in expected.items():
        params = TrajectoryParams.for_preset(preset, count=12, seed=3, ramp_every=0)
        assert params.gap == gap_range and params.drop == drop_range
        for seed in range(8):
            params = TrajectoryParams.for_preset(preset, count=12, seed=seed, ramp_every=0)
            traj = generate(params)
            # The warm-up hop is straight and between the gap floor and cap.
            first = traj.segments[0]
            assert drop_range[0] <= first.drop <= drop_range[1]
            assert DEFAULT_FIRST_GAP_MIN <= first.gap <= params.first_gap_max
            for segment in traj.segments[1:]:
                # Ascent hops, ramps, pairs and chutes follow their own rules.
                if segment.is_ascent or segment.is_ramp or segment.is_pair or segment.is_chute:
                    continue
                assert drop_range[0] <= segment.drop <= drop_range[1], (preset, seed, segment)
                assert gap_range[0] <= segment.gap <= max_gap_for(
                    segment.drop, gap_range[1]
                ), (preset, seed, segment)


def test_max_gap_for_margin_and_monotonicity() -> None:
    base = 232.0
    values = [
        max_gap_for(delta_z, base) for delta_z in (-128, -96, -48, 0, 48, 96, 128)
    ]
    assert values == sorted(values)
    assert values[0] < values[3] < values[-1]
    assert 0.15 <= GAP_SLOPE_MARGIN <= 0.20
    assert max_gap_for(0.0, base) == pytest.approx(base)
    assert max_gap_for(GAP_REFERENCE_DROP, base) == pytest.approx(base * (1 + GAP_SLOPE_MARGIN))
    assert max_gap_for(-GAP_REFERENCE_DROP, base) == pytest.approx(base * (1 - GAP_SLOPE_MARGIN))
    assert max_gap_for(10_000.0, base) == pytest.approx(base * (1 + GAP_SLOPE_MARGIN))
    assert max_gap_for(-10_000.0, base) == pytest.approx(base * (1 - GAP_SLOPE_MARGIN))
    with pytest.raises(ValueError):
        max_gap_for(0.0, base, margin=1.0)
    with pytest.raises(ValueError):
        max_gap_for(0.0, 0.0)


def test_generation_uses_gap_rule() -> None:
    params = TrajectoryParams.for_preset("medium", count=16, seed=5, ramp_every=4, wave_len=None)
    traj = generate(params)
    for index, (segment, start) in enumerate(zip(traj.segments, traj.platforms)):
        if segment.is_ramp:
            continue
        if index == 0:
            # The straight warm-up hop off platform 0 is between the floor and cap.
            assert DEFAULT_FIRST_GAP_MIN <= segment.gap <= params.first_gap_max
        else:
            assert params.gap[0] <= segment.gap <= max_gap_for(segment.drop, params.gap[1])
        # The recorded gap matches the actual platform distance for flat hops:
        # centre distance = predecessor's exit ray + gap + successor's entry ray.
        # The two rays differ when the footprints differ (e.g. an enlarged ramp
        # landing, 819.2 u wide, handing off to a regular 512 u platform).
        d = unit_direction(start.heading)
        nxt = traj.platforms[segment.end]
        actual_dist = (
            (nxt.center[0] - start.center[0]) ** 2 + (nxt.center[1] - start.center[1]) ** 2
        ) ** 0.5
        exit_dist = ray_exit((start.size[0] / 2, start.size[1] / 2), d)
        entry_dist = ray_exit((nxt.size[0] / 2, nxt.size[1] / 2), d)
        assert actual_dist == pytest.approx(exit_dist + segment.gap + entry_dist, abs=1e-9)


def test_ramp_entry_offset_sets_back_the_ramp() -> None:
    base = TrajectoryParams.for_preset("medium", count=8, seed=2, ramp_every=3, ramp_entry_offset=40.0)
    shifted = TrajectoryParams.for_preset("medium", count=8, seed=2, ramp_every=3, ramp_entry_offset=100.0)
    traj_base = generate(base)
    traj_shifted = generate(shifted)
    assert [i for i, _ in traj_base.ramps] == [i for i, _ in traj_shifted.ramps]
    for index, _ in traj_base.ramps:
        for traj, ramp, offset in (
            (traj_base, traj_base.ramps[[i for i, _ in traj_base.ramps].index(index)][1], 40.0),
            (traj_shifted, traj_shifted.ramps[[i for i, _ in traj_shifted.ramps].index(index)][1], 100.0),
        ):
            prev = traj.platforms[index]
            d = unit_direction(prev.heading)
            ridge = ramp.vertices()[0]
            exit_dist = ray_exit((prev.size[0] / 2, prev.size[1] / 2), d)
            expected = exit_dist + offset
            assert ridge[0] == pytest.approx(prev.center[0] + d[0] * expected, abs=1e-9)
            assert ridge[1] == pytest.approx(prev.center[1] + d[1] * expected, abs=1e-9)
            # The landing platform shifts with the ramp's actual world position.
            exit_x, exit_y, _ = ramp.exit_point()
            landed = landing_point(
                (exit_x, exit_y, prev.center[2]),
                ramp.exit_velocity(traj.params.ramp_entry_speed),
                prev.center[2] - traj.segments[index].drop,
            )
            landing_size = (traj.params.platform_size[0] * traj.params.landing_scale,
                            traj.params.platform_size[1] * traj.params.landing_scale, 0.0)
            landing_exit = ray_exit((landing_size[0] / 2, landing_size[1] / 2), d)
            # The landing slab is pushed past the wedge far end by
            # RAMP_EDGE_CLEARANCE when the ballistic landing point is closer.
            wedge_end = exit_dist + offset + ramp.length
            along_landed = (landed[0] - prev.center[0]) * d[0] + (landed[1] - prev.center[1]) * d[1]
            support = abs(d[0]) * landing_size[0] / 2 + abs(d[1]) * landing_size[1] / 2
            shift = (
                wedge_end + RAMP_EDGE_CLEARANCE - along_landed - landing_exit + support
            )
            nxt = traj.platforms[index + 1]
            assert nxt.center[0] == pytest.approx(
                landed[0] + d[0] * (landing_exit + shift), abs=1e-9
            )
            assert nxt.center[1] == pytest.approx(
                landed[1] + d[1] * (landing_exit + shift), abs=1e-9
            )


def test_landing_platform_is_widened() -> None:
    params = TrajectoryParams.for_preset("medium", count=12, seed=1, ramp_every=4)
    traj = generate(params)
    assert params.landing_scale >= 1.5
    for index, _ in traj.ramps:
        landing = traj.platforms[index + 1]
        assert landing.size[0] >= 1.5 * params.platform_size[0]
        assert landing.size[1] >= 1.5 * params.platform_size[1]
        assert landing.size[0] == pytest.approx(params.platform_size[0] * params.landing_scale)
        assert landing.size[1] == pytest.approx(params.platform_size[1] * params.landing_scale)
        assert landing.size[2] == pytest.approx(params.platform_size[2])
        # Neighbouring ordinary platforms keep the base footprint; a push receiver
        # keeps the fixed PUSH_RECEIVER_SIZE XY footprint (its base Z thickness).
        neighbor = traj.platforms[index]
        if neighbor.index in {
            traj.segments[ascent.receiving_segment].end
            for ascent in traj.ascents
            if ascent.kind == "push"
        }:
            assert neighbor.size == (
                PUSH_RECEIVER_SIZE,
                PUSH_RECEIVER_SIZE,
                params.platform_size[2],
            )
        else:
            assert neighbor.size == params.platform_size


def test_new_param_validation() -> None:
    with pytest.raises(ValueError):
        generate(ramp_every=1)
    with pytest.raises(ValueError):
        generate(ramp_entry_offset=-1)
    with pytest.raises(ValueError):
        generate(landing_scale=0.9)
    with pytest.raises(ValueError):
        generate(max_flat_streak=0)


# --- Step 3.1b: anti-monotony ---


def test_deck_seam_check_rejects_streak_leaks() -> None:
    # A ramp at the start of a deck right after a ramp at the tail is rejected.
    ok, _, _ = _deck_state_fits([True, False], True, 0, 3)
    assert not ok
    # A flat run continuing across the seam is rejected.
    ok, _, _ = _deck_state_fits([False, False], False, 2, 3)
    assert not ok
    # A ramp at the seam breaks the flat run.
    ok, is_ramp, run = _deck_state_fits([True, False, False, False], False, 2, 3)
    assert ok and is_ramp is False and run == 3


def test_plan_decks_obey_streaks_across_seams() -> None:
    for seed in range(50):
        kinds, decks = plan_segment_kinds(23, 4, 3, random.Random(seed))
        assert len(kinds) == 23
        assert [index for deck in decks for index in deck] == list(range(23))
        for deck in decks:
            assert list(deck) == list(range(deck[0], deck[-1] + 1))
        assert not any(a and b for a, b in zip(kinds, kinds[1:]))
        run = 0
        for kind in kinds:
            run = 0 if kind else run + 1
            assert run <= 3
        # Every deck boundary is itself within the streak rules.
        for previous, current in zip(decks, decks[1:]):
            tail = previous[-1]
            head = current[0]
            assert not (kinds[tail] and kinds[head])
            trailing = 0
            for index in reversed(previous):
                if kinds[index]:
                    break
                trailing += 1
            if kinds[tail] or not kinds[head]:
                leading = 0
                for index in current:
                    if kinds[index]:
                        break
                    leading += 1
                assert trailing + leading <= 3


def test_yaw_flips_after_two_same_direction_turns() -> None:
    for seed in range(50):
        traj = generate(TrajectoryParams(count=18, seed=seed))
        signs = []
        for segment in traj.segments:
            sign = (segment.turn > 0) - (segment.turn < 0)
            if sign == 0:
                signs.append(0)
                continue
            signs.append(sign)
            if len(signs) >= 3:
                assert not (signs[-1] == signs[-2] == signs[-3]), (seed, signs)


def _min_ramps_for_streak(total: int, max_flat_streak: int) -> int:
    if total <= max_flat_streak:
        return 0
    return -(-(total - max_flat_streak) // (max_flat_streak + 1))


@pytest.mark.parametrize("preset", [Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD])
@pytest.mark.parametrize("count", [9, 24])
def test_property_anti_monotony_and_geometry(preset: Difficulty, count: int) -> None:
    for seed in range(50):
        # Stage 3.1b rules describe the single descending chain; presets now
        # enable tier waves, so pin wave_len=None to keep testing that chain.
        params = TrajectoryParams.for_preset(preset, count=count, seed=seed, wave_len=None)
        traj = generate(params)
        assert traj == generate(params)  # deterministic

        total = count - 1
        assert len(traj.platforms) == count
        assert len(traj.segments) == total
        assert [index for deck in traj.decks for index in deck] == list(range(total))
        for deck in traj.decks:
            assert 1 <= len(deck) <= DECK_MAX
        assert len(traj.decks) >= 1
        # All decks except possibly the clipped tail are within 6..8 segments.
        for deck in traj.decks[:-1]:
            assert DECK_MIN <= len(deck) <= DECK_MAX

        kinds = [segment.is_ramp for segment in traj.segments]
        ramp_indices = [index for index, ramp in traj.ramps]
        assert ramp_indices == [i for i, kind in enumerate(kinds) if kind]
        expected_ramps = max(
            total // params.ramp_every,
            _min_ramps_for_streak(total, params.max_flat_streak),
        )
        assert len(ramp_indices) == expected_ramps

        # Streak rules hold everywhere, including across deck seams.
        assert not any(a and b for a, b in zip(kinds, kinds[1:]))
        flat_run = 0
        same_sign_run = 0
        last_sign = 0
        for segment in traj.segments:
            flat_run = 0 if segment.is_ramp else flat_run + 1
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

        # No AABB overlaps anywhere; non-adjacent items keep the clearance.
        for i, platform in enumerate(traj.platforms):
            for j in range(i + 1, len(traj.platforms)):
                other = traj.platforms[j]
                assert not overlap(platform.aabb, other.aabb)
                if j >= i + 2:
                    assert min_clearance(platform.aabb, [other.aabb]) >= params.clearance
        ramp_segment_indices = set(ramp_indices)
        for segment_index, ramp in traj.ramps:
            for index, platform in enumerate(traj.platforms):
                assert not overlap(ramp.aabb, platform.aabb)
                if index not in (segment_index, segment_index + 1):
                    assert min_clearance(ramp.aabb, [platform.aabb]) >= params.clearance
        for i in range(len(traj.ramps)):
            for j in range(i + 1, len(traj.ramps)):
                a = traj.ramps[i][1].aabb
                b = traj.ramps[j][1].aabb
                assert not overlap(a, b)
                assert min_clearance(a, [b]) >= params.clearance
        assert ramp_segment_indices == {i for i, kind in enumerate(kinds) if kind}

        # Bounds cover every platform and ramp.
        for platform in traj.platforms:
            assert traj.bounds.contains(platform.aabb)
        for _, ramp in traj.ramps:
            assert traj.bounds.contains(ramp.aabb)


# --- CLI preset wiring ---


def test_cli_preset_defaults_and_backcompat(tmp_path: Path) -> None:
    # An explicit ramp_every=0 still builds the rampless map (linear at the default seed).
    assert _mask_ids(cli.build_document(5, 0, 0).dump()) == _mask_ids(linear_map(5).dump())
    assert _mask_ids(cli.build_document(5, 0, 0, "hard").dump()) == _mask_ids(linear_map(5).dump())
    default = cli.build_document(12, 1, 4)
    explicit = cli.build_document(12, 1, 4, "medium")
    assert _mask_ids(default.dump()) == _mask_ids(explicit.dump())
    easy = cli.build_document(12, 1, 4, "easy")
    hard = cli.build_document(12, 1, 4, "hard")
    assert _mask_ids(easy.dump()) != _mask_ids(hard.dump())

    out_a = tmp_path / "a.vmap"
    out_b = tmp_path / "b.vmap"
    argv = ["gen", "--name", "preset_t", "--seed", "3", "--count", "10", "--ramp-every", "3"]
    assert cli.main([*argv, "--preset", "easy", "--out", str(out_a)]) == 0
    assert cli.main([*argv, "--preset", "easy", "--out", str(out_b)]) == 0
    assert out_a.is_file() and _mask_ids(out_a.read_text(encoding="utf-8")) == _mask_ids(
        out_b.read_text(encoding="utf-8")
    )
    assert cli.main([*argv, "--preset", "nightmare", "--out", str(tmp_path / "c.vmap")]) == 2


def test_resolve_ramp_every_follows_the_preset() -> None:
    # None defers to the preset table; an explicit value (including 0) always wins.
    for preset in Difficulty:
        expected = int(PRESETS[preset]["ramp_every"])
        assert cli.resolve_ramp_every(None, preset.value) == expected
        assert cli.resolve_ramp_every(0, preset.value) == 0
        assert cli.resolve_ramp_every(2, preset.value) == 2
    with pytest.raises(ValueError):
        cli.resolve_ramp_every(None, "nightmare")


def _architecture_count(preset: Difficulty, count: int, seed: int, ramp_every: int) -> int:
    """Base slab, columns, rooms, supports, decor, skyline and chutes for a preset trajectory."""
    params = TrajectoryParams.for_preset(preset, count=count, seed=seed, ramp_every=ramp_every)
    trajectory = generate(params)
    architecture = architecture_boxes(trajectory)
    base = architecture[0]
    base_top = base.center[2] + base.size[2] / 2.0
    return (
        len(architecture)
        + len(zone_boxes(trajectory))
        + len(room_supports(trajectory))
        + len(decor_pieces(trajectory, base_top))
        + len(skyline_boxes(trajectory, base, seed))
        + len(push_pad_boxes(trajectory))
        # Each chute is emitted as three separate world meshes.
        + 3 * len(trajectory.chutes)
    )


def test_build_document_default_uses_the_preset_density() -> None:
    medium_every = int(PRESETS[Difficulty.MEDIUM]["ramp_every"])
    default = cli.build_document(13, 1)
    explicit = cli.build_document(13, 1, medium_every, "medium")
    assert _mask_ids(default.dump()) == _mask_ids(explicit.dump())
    # Medium: 12 segments / 4 -> 3 ramps, plus the base slab and support columns.
    assert len(default.world_meshes()) == 13 + 3 + _architecture_count(
        Difficulty.MEDIUM, 13, 1, medium_every
    )

    # An explicit 0 disables ramps even though the preset carries a density.
    for preset in Difficulty:
        rampless = cli.build_document(13, 1, 0, preset.value)
        assert len(rampless.world_meshes()) == 13 + _architecture_count(preset, 13, 1, 0)

    # An explicit value overrides the preset density.
    easy_preset = cli.build_document(13, 1, None, "easy")
    easy_override = cli.build_document(13, 1, 3, "easy")
    # Easy: 12 segments / 5 -> 2 ramps (preset) vs 12 / 3 -> 4 ramps (override).
    assert len(easy_preset.world_meshes()) == 13 + 2 + _architecture_count(
        Difficulty.EASY, 13, 1, 5
    )
    assert len(easy_override.world_meshes()) == 13 + 4 + _architecture_count(
        Difficulty.EASY, 13, 1, 3
    )
    assert _mask_ids(easy_preset.dump()) != _mask_ids(easy_override.dump())


def test_cli_gen_ramp_every_defaults_and_overrides(tmp_path: Path) -> None:
    base = ["gen", "--name", "ramp_t", "--seed", "1", "--count", "13", "--preset", "hard"]
    default_out = tmp_path / "default.vmap"
    explicit_out = tmp_path / "explicit.vmap"
    rampless_out = tmp_path / "rampless.vmap"

    assert cli.main([*base, "--out", str(default_out)]) == 0
    hard_every = str(int(PRESETS[Difficulty.HARD]["ramp_every"]))
    assert cli.main([*base, "--ramp-every", hard_every, "--out", str(explicit_out)]) == 0
    # Omitting --ramp-every is the same as passing the preset's own density.
    assert _mask_ids(default_out.read_text(encoding="utf-8")) == _mask_ids(
        explicit_out.read_text(encoding="utf-8")
    )

    assert cli.main([*base, "--ramp-every", "0", "--out", str(rampless_out)]) == 0
    rampless_text = rampless_out.read_text(encoding="utf-8")
    assert _mask_ids(rampless_text) == _mask_ids(cli.build_document(13, 1, 0, "hard").dump())
    assert _mask_ids(rampless_text) != _mask_ids(default_out.read_text(encoding="utf-8"))
