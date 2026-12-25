"""Tests for the U-shaped chute descent (geometry, physics, planning).

Covers ``geometry/chute.py`` (three straight inclined brushes: flat floor and
two vertical side walls, exit point/velocity), the trajectory placement and
validator, and ``geometry/trajectory/plan_kinds.py::_plan_chutes`` (the rare
chute variant drawn from its own ``random.Random(f"chute:{seed}")`` stream).
"""

from __future__ import annotations

import random
from dataclasses import replace
from math import atan2, cos, degrees, dist, hypot, radians, sin, sqrt, tan

import pytest

from bhop_gen.cli import build_trajectory
from bhop_gen.geometry import (
    CHUTE_DROP,
    CHUTE_ENTRY_LIP,
    CHUTE_EXIT_CLEARANCE,
    CHUTE_EXIT_DROP,
    CHUTE_FLOOR_THICKNESS,
    CHUTE_FLOOR_WIDTH,
    CHUTE_LENGTH,
    CHUTE_PITCH_DEG,
    CHUTE_WALL_HEIGHT,
    CHUTE_WALL_THICKNESS,
    CHUTE_WIDTH,
    Chute,
    build_chute,
)
from bhop_gen.geometry.aabb import Aabb
from bhop_gen.geometry.ballistics import RAMP_LANDING_MARGIN, SV_GRAVITY
from bhop_gen.geometry.mesh import _vec3, mesh_world_aabb
from bhop_gen.geometry.ramps import PITCH_MAX, PITCH_MIN, SurfRamp, landing_point
from bhop_gen.geometry.reachability import check_trajectory
from bhop_gen.geometry.reachability.check_chutes import CHUTE_EXIT_SPEED_MAX
from bhop_gen.geometry.trajectory import (
    Trajectory,
    TrajectoryParams,
    _draw_spawn_count,
    _flatten_tier_plan,
    _plan_checkpoints,
    _plan_wave_kinds,
    _plan_wave_tiers,
    generate,
)
from bhop_gen.geometry.trajectory import waves as _waves
from bhop_gen.geometry.trajectory.plan_kinds import CHUTE_PROB, _plan_chutes
from bhop_gen.layouts import (
    architecture_boxes,
    decor_pieces,
    push_pad_boxes,
    room_supports,
    skyline_boxes,
    trajectory_map,
    zone_boxes,
)

# --- geometry ---------------------------------------------------------------


