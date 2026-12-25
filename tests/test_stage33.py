"""Stage 3.3: straight first hop, surf-ramp edge clearance and support structures."""

from __future__ import annotations

import random

import pytest

from bhop_gen.geometry.aabb import Aabb, overlap
from bhop_gen.geometry.mesh import mesh_world_aabb
from bhop_gen.geometry.trajectory import (
    DEFAULT_FIRST_GAP_MAX,
    DEFAULT_FIRST_GAP_MIN,
    DEFAULT_WAVE_LEN,
    PRESETS,
    RAMP_EDGE_CLEARANCE,
    Difficulty,
    TrajectoryParams,
    _xy_footprints_overlap,
    _z_gap,
    generate,
    max_gap_for,
    plan_segment_kinds,
    ray_exit,
    unit_direction,
)
from bhop_gen.layouts import (
    BASE_SLAB_MARGIN,
    BASE_SLAB_SLAB_CLEARANCE,
    COLUMN_MIN_HEIGHT,
    COLUMN_MIN_SIZE,
    ROOM_FLOOR,
    ROOM_POST_INSET,
    ROOM_POST_SIZE,
    ROOM_SUPPORT_MARGIN,
    architecture_boxes,
    base_slab,
    column_at,
    decor_pieces,
    finish_zone,
    linear_map,
    room_outer_aabb,
    room_supports,
    safety_trigger,
    secret_zones,
    skyline_boxes,
    support_columns,
    teleport_volumes,
    trajectory_map,
    zone_boxes,
)
from bhop_gen.layouts.architecture import _column_blocks_route

# --- Fix 1: the first hop is a straight, short, non-climbing warm-up ---------


def _wave_params(preset: Difficulty, ascent: str, seed: int, count: int = 25):
    return TrajectoryParams.for_preset(
        preset, count=count, seed=seed, wave_len=DEFAULT_WAVE_LEN, ascent=ascent
    )


@pytest.mark.parametrize("preset", [Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD])
@pytest.mark.parametrize("wave_len", [None, DEFAULT_WAVE_LEN])
def test_first_hop_is_a_straight_short_warmup(preset: Difficulty, wave_len) -> None:
    for seed in range(50):
        params = TrajectoryParams.for_preset(preset, count=25, seed=seed, wave_len=wave_len)
        traj = generate(params)
        first = traj.segments[0]
        assert first.turn == 0.0
        assert not first.is_ramp
        assert first.drop >= 0.0  # delta_z <= 0: the next platform is not higher
        assert DEFAULT_FIRST_GAP_MIN <= first.gap <= DEFAULT_FIRST_GAP_MAX
        assert first.gap <= max_gap_for(first.drop, params.gap[1])
        assert traj.platforms[1].center[2] <= traj.platforms[0].center[2]
        assert 0 not in {index for index, _ in traj.ramps}


def test_deck_planner_never_puts_a_ramp_on_segment_zero() -> None:
    for seed in range(50):
        for ramp_every in (2, 4):
            kinds, _ = plan_segment_kinds(23, ramp_every, 3, random.Random(seed))
            assert kinds[0] is False


# --- Fix 2: surf-ramp length and edge clearance ------------------------------


def test_ramp_length_default_is_512() -> None:
    assert TrajectoryParams().ramp_length == 512.0
    for preset in Difficulty:
        assert PRESETS[preset]["ramp_length"] == 512.0


def test_first_gap_max_must_be_positive() -> None:
    with pytest.raises(ValueError):
        generate(first_gap_max=0.0)
    with pytest.raises(ValueError):
        generate(first_gap_max=-1.0)


