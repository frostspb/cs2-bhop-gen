"""Tests for the chute descent feature (part 2: planning + geometry/physics).

Covers ``geometry/chute.py`` (slab + curb wedges, exit point, exit velocity,
validation) and ``geometry/trajectory/plan_kinds.py::_plan_chutes`` (the rare
chute variant drawn from its own ``random.Random(f"chute:{seed}")`` stream).
"""

from __future__ import annotations

import random
from math import cos, radians, sin, sqrt, tan

import pytest

from bhop_gen.cli import build_trajectory
from bhop_gen.geometry import (
    CHUTE_CURB_HEIGHT,
    CHUTE_CURB_WIDTH,
    CHUTE_WIDTH,
    Chute,
    build_chute,
)
from bhop_gen.geometry.ballistics import SV_GRAVITY
from bhop_gen.geometry.reachability import check_trajectory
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


def _face_z(ramp, d: tuple[float, float], travel_offset: float) -> float:
    """z of ``ramp``'s surf plane at horizontal ``travel_offset`` along ``d``.

    ``travel_offset`` is a world coordinate measured as ``dot(point, d)``; the
    face drops ``tan(slope)`` per unit of travel from the ridge line.
    """
    r0, r1 = ramp.vertices()[0], ramp.vertices()[1]
    ridge_z = (r0[2] + r1[2]) / 2.0
    ridge_t = ((r0[0] + r1[0]) / 2.0) * d[0] + ((r0[1] + r1[1]) / 2.0) * d[1]
    return ridge_z - (travel_offset - ridge_t) * tan(radians(ramp.slope_deg))


def test_chute_geometry() -> None:
    chute = build_chute((0.0, 0.0, 0.0), (1.0, 0.0), 64.0, 50.0)

    ex, ey, ez = chute.exit_point()
    assert ex == pytest.approx(64.0 + 64.0 / tan(radians(50.0)))
    assert ey == pytest.approx(0.0)
    assert ez == pytest.approx(-72.0)

    aabb = chute.aabb
    assert aabb.min[2] == pytest.approx(-72.0)
    assert aabb.max[2] == pytest.approx(40.0)

    assert chute.slab.length == pytest.approx(CHUTE_WIDTH)
    for curb in chute.curbs:
        assert curb.length == pytest.approx(CHUTE_CURB_WIDTH)

    d = chute.travel
    slab = chute.slab
    for offset in (74.0, 94.0, 114.0):
        rise = _face_z(chute.curbs[0], d, offset) - _face_z(slab, d, offset)
        assert rise == pytest.approx(CHUTE_CURB_HEIGHT)


def test_chute_travel_heading_90() -> None:
    chute = Chute(entry=(0.0, 0.0, 0.0), drop=64.0, slope_deg=50.0, heading=90.0)
    assert chute.travel == pytest.approx((0.0, 1.0))


# --- physics ----------------------------------------------------------------


def _speed(velocity: tuple[float, float, float]) -> float:
    return sqrt(velocity[0] ** 2 + velocity[1] ** 2 + velocity[2] ** 2)


def test_chute_exit_velocity() -> None:
    drop, slope, entry_speed = 64.0, 50.0, 245.0
    chute = build_chute((0.0, 0.0, 0.0), (1.0, 0.0), drop, slope)

    theta = radians(slope)
    v_in = entry_speed * cos(theta)
    slope_length = drop / sin(theta)
    v_out = sqrt(v_in * v_in + 2.0 * SV_GRAVITY * sin(theta) * slope_length)

    vx, vy, vz = chute.exit_velocity(entry_speed)
    assert vx == pytest.approx(v_out * cos(theta))
    assert vy == pytest.approx(0.0)
    assert vz == pytest.approx(-v_out * sin(theta))
    assert vx == pytest.approx(v_out * cos(theta))  # horizontal component

    deeper = build_chute((0.0, 0.0, 0.0), (1.0, 0.0), 2.0 * drop, slope)
    assert _speed(deeper.exit_velocity(entry_speed)) > v_out


# --- validate ---------------------------------------------------------------


def test_chute_validate_rejects_bad_inputs() -> None:
    with pytest.raises(ValueError):
        build_chute((0.0, 0.0, 0.0), (1.0, 0.0), 0.0, 50.0)
    with pytest.raises(ValueError):
        build_chute((0.0, 0.0, 0.0), (1.0, 0.0), 64.0, 30.0)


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


def test_chute_segments_align_and_validate() -> None:
    for preset in INTEGRATION_PRESETS:
        for seed in range(5):
            traj = _integrated(preset, seed)
            solids = [solid for _, solid in traj.ramp_solids]
            for index, chute in traj.chutes:
                segment = traj.segments[index]
                assert segment.is_chute, f"{preset}/{seed}: segment {index} not a chute"
                assert not segment.is_ramp, f"{preset}/{seed}: segment {index} also a ramp"
                receiver = traj.platforms[segment.end]
                assert receiver.center[2] == pytest.approx(chute.exit_point()[2], abs=1e-6)
                assert any(solid is chute for solid in solids)

            codes = [
                violation.code
                for violation in check_trajectory(traj, preset=preset).violations
                if violation.code.startswith("chute")
            ]
            assert not codes, f"{preset}/{seed}: {codes}"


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


def test_trajectory_map_emits_three_meshes_per_chute() -> None:
    traj = _integrated("medium", 0)
    assert traj.chutes

    document = trajectory_map(traj)
    # Same formula as test_ramp_pair_integration: every chute contributes three
    # separate world meshes (slab + both curbs).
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


def test_chute_planned_segment_never_sinks_the_course() -> None:
    params = TrajectoryParams.for_preset("medium", count=31, seed=6)
    traj = generate(params)

    for _, chute in traj.chutes:
        assert isinstance(chute, Chute)
    chute_indices = {index for index, _ in traj.chutes}
    for index, segment in enumerate(traj.segments):
        if segment.is_chute:
            assert index in chute_indices, f"is_chute segment {index} missing from chutes"

    codes = [
        violation.code
        for violation in check_trajectory(traj, preset="medium").violations
        if violation.code.startswith("chute")
    ]
    assert not codes, codes