def test_u_geometry_constants_and_three_brushes() -> None:
    assert CHUTE_FLOOR_WIDTH == 112.0
    assert CHUTE_WALL_HEIGHT == 56.0
    assert CHUTE_WALL_THICKNESS == 16.0
    assert CHUTE_FLOOR_THICKNESS == 16.0
    assert CHUTE_WIDTH == pytest.approx(112.0 + 2.0 * 16.0)
    assert CHUTE_WALL_HEIGHT == pytest.approx(56.0)
    assert CHUTE_ENTRY_LIP == 0.0
    assert 22.0 <= CHUTE_PITCH_DEG <= 25.0
    assert CHUTE_PITCH_DEG == pytest.approx(degrees(atan2(CHUTE_DROP, CHUTE_LENGTH)))
    assert CHUTE_LENGTH * tan(radians(CHUTE_PITCH_DEG)) == pytest.approx(CHUTE_DROP, abs=1e-6)

    chute = build_chute((0.0, 0.0, 0.0), (1.0, 0.0))
    assert chute.entry == pytest.approx((0.0, 0.0, 0.0))
    assert chute.extent == pytest.approx(CHUTE_LENGTH)
    assert chute.pitch_deg == pytest.approx(CHUTE_PITCH_DEG)
    assert chute.slope_length == pytest.approx(hypot(CHUTE_LENGTH, CHUTE_DROP))
    assert [brush.role for brush in chute.brushes] == ["floor", "wall_left", "wall_right"]
    assert chute.floor == chute.brushes[0]
    assert chute.walls == chute.brushes[1:]
    assert len(chute.brushes) == 3

    ex, ey, ez = chute.exit_point()
    assert (ex, ey, ez) == pytest.approx((CHUTE_LENGTH, 0.0, -CHUTE_DROP))
    assert chute.exit_origin() == chute.exit_point()

    floor, left, right = chute.brushes
    for brush in chute.brushes:
        assert brush.along == pytest.approx((CHUTE_LENGTH, 0.0, -CHUTE_DROP))
        assert brush.along[2] / brush.along[0] == pytest.approx(-tan(radians(chute.pitch_deg)))
        assert brush.lateral[2] == 0.0
        assert brush.vertical == pytest.approx((0.0, 0.0, brush.vertical[2]))

    assert floor.lateral == pytest.approx((0.0, CHUTE_FLOOR_WIDTH, 0.0))
    assert floor.vertical == pytest.approx((0.0, 0.0, CHUTE_FLOOR_THICKNESS))
    assert floor.center == pytest.approx((CHUTE_LENGTH / 2.0, 0.0,
                                          -CHUTE_DROP / 2.0 - CHUTE_FLOOR_THICKNESS / 2.0))
    for wall, offset in ((left, 64.0), (right, -64.0)):
        assert wall.lateral == pytest.approx((0.0, CHUTE_WALL_THICKNESS, 0.0))
        assert wall.vertical == pytest.approx((0.0, 0.0, CHUTE_WALL_HEIGHT))
        assert wall.center[1] == pytest.approx(offset)
        assert wall.center[2] == pytest.approx(-CHUTE_DROP / 2.0 + CHUTE_WALL_HEIGHT / 2.0)
        assert abs(wall.center[1]) == pytest.approx((CHUTE_FLOOR_WIDTH + CHUTE_WALL_THICKNESS) / 2.0)

    # The floor top follows the entry/exit line; wall bottoms sit on floor edges.
    floor_z = [v[2] for v in floor.vertices()]
    assert min(floor_z) == pytest.approx(-CHUTE_DROP - CHUTE_FLOOR_THICKNESS)
    assert max(floor_z) == pytest.approx(CHUTE_ENTRY_LIP + 0.0)
    entry_top = [v for v in floor.vertices() if v[0] == pytest.approx(0.0)
                 and v[2] == pytest.approx(0.0)]
    exit_top = [v for v in floor.vertices() if v[0] == pytest.approx(CHUTE_LENGTH)
                and v[2] == pytest.approx(-CHUTE_DROP)]
    assert len(entry_top) == 2 and len(exit_top) == 2
    for wall in chute.walls:
        entry_z = [v[2] for v in wall.vertices() if v[0] == pytest.approx(0.0)]
        exit_z = [v[2] for v in wall.vertices() if v[0] == pytest.approx(CHUTE_LENGTH)]
        assert min(entry_z) == pytest.approx(0.0)
        assert max(entry_z) == pytest.approx(CHUTE_WALL_HEIGHT)
        assert min(exit_z) == pytest.approx(-CHUTE_DROP)
        assert max(exit_z) == pytest.approx(-CHUTE_DROP + CHUTE_WALL_HEIGHT)

    assert chute.aabb == Aabb(
        (0.0, -CHUTE_WIDTH / 2.0, -CHUTE_DROP - CHUTE_FLOOR_THICKNESS),
        (CHUTE_LENGTH, CHUTE_WIDTH / 2.0, CHUTE_WALL_HEIGHT),
    )
    assert [coord for point in chute.footprint for coord in point] == pytest.approx([
        0.0,
        CHUTE_WIDTH / 2.0,
        0.0,
        -CHUTE_WIDTH / 2.0,
        CHUTE_LENGTH,
        -CHUTE_WIDTH / 2.0,
        CHUTE_LENGTH,
        CHUTE_WIDTH / 2.0,
    ])


def test_chute_footprint_queries() -> None:
    chute = build_chute((0.0, 0.0, 0.0), (1.0, 0.0))
    touching = Aabb((-100.0, -100.0, -50.0), (0.0, 100.0, 50.0))
    assert not chute.footprint_overlaps(touching)
    assert chute.footprint_distance(touching) == pytest.approx(0.0)
    inside = Aabb((100.0, -10.0, -300.0), (500.0, 10.0, 100.0))
    assert chute.footprint_overlaps(inside)
    assert chute.footprint_distance(inside) == pytest.approx(0.0)
    ahead = Aabb((CHUTE_LENGTH + 10.0, -10.0, -50.0),
                 (CHUTE_LENGTH + 30.0, 10.0, 50.0))
    assert not chute.footprint_overlaps(ahead)
    assert chute.footprint_distance(ahead) == pytest.approx(10.0)