@pytest.mark.parametrize("preset", [Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD])
def test_ramp_entry_gap_and_edge_clearance(preset: Difficulty) -> None:
    for seed in range(20):
        params = TrajectoryParams.for_preset(preset, count=25, seed=seed)
        traj = generate(params)
        for segment_index, ramp in traj.ramps:
            prev = traj.platforms[segment_index]
            nxt = traj.platforms[segment_index + 1]
            d = unit_direction(prev.heading)
            exit_dist = ray_exit((prev.size[0] / 2, prev.size[1] / 2), d)

            # Entry: the wedge ridge starts ramp_entry_offset past the entry edge.
            ridge_start = ramp.vertices()[0]
            entry_gap = (
                (ridge_start[0] - prev.center[0]) * d[0]
                + (ridge_start[1] - prev.center[1]) * d[1]
                - exit_dist
            )
            assert entry_gap == pytest.approx(params.ramp_entry_offset, abs=1e-9)
            # The wedge never sits under the entry slab: their XY footprints
            # are disjoint, so there is nothing to pinch it against.
            assert not _xy_footprints_overlap(ramp.aabb, prev.aabb)

            # Landing: the leading edge clears the wedge far end.
            wedge_end = exit_dist + params.ramp_entry_offset + params.ramp_length
            corners = [
                (x, y)
                for x in (nxt.aabb.min[0], nxt.aabb.max[0])
                for y in (nxt.aabb.min[1], nxt.aabb.max[1])
            ]
            leading = min(
                (c[0] - prev.center[0]) * d[0] + (c[1] - prev.center[1]) * d[1]
                for c in corners
            )
            assert leading - wedge_end >= RAMP_EDGE_CLEARANCE - 1e-6

            # Where the wedge AABB overlaps a neighbour in XY the vertical air
            # between them keeps RAMP_EDGE_CLEARANCE.
            for slab in (prev.aabb, nxt.aabb):
                if not _xy_footprints_overlap(ramp.aabb, slab):
                    continue
                assert _z_gap(ramp.aabb, slab) >= RAMP_EDGE_CLEARANCE - 1e-6


# --- Fix 3: support columns and the base slab --------------------------------


def test_columns_reach_the_base_slab_top() -> None:
    # Waves off: no push shafts, so every start/checkpoint column is a full pillar.
    params = TrajectoryParams(count=25, seed=0, checkpoint_every=(6, 8), ramp_every=4)
    traj = generate(params)
    volumes = teleport_volumes(traj)
    base = base_slab(traj, volumes)
    assert base is not None
    base_top = base.center[2] + base.size[2] / 2.0
    columns = dict(support_columns(traj, base_top))
    expected_indices = set(traj.checkpoints) | {0}
    if traj.finish_platform is not None:
        expected_indices.add(traj.finish_platform)
    assert set(columns) == expected_indices
    for index, column in columns.items():
        platform = traj.platforms[index]
        assert column.center[0] == pytest.approx(platform.aabb.center[0], abs=1e-9)
        assert column.center[1] == pytest.approx(platform.aabb.center[1], abs=1e-9)
        assert column.center[2] + column.size[2] / 2.0 == pytest.approx(
            platform.aabb.min[2], abs=1e-9
        )
        assert column.center[2] - column.size[2] / 2.0 == pytest.approx(base_top, abs=1e-9)
        assert column.size[0] == column.size[1]
        assert column.size[0] >= COLUMN_MIN_SIZE


def _rooms(traj):
    rooms = []
    finish = finish_zone(traj)
    if finish is not None:
        rooms.append(finish.room)
    rooms.extend(zone.room for zone in secret_zones(traj))
    return tuple(rooms)


def _slab_footprint(traj):
    footprint = traj.bounds.expanded(BASE_SLAB_MARGIN)
    for room in _rooms(traj):
        footprint = footprint.union(room_outer_aabb(room).expanded(ROOM_SUPPORT_MARGIN))
    return footprint


def test_base_slab_sits_below_the_lowest_teleport_slab() -> None:
    for preset in Difficulty:
        for seed in range(10):
            params = TrajectoryParams.for_preset(preset, count=25, seed=seed)
            traj = generate(params)
            volumes = teleport_volumes(traj)
            base = base_slab(traj, volumes)
            assert base is not None
            base_top = base.center[2] + base.size[2] / 2.0
            lowest_slab_bottom = min(
                volume.box.center[2] - volume.box.size[2] / 2.0 for volume in volumes
            )
            assert base_top <= lowest_slab_bottom - BASE_SLAB_SLAB_CLEARANCE + 1e-9
            footprint = _slab_footprint(traj)
            assert base.size[0] == pytest.approx(footprint.size[0])
            assert base.size[1] == pytest.approx(footprint.size[1])
            assert base.center[0] == pytest.approx(footprint.center[0])
            assert base.center[1] == pytest.approx(footprint.center[1])


