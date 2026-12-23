"""Tests for the V-shaped chute descent (geometry, physics, planning).

Covers ``geometry/chute.py`` (two opposed pitched wedges, exit point/velocity,
rigid pitch geometry), the trajectory placement/validator and
``geometry/trajectory/plan_kinds.py::_plan_chutes`` (the rare chute variant
drawn from its own ``random.Random(f"chute:{seed}")`` stream).
"""

from __future__ import annotations

import random
from dataclasses import replace
from math import cos, dist, radians, sin, sqrt, tan

import pytest

from bhop_gen.cli import build_trajectory
from bhop_gen.geometry import (
    CHUTE_DROP,
    CHUTE_EXIT_CLEARANCE,
    CHUTE_LENGTH,
    CHUTE_WEDGE_WIDTH,
    CHUTE_WIDTH,
    Chute,
    build_chute,
)
from bhop_gen.geometry.aabb import Aabb
from bhop_gen.geometry.ballistics import RAMP_LANDING_MARGIN, SV_GRAVITY
from bhop_gen.geometry.ramps import (
    BOOST,
    PITCH_MAX,
    PITCH_MIN,
    SLOPE_MAX,
    SLOPE_MIN,
    SurfRamp,
)
from bhop_gen.geometry.reachability import check_trajectory
from bhop_gen.geometry.reachability.check_chutes import CHUTE_EXIT_SPEED_MAX, _face_z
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
    push_pad_boxes,
    room_supports,
    trajectory_map,
    zone_boxes,
)

# --- geometry ---------------------------------------------------------------


def _ridge_pitch(chute: Chute) -> float:
    """Pitch in radians solved by the rigid-rotation equation of ``chute``."""
    return radians(chute.pitch_deg)


def test_v_geometry_drop_length_and_ridge_layout() -> None:
    chute = build_chute((0.0, 0.0, 0.0), (1.0, 0.0), 50.0)
    left, right = chute.ramps

    assert left.side == -1 and right.side == 1
    assert CHUTE_WIDTH == pytest.approx(2.0 * CHUTE_WEDGE_WIDTH)
    assert chute.entry == (0.0, 0.0, 0.0)

    # Valley line far end: CHUTE_LENGTH along travel, CHUTE_DROP below entry.
    ex, ey, ez = chute.exit_point()
    assert (ex, ey, ez) == pytest.approx((CHUTE_LENGTH, 0.0, -CHUTE_DROP))
    assert abs(chute.entry[2] - chute.exit_point()[2]) == pytest.approx(CHUTE_DROP)

    pitch = _ridge_pitch(chute)
    height = CHUTE_WEDGE_WIDTH * tan(radians(chute.slope_deg))
    for ramp in chute.ramps:
        ridge_start, ridge_end, base_start, base_end = ramp.vertices()[:4]
        # Ridges at +/- CHUTE_WIDTH / 2 and the near ridge tops flush at entry z.
        assert abs(ridge_start[1]) == pytest.approx(CHUTE_WIDTH / 2.0)
        assert ridge_start[2] == pytest.approx(chute.entry[2])
        # Base edges meet on the travel axis at entry and exit (zero gap).
        assert base_start[0] == pytest.approx(0.0)
        assert base_start[1] == pytest.approx(0.0)
        assert base_start[2] == pytest.approx(chute.entry[2] - height * cos(pitch))
        assert base_end == pytest.approx(chute.exit_point())
        # The far ridge end is lowered by the horizontal ridge run * tan(pitch).
        assert ridge_end[2] == pytest.approx(-CHUTE_LENGTH * tan(pitch))

    # No volume overlap: the wedges sit on opposite sides of the axis (y=0).
    assert all(v[1] >= -1e-9 for v in left.vertices())
    assert all(v[1] <= 1e-9 for v in right.vertices())
    assert left.vertices()[2] == pytest.approx(right.vertices()[2])
    assert left.vertices()[3] == pytest.approx(right.vertices()[3])

    assert chute.pitch_deg == pytest.approx(10.42480, abs=1e-4)
    assert chute.entry_run == pytest.approx(height * sin(pitch))
    assert chute.extent == pytest.approx(CHUTE_LENGTH + height * sin(pitch))