def test_chute_travel_heading_90() -> None:
    chute = Chute(entry=(0.0, 0.0, 0.0), heading=90.0)
    assert chute.travel == pytest.approx((0.0, 1.0))
    assert chute.exit_point() == pytest.approx((0.0, CHUTE_LENGTH, -CHUTE_DROP))


def test_pitch_zero_identity_and_pitched_rigid_vertices() -> None:
    kwargs = dict(
        center=(100.0, 50.0, 20.0),
        length=200.0,
        base_width=128.0,
        slope_deg=50.0,
        heading=37.0,
        side=1,
    )
    flat = SurfRamp(**kwargs)
    cx, cy, cz = kwargs["center"]
    bx, by = flat.base_dir
    rx, ry = flat.ridge_dir
    half_w, half_l, half_h = 64.0, 100.0, flat.height / 2.0

    def legacy(base_scale: float, ridge_offset: float, z_offset: float):
        return (
            cx + bx * base_scale + rx * ridge_offset,
            cy + by * base_scale + ry * ridge_offset,
            cz + z_offset,
        )

    expected = (
        legacy(-half_w, -half_l, half_h),
        legacy(-half_w, half_l, half_h),
        legacy(half_w, -half_l, -half_h),
        legacy(half_w, half_l, -half_h),
        legacy(-half_w, -half_l, half_h - flat.height),
        legacy(-half_w, half_l, half_h - flat.height),
    )
    assert [coord for vertex in flat.vertices() for coord in vertex] == pytest.approx(
        [coord for vertex in expected for coord in vertex]
    )

    pitched = replace(flat, pitch_deg=12.0)
    p = radians(pitched.pitch_deg)
    ridge_start, ridge_end = pitched.vertices()[:2]
    run = dist(ridge_start[:2], ridge_end[:2])
    assert run == pytest.approx(pitched.length * cos(p))
    assert ridge_start[2] - ridge_end[2] == pytest.approx(run * tan(p))
    assert ridge_start[2] - ridge_end[2] == pytest.approx(pitched.length * sin(p))
    # Rigid pitch: the four face corners keep every pairwise distance and
    # distance to the centre.  The two foot corners are vertical drops below
    # the ridge tops by spec, so they do not rotate rigidly.
    flat_vertices, pitched_vertices = flat.vertices(), pitched.vertices()
    for i in range(4):
        assert dist(pitched_vertices[i], kwargs["center"]) == pytest.approx(
            dist(flat_vertices[i], kwargs["center"])
        )
        for j in range(i + 1, 4):
            assert dist(pitched_vertices[i], pitched_vertices[j]) == pytest.approx(
                dist(flat_vertices[i], flat_vertices[j])
            )
    for foot, ridge_top in zip(pitched_vertices[4:], pitched_vertices[:2]):
        assert foot[:2] == pytest.approx(ridge_top[:2])
        assert foot[2] == pytest.approx(ridge_top[2] - pitched.height)


def test_surf_ramp_pitch_validation_errors() -> None:
    base = SurfRamp(center=(0.0, 0.0, 0.0), length=100.0, base_width=128.0,
                    slope_deg=50.0, heading=0.0, side=1)
    SurfRamp(center=(0.0, 0.0, 0.0), length=100.0, base_width=128.0,
             slope_deg=50.0, heading=0.0, side=1, pitch_deg=PITCH_MIN)
    SurfRamp(center=(0.0, 0.0, 0.0), length=100.0, base_width=128.0,
             slope_deg=50.0, heading=0.0, side=1, pitch_deg=PITCH_MAX)
    with pytest.raises(ValueError):
        replace(base, pitch_deg=PITCH_MAX + 1.0)
    with pytest.raises(ValueError):
        replace(base, pitch_deg=PITCH_MIN - 1.0)


# --- physics ----------------------------------------------------------------