def test_base_slab_without_rooms_is_the_bounds_rectangle() -> None:
    for preset in Difficulty:
        for seed in range(10):
            traj = generate(
                TrajectoryParams.for_preset(
                    preset, count=25, seed=seed, finish=False, secrets_count=0
                )
            )
            assert _rooms(traj) == ()
            assert room_supports(traj) == ()
            base = base_slab(traj)
            assert base is not None
            bounds = traj.bounds
            assert base.size[0] == pytest.approx(bounds.size[0] + 2.0 * BASE_SLAB_MARGIN)
            assert base.size[1] == pytest.approx(bounds.size[1] + 2.0 * BASE_SLAB_MARGIN)
            assert base.center[0] == pytest.approx(bounds.center[0])
            assert base.center[1] == pytest.approx(bounds.center[1])


def test_base_slab_covers_every_room_footprint() -> None:
    for preset in Difficulty:
        for seed in range(10):
            traj = generate(TrajectoryParams.for_preset(preset, count=25, seed=seed))
            rooms = _rooms(traj)
            assert rooms
            base = base_slab(traj)
            assert base is not None
            low_x = base.center[0] - base.size[0] / 2.0
            low_y = base.center[1] - base.size[1] / 2.0
            high_x = base.center[0] + base.size[0] / 2.0
            high_y = base.center[1] + base.size[1] / 2.0
            for room in rooms:
                outer = room_outer_aabb(room)
                assert low_x <= outer.center[0] - outer.size[0] / 2.0 - ROOM_SUPPORT_MARGIN + 1e-6
                assert high_x >= outer.center[0] + outer.size[0] / 2.0 + ROOM_SUPPORT_MARGIN - 1e-6
                assert low_y <= outer.center[1] - outer.size[1] / 2.0 - ROOM_SUPPORT_MARGIN + 1e-6
                assert high_y >= outer.center[1] + outer.size[1] / 2.0 + ROOM_SUPPORT_MARGIN - 1e-6


def test_room_supports_stand_between_floor_and_slab() -> None:
    half = ROOM_POST_SIZE / 2.0
    for preset in Difficulty:
        for seed in range(10):
            traj = generate(TrajectoryParams.for_preset(preset, count=25, seed=seed))
            rooms = _rooms(traj)
            base = base_slab(traj)
            assert base is not None
            base_top = base.center[2] + base.size[2] / 2.0
            supports = room_supports(traj, base_top)
            assert len(supports) == 4 * len(rooms) >= 4
            base_box = Aabb.from_center_size(base.center, base.size)
            for room in rooms:
                outer = room_outer_aabb(room)
                posts = [
                    post
                    for post in supports
                    if abs(post.center[0] - outer.center[0]) <= outer.size[0] / 2.0
                    and abs(post.center[1] - outer.center[1]) <= outer.size[1] / 2.0
                ]
                assert len(posts) == 4
                corners = set()
                for post in posts:
                    # Each post is a square corner pillar inset inside the
                    # room's outer footprint, from floor underside to slab top.
                    assert post.size[0] == pytest.approx(ROOM_POST_SIZE, abs=1e-9)
                    assert post.size[1] == pytest.approx(ROOM_POST_SIZE, abs=1e-9)
                    top = post.center[2] + post.size[2] / 2.0
                    bottom = post.center[2] - post.size[2] / 2.0
                    assert top == pytest.approx(room.interior.min[2] - ROOM_FLOOR, abs=1e-9)
                    assert bottom == pytest.approx(base_top, abs=1e-9)
                    assert post.size[2] >= COLUMN_MIN_HEIGHT
                    low_x = post.center[0] - half
                    high_x = post.center[0] + half
                    low_y = post.center[1] - half
                    high_y = post.center[1] + half
                    assert outer.min[0] + ROOM_POST_INSET - 1e-6 <= low_x
                    assert high_x <= outer.max[0] - ROOM_POST_INSET + 1e-6
                    assert outer.min[1] + ROOM_POST_INSET - 1e-6 <= low_y
                    assert high_y <= outer.max[1] - ROOM_POST_INSET + 1e-6
                    assert base_box.min[0] <= low_x + 1e-6
                    assert high_x <= base_box.max[0] + 1e-6
                    assert base_box.min[1] <= low_y + 1e-6
                    assert high_y <= base_box.max[1] + 1e-6
                    corners.add(
                        (
                            post.center[0] < outer.center[0],
                            post.center[1] < outer.center[1],
                        )
                    )
                assert corners == {(True, True), (True, False), (False, True), (False, False)}