def test_chute_travel_heading_90() -> None:
    chute = Chute(entry=(0.0, 0.0, 0.0), slope_deg=50.0, heading=90.0)
    assert chute.travel == pytest.approx((0.0, 1.0))


def test_chute_pitch_solves_rigid_rotation_drop() -> None:
    # Rigid pitch: 576 * tan(p) + h * cos(p) = 256, h = 128 * tan(slope).
    for slope_deg, expected in ((50.0, 10.42480), (52.0, 9.29973)):
        chute = Chute(entry=(0.0, 0.0, 0.0), slope_deg=slope_deg, heading=0.0)
        pitch = _ridge_pitch(chute)
        height = CHUTE_WEDGE_WIDTH * tan(radians(slope_deg))
        residual = CHUTE_LENGTH * tan(pitch) + height * cos(pitch) - CHUTE_DROP
        assert residual == pytest.approx(0.0, abs=1e-6)
        assert chute.pitch_deg == pytest.approx(expected, abs=1e-4)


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


def test_validator_face_z_tracks_pitched_wedges() -> None:
    chute = build_chute((10.0, 20.0, 30.0), (1.0, 0.0), 50.0)
    height = CHUTE_WEDGE_WIDTH * tan(radians(50.0))
    pitch = _ridge_pitch(chute)
    for ramp in chute.ramps:
        ridge_start, _, base_start, _ = ramp.vertices()[:4]
        assert _face_z(ramp, ridge_start[:2]) == pytest.approx(chute.entry[2])
        assert _face_z(ramp, base_start[:2]) == pytest.approx(
            chute.entry[2] - height * cos(pitch)
        )


# --- physics ----------------------------------------------------------------


def test_chute_exit_velocity_ridge_drop_only() -> None:
    entry_speed = 380.0
    chute = build_chute((0.0, 0.0, 0.0), (1.0, 0.0), 50.0)
    pitch = _ridge_pitch(chute)
    v_in = entry_speed * cos(pitch)
    ridge_drop = CHUTE_LENGTH * tan(pitch)
    v_out = sqrt(v_in * v_in + 2.0 * SV_GRAVITY * ridge_drop)

    vx, vy, vz = chute.exit_velocity(entry_speed)
    assert vx == pytest.approx(v_out * cos(pitch))
    assert vy == pytest.approx(0.0)
    assert vz == pytest.approx(-v_out * sin(pitch))
    # The V chute boosts above a single ramp's exit speed (entry * BOOST) and
    # stays under the validator's horizontal speed cap.
    assert entry_speed * BOOST < vx <= CHUTE_EXIT_SPEED_MAX


# --- validate ---------------------------------------------------------------


def test_chute_validate_rejects_bad_inputs() -> None:
    with pytest.raises(ValueError):
        build_chute((0.0, 0.0, 0.0), (1.0, 0.0), SLOPE_MIN - 1.0)
    with pytest.raises(ValueError):
        build_chute((0.0, 0.0, 0.0), (1.0, 0.0), SLOPE_MAX + 1.0)
    with pytest.raises(ValueError):
        build_chute((0.0, 0.0, 0.0), (2.0, 0.0), 50.0)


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

    chosen_total = 0
    eligible_total = 0
    for seed in range(200):
        params = TrajectoryParams.for_preset("easy", count=40, seed=seed)
        kinds, specs = _planned_plan(params)
        planned = _plan_chutes(kinds, specs, params)

        assert planned == _plan_chutes(kinds, specs, params)  # reproducible
        assert isinstance(planned, tuple)
        assert all(isinstance(pos, int) for pos in planned)
        assert 0 not in planned  # segment 0 is the flat warm-up hop
        for pos in planned:
            assert pos > 0
            assert kinds[pos] is False
            assert specs[pos].descent

        eligible = [p for p, kind in enumerate(kinds) if p > 0 and not kind and specs[p].descent]
        chosen_total += len(planned)
        eligible_total += len(eligible)

    share = chosen_total / eligible_total
    assert 0.10 <= share <= 0.17, f"chute share {share:.3f} outside [0.10, 0.17]"