def test_chute_exit_velocity_full_drop() -> None:
    entry_speed = 315.0
    chute = build_chute((0.0, 0.0, 0.0), (1.0, 0.0))
    pitch = radians(chute.pitch_deg)
    v_in = entry_speed * cos(pitch)
    v_out = sqrt(v_in * v_in + 2.0 * SV_GRAVITY * CHUTE_DROP)

    vx, vy, vz = chute.exit_velocity(entry_speed)
    assert vx == pytest.approx(v_out * cos(pitch))
    assert vy == pytest.approx(0.0)
    assert vz == pytest.approx(-v_out * sin(pitch))
    assert chute.exit_speed(entry_speed) == pytest.approx(vx)


def test_chute_exit_speed_across_presets_and_cap() -> None:
    chute = build_chute((0.0, 0.0, 0.0), (1.0, 0.0))
    speeds = [chute.exit_speed(speed) for speed in (245.0, 275.0, 315.0)]
    assert all(604.0 <= speed <= 648.0 for speed in speeds), speeds
    assert 665.0 <= chute.exit_speed(380.0) <= 680.0
    assert CHUTE_EXIT_SPEED_MAX == 660.0


# --- validate ---------------------------------------------------------------


def test_chute_validate_rejects_bad_inputs() -> None:
    with pytest.raises(ValueError):
        build_chute((0.0, 0.0, 0.0), (2.0, 0.0))
    with pytest.raises(ValueError):
        Chute(entry=(float("nan"), 0.0, 0.0), heading=0.0)
    with pytest.raises(ValueError):
        Chute(entry=(0.0, 0.0, 0.0), heading=float("inf"))


# --- planner ----------------------------------------------------------------


def _planned_plan(params: TrajectoryParams) -> tuple[tuple[bool, ...], tuple[object, ...]]:
    """Replay the wave plan exactly as ``waves._generate_waves`` builds it."""
    rng = random.Random(params.seed)
    _draw_spawn_count(params, rng)
    _plan_checkpoints(params, rng)
    total = params.count - 1
    plans = _plan_wave_tiers(total, params, rng)
    specs, _ = _flatten_tier_plan(plans, params)
    kinds, _ = _plan_wave_kinds(total, params, specs, rng)
    return kinds, specs


def test_plan_chutes_statistics_and_rules() -> None:
    assert 0.10 <= CHUTE_PROB <= 0.17

    random_total = 0
    eligible_total = 0
    for seed in range(200):
        params = TrajectoryParams.for_preset("easy", count=40, seed=seed)
        kinds, specs = _planned_plan(params)
        planned = _plan_chutes(kinds, specs, params)

        assert planned == _plan_chutes(kinds, specs, params)  # reproducible
        assert isinstance(planned, tuple)
        assert planned == tuple(sorted(planned))
        assert all(isinstance(pos, int) for pos in planned)
        assert 0 not in planned  # segment 0 is the flat warm-up hop
        for pos in planned:
            assert pos > 0
            assert kinds[pos] is False
            assert specs[pos].descent

        # Replay the random stream to isolate the random rate from the forced
        # top-tier guarantee, then check the guarantee only adds what it must.
        rng = random.Random(f"chute:{params.seed}")
        random_planned: list[int] = []
        for pos, kind in enumerate(kinds):
            if kind or pos == 0 or not specs[pos].descent:
                continue
            if rng.random() < CHUTE_PROB:
                random_planned.append(pos)
        top = max(spec.tier for spec in specs)
        expected = set(random_planned)
        expected.update(
            pos
            for pos, spec in enumerate(specs)
            if spec.tier == top
            and pos > 0
            and spec.descent
            and not kinds[pos]
            and pos not in expected
        )
        assert set(planned) == expected

        eligible = [p for p, kind in enumerate(kinds) if p > 0 and not kind and specs[p].descent]
        random_total += len(random_planned)
        eligible_total += len(eligible)

    share = random_total / eligible_total
    assert 0.10 <= share <= 0.17, f"random chute share {share:.3f} outside [0.10, 0.17]"


# --- integration ------------------------------------------------------------

INTEGRATION_PRESETS = ("medium", "hard")