def test_room_supports_never_intersect_any_trigger() -> None:
    from bhop_gen.kv3 import Element

    def entity_aabb(entity: Element) -> Aabb:
        children = entity.get("children")
        assert isinstance(children, list) and len(children) == 1
        low, high = mesh_world_aabb(children[0])
        return Aabb(low, high)

    for preset in Difficulty:
        for seed in range(10):
            traj = generate(TrajectoryParams.for_preset(preset, count=25, seed=seed))
            document = trajectory_map(traj)
            supports = [
                Aabb.from_center_size(box.center, box.size)
                for box in room_supports(traj)
            ]
            assert supports
            triggers = [
                entity_aabb(entity)
                for kind in ("trigger_teleport", "trigger_push")
                for entity in document.entities(kind)
            ]
            assert triggers
            # The whole-map safety trigger spans the base slab, so the posts
            # stand inside that one invisible volume (like the columns do).
            safety = safety_trigger(traj)
            assert safety is not None
            safety_box = Aabb.from_box(safety.box)
            emitted = [
                trigger
                for trigger in triggers
                if trigger.min != pytest.approx(safety_box.min, abs=1e-3)
                or trigger.max != pytest.approx(safety_box.max, abs=1e-3)
            ]
            assert len(emitted) == len(triggers) - 1
            for support in supports:
                assert overlap(support, safety_box)
                for trigger in emitted:
                    assert not overlap(support, trigger)
            # The same holds against the planned per-tier fall slabs and the
            # finish/secret trigger volumes directly.
            for volume in teleport_volumes(traj):
                slab = Aabb.from_center_size(volume.box.center, volume.box.size)
                for support in supports:
                    assert not overlap(support, slab)
            for ascent in traj.ascents:
                if ascent.shaft_aabb is not None:
                    for support in supports:
                        assert not overlap(support, ascent.shaft_aabb)


def test_safety_trigger_covers_the_whole_base_slab() -> None:
    for preset in Difficulty:
        for seed in range(10):
            traj = generate(TrajectoryParams.for_preset(preset, count=25, seed=seed))
            base = base_slab(traj)
            safety = safety_trigger(traj)
            assert base is not None and safety is not None
            safety_box = Aabb.from_box(safety.box)
            for axis in (0, 1):
                assert safety.box.size[axis] == pytest.approx(base.size[axis])
                assert safety.box.center[axis] == pytest.approx(base.center[axis])
            # Every room footprint (the strip beside the playable bounds) is
            # inside the trigger in XY; some rooms were outside the old one.
            playable = traj.bounds.expanded(BASE_SLAB_MARGIN)
            footprints = [room_outer_aabb(room) for room in _rooms(traj)]
            assert all(_xy_inside(safety_box, footprint) for footprint in footprints)
            assert any(not _xy_inside(playable, footprint) for footprint in footprints)


def _xy_inside(outer: Aabb, inner: Aabb) -> bool:
    """``inner`` lies within ``outer`` on the X/Y axes (Z ignored)."""
    return (
        outer.min[0] <= inner.min[0] + 1e-6
        and outer.min[1] <= inner.min[1] + 1e-6
        and outer.max[0] >= inner.max[0] - 1e-6
        and outer.max[1] >= inner.max[1] - 1e-6
    )