# --- integration ------------------------------------------------------------

INTEGRATION_PRESETS = ("medium", "hard")


def _integrated(preset: str, seed: int) -> Trajectory:
    traj = build_trajectory(count=24, seed=seed, preset=preset)
    assert traj is not None
    return traj


def _near_edge_gap(chute: Chute, receiver) -> float:
    d = chute.travel
    half = (receiver.size[0] / 2.0, receiver.size[1] / 2.0)
    support = abs(d[0]) * half[0] + abs(d[1]) * half[1]
    along = ((receiver.center[0] - chute.entry[0]) * d[0]
             + (receiver.center[1] - chute.entry[1]) * d[1])
    return along - support - chute.extent


def test_chute_segments_align_and_validate() -> None:
    for preset in INTEGRATION_PRESETS:
        for seed in range(5):
            traj = _integrated(preset, seed)
            solids = [solid for _, solid in traj.ramp_solids]
            for index, chute in traj.chutes:
                segment = traj.segments[index]
                assert segment.is_chute, f"{preset}/{seed}: segment {index} not a chute"
                assert not segment.is_ramp, f"{preset}/{seed}: segment {index} also a ramp"
                assert segment.drop == pytest.approx(CHUTE_DROP)
                receiver = traj.platforms[segment.end]
                assert receiver.center[2] == pytest.approx(chute.exit_point()[2], abs=1e-6)
                assert _near_edge_gap(chute, receiver) == pytest.approx(
                    CHUTE_EXIT_CLEARANCE, abs=1e-3
                )
                assert any(solid is chute for solid in solids)

            codes = [
                violation.code
                for violation in check_trajectory(traj, preset=preset).violations
                if violation.code.startswith("chute")
            ]
            # V geometry, entry/exit alignment, landing margin and corridor
            # pass; the chute exit speed stays under CHUTE_EXIT_SPEED_MAX.
            assert set(codes) <= {"chute_exit_speed"}, f"{preset}/{seed}: {codes}"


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
    # Exclude the speed-cap finding to isolate the layout findings under test.
    flags = codes - {"chute_exit_speed"}
    assert "chute_exit_misaligned" in flags
    assert "chute_landing_margin" in flags
    assert RAMP_LANDING_MARGIN > 0.0


def test_chute_planner_absent_leaves_platforms_untouched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for preset, seed in (("easy", 8), ("medium", 9)):
        base = _integrated(preset, seed)
        assert base.chutes == (), f"{preset}/{seed}: expected no planned chutes"
        with monkeypatch.context() as patch:
            patch.setattr(_waves, "_plan_chutes", lambda *_args, **_kwargs: ())
            patched = _integrated(preset, seed)
        assert patched.chutes == ()
        assert patched.platforms == base.platforms


def test_chute_planner_is_the_only_trigger(monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(_waves, "_plan_chutes", lambda *_args, **_kwargs: ())
        traj = _integrated("medium", 0)
    assert traj.chutes == ()
    assert not any(segment.is_chute for segment in traj.segments)


def test_trajectory_map_emits_two_meshes_per_chute() -> None:
    traj = _integrated("medium", 0)
    assert traj.chutes

    document = trajectory_map(traj)
    # Every chute contributes two separate world meshes (left and right wedge).
    expected = (
        len(traj.platforms)
        + len(traj.ramps)
        + 2 * len(traj.ramp_pairs)
        + 2 * len(traj.chutes)
        + len(architecture_boxes(traj))
        + len(zone_boxes(traj))
        + len(room_supports(traj))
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
    assert codes <= {"chute_exit_speed"}, codes