def _integrated(preset: str, seed: int, count: int = 24) -> Trajectory:
    traj = build_trajectory(count=count, seed=seed, preset=preset)
    assert traj is not None
    return traj


def _near_edge_gap(chute: Chute, receiver) -> float:
    d = chute.travel
    half = (receiver.size[0] / 2.0, receiver.size[1] / 2.0)
    support = abs(d[0]) * half[0] + abs(d[1]) * half[1]
    along = ((receiver.center[0] - chute.entry[0]) * d[0]
             + (receiver.center[1] - chute.entry[1]) * d[1])
    return along - support - chute.extent


def _landing_past_near_edge(chute: Chute, receiver, params: TrajectoryParams) -> float:
    landing = landing_point(
        chute.exit_origin(),
        chute.exit_velocity(params.v_entry),
        target_z=receiver.center[2],
    )
    d = chute.travel
    distance = ((landing[0] - chute.entry[0]) * d[0]
                + (landing[1] - chute.entry[1]) * d[1])
    return distance - (chute.extent + _near_edge_gap(chute, receiver))


def test_chute_segments_align_and_validate() -> None:
    for preset in INTEGRATION_PRESETS:
        for seed in range(5):
            traj = _integrated(preset, seed)
            solids = [solid for _, solid in traj.ramp_solids]
            for index, chute in traj.chutes:
                segment = traj.segments[index]
                assert segment.is_chute, f"{preset}/{seed}: segment {index} not a chute"
                assert not segment.is_ramp, f"{preset}/{seed}: segment {index} also a ramp"
                assert segment.drop == pytest.approx(CHUTE_DROP + CHUTE_EXIT_DROP)
                receiver = traj.platforms[segment.end]
                assert receiver.center[2] == pytest.approx(
                    chute.exit_point()[2] - CHUTE_EXIT_DROP, abs=1e-6
                )
                assert _near_edge_gap(chute, receiver) == pytest.approx(
                    CHUTE_EXIT_CLEARANCE, abs=1e-3
                )
                landing_past = _landing_past_near_edge(chute, receiver, traj.params)
                assert 42.0 <= landing_past <= 55.0, (
                    f"{preset}/{seed}: landing {landing_past:.2f} u past near edge"
                )
                assert any(solid is chute for solid in solids)

            codes = [
                violation.code
                for violation in check_trajectory(traj, preset=preset).violations
                if violation.code.startswith("chute")
            ]
            assert codes == [], f"{preset}/{seed}: {codes}"


def test_chute_presets_landing_window_axis_aligned() -> None:
    chute = build_chute((0.0, 0.0, 0.0), (1.0, 0.0))
    for preset, slab in (("easy", 768.0), ("medium", 819.2), ("hard", 896.0)):
        params = TrajectoryParams.for_preset(preset, count=24, seed=0)
        near_edge = chute.extent + CHUTE_EXIT_CLEARANCE
        receiver = Aabb(
            (near_edge, -slab / 2.0, -CHUTE_DROP - CHUTE_EXIT_DROP - 64.0),
            (near_edge + slab, slab / 2.0, -CHUTE_DROP - CHUTE_EXIT_DROP),
        )
        landing = landing_point(
            chute.exit_origin(),
            chute.exit_velocity(params.v_entry),
            target_z=receiver.max[2],
        )
        assert 42.0 <= landing[0] - near_edge <= 55.0
        assert min(landing[0] - receiver.min[0], receiver.max[0] - landing[0],
                   slab / 2.0 - abs(landing[1])) >= RAMP_LANDING_MARGIN