def test_architecture_clears_solids_and_shafts() -> None:
    for preset in Difficulty:
        for seed in range(10):
            params = TrajectoryParams.for_preset(preset, count=25, seed=seed)
            traj = generate(params)
            volumes = teleport_volumes(traj)
            base = base_slab(traj, volumes)
            assert base is not None
            base_top = base.center[2] + base.size[2] / 2.0
            solids = [platform.aabb for platform in traj.platforms]
            solids.extend(ramp.aabb for _, ramp in traj.ramps)
            shafts = [ascent.shaft_aabb for ascent in traj.ascents if ascent.shaft_aabb]
            base_box = Aabb.from_center_size(base.center, base.size)
            for solid in solids + shafts:
                assert not overlap(base_box, solid)
            columns = dict(support_columns(traj, base_top))
            # Platform 0 gets a column unless a later hop corridor crosses it;
            # a checkpoint only loses its column for the same route-blocking or
            # push-shaft reasons.
            if 0 not in columns:
                obstacles = (
                    [platform.aabb for platform in traj.platforms[1:]]
                    + [ramp.aabb for _, ramp in traj.ramp_solids]
                    + shafts
                    + [secret.box for secret in traj.secrets]
                )
                candidate = column_at(traj.platforms[0].aabb, base_top, obstacles)
                assert candidate is not None
                assert _column_blocks_route(Aabb.from_box(candidate), traj)
            for index, column in columns.items():
                box = Aabb.from_center_size(column.center, column.size)
                assert box.max[2] == pytest.approx(traj.platforms[index].aabb.min[2], abs=1e-9)
                assert box.min[2] >= base_top - 1e-9
                for solid in solids + shafts:
                    assert not overlap(box, solid)


def test_columns_never_pierce_a_push_shaft() -> None:
    # Push waves: the receiver sits directly above its own shaft, so its column
    # is dropped; every surviving column still stops at a shaft top.
    for preset in (Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD):
        for seed in range(10):
            params = _wave_params(preset, "push", seed)
            traj = generate(params)
            volumes = teleport_volumes(traj)
            base = base_slab(traj, volumes)
            assert base is not None
            base_top = base.center[2] + base.size[2] / 2.0
            shafts = [ascent.shaft_aabb for ascent in traj.ascents if ascent.shaft_aabb]
            assert shafts, "push waves must reserve at least one shaft"
            columns = dict(support_columns(traj, base_top))
            for index, column in columns.items():
                box = Aabb.from_center_size(column.center, column.size)
                for shaft in shafts:
                    assert not overlap(box, shaft)


def test_column_at_is_reusable_for_the_finish_platform() -> None:
    box = Aabb.from_center_size((0.0, 0.0, 1000.0), (512.0, 512.0, 64.0))
    column = column_at(box, 0.0)
    assert column is not None
    assert column.center == pytest.approx((0.0, 0.0, 484.0))
    assert column.size == pytest.approx((256.0, 256.0, 968.0))
    # Too little headroom above the base slab -> no column.
    assert column_at(box, box.min[2] - COLUMN_MIN_HEIGHT / 2.0) is None


def test_trajectory_map_emits_the_architecture() -> None:
    traj = generate(count=8, seed=1)
    document = trajectory_map(traj)
    architecture = architecture_boxes(traj)
    supports = room_supports(traj)
    assert len(architecture) == 3  # base slab + start + finish columns
    assert len(supports) == 4 * len(_rooms(traj)) >= 4
    base = architecture[0]
    base_top = base.center[2] + base.size[2] / 2.0
    assert len(document.world_meshes()) == (
        len(traj.platforms)
        + len(traj.ramps)
        + len(architecture)
        + len(zone_boxes(traj))
        + len(supports)
        + len(decor_pieces(traj, base_top))
        + len(skyline_boxes(traj, base, 0))
    )


def test_linear_map_has_no_architecture() -> None:
    assert len(linear_map(5).world_meshes()) == 5