def test_validator_flags_too_short_landing() -> None:
    traj = _integrated("medium", 0)
    assert traj.chutes
    index, chute = traj.chutes[0]
    segment = traj.segments[index]
    receiver = traj.platforms[segment.end]
    d = chute.travel
    # Push the landing slab forward along travel: the near edge closes in on the
    # ballistic landing point so it falls within RAMP_LANDING_MARGIN (and the
    # exit clearance gap is no longer CHUTE_EXIT_CLEARANCE).
    shifted = replace(
        receiver,
        center=(receiver.center[0] + d[0] * 120.0,
                receiver.center[1] + d[1] * 120.0,
                receiver.center[2]),
        aabb=Aabb.from_center_size(
            (receiver.center[0] + d[0] * 120.0,
             receiver.center[1] + d[1] * 120.0,
             receiver.center[2] - receiver.size[2] / 2.0),
            receiver.size,
        ),
    )
    platforms = tuple(
        shifted if platform.index == receiver.index else platform
        for platform in traj.platforms
    )
    broken = replace(traj, platforms=platforms)
    codes = {violation.code for violation in check_trajectory(broken, preset="medium").violations}
    assert "chute_exit_misaligned" in codes
    assert "chute_landing_margin" in codes
    assert RAMP_LANDING_MARGIN > 0.0


def test_chute_planner_absent_leaves_platforms_untouched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Count below PAIR_MIN_MAP_COUNT (24): no forced top-tier chute, so the
    # seeds below keep the empty random draw (chutes == ()) as their premise.
    for preset, seed in (("easy", 8), ("medium", 9)):
        base = _integrated(preset, seed, count=20)
        assert base.chutes == (), f"{preset}/{seed}: expected no planned chutes"
        with monkeypatch.context() as patch:
            patch.setattr(_waves, "_plan_chutes", lambda *_args, **_kwargs: ())
            patched = _integrated(preset, seed, count=20)
        assert patched.chutes == ()
        assert patched.platforms == base.platforms


def test_chute_planner_is_the_only_trigger(monkeypatch: pytest.MonkeyPatch) -> None:
    # Count below PAIR_MIN_MAP_COUNT (24): no hard top-tier chute guarantee, so
    # an empty planner means zero chutes.
    with monkeypatch.context() as patch:
        patch.setattr(_waves, "_plan_chutes", lambda *_args, **_kwargs: ())
        traj = _integrated("medium", 0, count=20)
    assert traj.chutes == ()
    assert not any(segment.is_chute for segment in traj.segments)


def test_trajectory_map_emits_three_meshes_per_chute() -> None:
    traj = _integrated("medium", 0)
    assert traj.chutes

    document = trajectory_map(traj)
    architecture = architecture_boxes(traj)
    base = architecture[0]
    base_top = base.center[2] + base.size[2] / 2.0
    # Every chute contributes three separate world meshes (floor and two walls).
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


def test_chute_planned_segment_never_sinks_the_course() -> None:
    params = TrajectoryParams.for_preset("medium", count=31, seed=6)
    traj = generate(params)

    for _, chute in traj.chutes:
        assert isinstance(chute, Chute)
    chute_indices = {index for index, _ in traj.chutes}
    for index, segment in enumerate(traj.segments):
        if segment.is_chute:
            assert index in chute_indices, f"is_chute segment {index} missing from chutes"

    codes = {
        violation.code
        for violation in check_trajectory(traj, preset="medium").violations
        if violation.code.startswith("chute")
    }
    assert codes == set(), codes


def test_chute_brush_world_aabb_matches_model() -> None:
    traj = generate(TrajectoryParams.for_preset("medium", count=24, seed=0))
    assert traj.chutes
    meshes = trajectory_map(traj).world_meshes()
    for index, chute in traj.chutes:
        entry_top = traj.platforms[index].center[2]
        landing_top = traj.platforms[index + 1].center[2]
        assert chute.exit_point()[2] == pytest.approx(landing_top + CHUTE_EXIT_DROP)
        assert chute.exit_point()[2] == pytest.approx(entry_top - CHUTE_DROP)
        for brush in chute.brushes:
            matches = [
                mesh for mesh in meshes
                if all(abs(a - b) < 1e-3 for a, b in zip(_vec3(mesh.get("origin")), brush.center))
            ]
            assert len(matches) == 1
            low, high = mesh_world_aabb(matches[0])
            box = brush.aabb
            assert [coord for point in (low, high) for coord in point] == pytest.approx(
                [coord for point in (box.min, box.max) for coord in point]
            )
            if brush.role == "floor":
                assert high[2] == pytest.approx(entry_top)
                assert high[2] - low[2] == pytest.approx(CHUTE_DROP + CHUTE_FLOOR_THICKNESS)
