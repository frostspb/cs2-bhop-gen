"""Stage 3.3b: automatic reachability validator (diagnostic, read-only).

The unit tests pin the ballistics solver and each rule on hand-built minimal
fixtures whose anchors are computed here in Python.  The property tests sweep
50 seeds x Easy/Medium/Hard (waves push and off) plus 20 seeds x Easy/Medium/Hard
with the stepped ramp ascent, and assert ``ok``: the generator now respects every
approved reachability margin, so a clean trajectory has no finding at all.
"""

from __future__ import annotations

import collections
import math
from functools import lru_cache
from types import SimpleNamespace

import pytest

import bhop_gen.cli as cli
from bhop_gen.geometry.aabb import Aabb
from bhop_gen.geometry.ballistics import PUSH_ENGINE_SCALE, emitted_push_speed
from bhop_gen.geometry.mesh import Box
from bhop_gen.geometry.ramps import SurfRamp, landing_point
from bhop_gen.geometry.reachability import (
    DESTINATION_HEIGHT_MAX,
    DESTINATION_HEIGHT_MIN,
    FIRST_HOP_V_ENTRY,
    JUMP_VZ,
    PUSH_EXIT_CLEARANCE_Z,
    PUSH_EXIT_GAP_MAX,
    RAMP_LANDING_MARGIN,
    REACH_MARGIN,
    SV_GRAVITY,
    TELEPORT_TOP_CLEARANCE_MIN,
    V_ENTRY,
    WORLD_SAFE_LIMIT,
    ReachabilityReport,
    Violation,
    apex_height,
    check_trajectory,
    flight_time,
    reach_limit,
    v_entry_for,
)
from bhop_gen.geometry.secrets import Secret
from bhop_gen.geometry.trajectory import (
    DEFAULT_WAVE_LEN,
    Ascent,
    Difficulty,
    Platform,
    Segment,
    Tier,
    Trajectory,
    TrajectoryParams,
    generate,
)
from bhop_gen.layouts import PUSH_SPEED_MAX, push_trigger_spec

SWEEP_COUNT: int = 24


# --- fixtures ---------------------------------------------------------------


def _platform(
    index: int,
    center: tuple[float, float, float],
    size: tuple[float, float, float] = (512.0, 512.0, 64.0),
    heading: float = 0.0,
) -> Platform:
    """Platform whose top face sits at ``center[2]``."""
    return Platform(
        index,
        center,
        size,
        heading,
        Aabb.from_center_size(
            (center[0], center[1], center[2] - size[2] / 2.0), size
        ),
    )


def _trajectory(
    platforms: list[Platform],
    segments: list[Segment],
    params: TrajectoryParams | None = None,
    **kwargs,
) -> Trajectory:
    """Hand-built trajectory: no ramps/ascents/tiers unless passed explicitly."""
    params = params or TrajectoryParams(
        count=len(platforms), seed=0, wave_len=None, ramp_every=0
    )
    bounds = platforms[0].aabb
    for platform in platforms[1:]:
        bounds = bounds.union(platform.aabb)
    return Trajectory(
        params, tuple(platforms), tuple(segments), 0, bounds, **kwargs
    )


def _codes(report: ReachabilityReport) -> dict[str, int]:
    return dict(collections.Counter(violation.code for violation in report.violations))


def _flat_hop(index: int, gap: float, drop: float = 0.0) -> Segment:
    return Segment(index, index + 1, gap, drop, 0.0)


def _install_catcher(monkeypatch: pytest.MonkeyPatch) -> None:
    """A covering whole-map fall trigger above the base slab.

    The catcher rule walks every segment and needs a fall trigger above the base
    slab under it; isolated fixtures pin one whole-map trigger so they stay
    focused on the rule under test.
    """
    monkeypatch.setattr(
        "bhop_gen.layouts.safety_trigger",
        lambda *args, **kwargs: SimpleNamespace(
            box=Box((0.0, 0.0, -140.0), (40000.0, 40000.0, 200.0))
        ),
    )



# --- rule 0: the ballistics solver ------------------------------------------


def test_flight_time_solves_the_jump_parabola() -> None:
    # delta_z = 0: the player returns to the takeoff height after a full parabola.
    assert flight_time(0.0) == pytest.approx(2.0 * JUMP_VZ / SV_GRAVITY)
    assert flight_time(0.0) == pytest.approx(0.755)
    # delta_z = 96 (downhill): the positive root of vz*t - 400*t^2 = -96.
    assert flight_time(96.0) == pytest.approx(
        (JUMP_VZ + math.sqrt(JUMP_VZ**2 + 2.0 * SV_GRAVITY * 96.0)) / SV_GRAVITY
    )
    assert flight_time(96.0) == pytest.approx(0.99597, abs=1e-4)
    # The apex is vz^2 / (2g) ~ 57 u: anything higher has no real solution.
    assert apex_height() == pytest.approx(JUMP_VZ**2 / (2.0 * SV_GRAVITY))
    assert apex_height() == pytest.approx(57.0025, abs=1e-4)
    assert flight_time(-apex_height()) == pytest.approx(JUMP_VZ / SV_GRAVITY)
    assert flight_time(-apex_height() + 0.05) is not None
    assert flight_time(-apex_height() - 0.05) is None
    assert flight_time(-64.0) is None  # 64 u uphill is above the apex
    with pytest.raises(ValueError):
        flight_time(0.0, gravity=0.0)


def test_reach_limit_and_preset_entry_speeds() -> None:
    assert reach_limit(275.0, 0.0) == pytest.approx(275.0 * 0.755 * REACH_MARGIN)
    assert reach_limit(275.0, 0.0) == pytest.approx(134.96, abs=1e-2)
    assert reach_limit(275.0, -64.0) is None
    assert v_entry_for("easy") == 245.0
    assert v_entry_for(Difficulty.MEDIUM) == 275.0
    assert v_entry_for("hard") == 315.0
    assert v_entry_for(None) == V_ENTRY[Difficulty.MEDIUM]
    assert set(V_ENTRY) == set(Difficulty)
    assert FIRST_HOP_V_ENTRY == 250.0
    assert REACH_MARGIN == 0.65


# --- rule 1: ballistic hop i -> i + 1 ---------------------------------------


def test_rule1_flags_a_gap_beyond_the_ballistic_reach() -> None:
    near = _trajectory(
        [_platform(0, (0.0, 0.0, 0.0)), _platform(1, (600.0, 0.0, 0.0))],
        [_flat_hop(0, 88.0)],
    )
    assert check_trajectory(near, preset="medium").ok

    far = _trajectory(
        [
            _platform(0, (0.0, 0.0, 0.0)),
            _platform(1, (600.0, 0.0, 0.0)),
            _platform(2, (1500.0, 0.0, 0.0)),
        ],
        [_flat_hop(0, 88.0), _flat_hop(1, 388.0)],
    )
    report = check_trajectory(far, preset="medium")
    assert _codes(report) == {"hop_unreachable": 1}
    violation = report.violations[0]
    assert violation.severity == "warning"
    assert violation.segment_index == 1
    assert violation.data["gap"] == 388.0
    assert violation.data["limit"] == pytest.approx(reach_limit(275.0, 0.0))
    # A margin warning never blocks a compile, but the report is not ``ok``.
    assert not report.blocks_compile
    assert report.ok is False


def test_rule1_uses_the_hard_first_hop_entry_speed() -> None:
    # 130 u is beyond the 250 u/s warm-up reach (~123) but inside the 275 u/s one (~135).
    platforms = [
        _platform(0, (0.0, 0.0, 0.0)),
        _platform(1, (642.0, 0.0, 0.0)),
        _platform(2, (1284.0, 0.0, 0.0)),
    ]
    report = check_trajectory(
        _trajectory(platforms, [_flat_hop(0, 130.0), _flat_hop(1, 130.0)]),
        preset="medium",
    )
    assert _codes(report) == {"hop_unreachable": 1}
    violation = report.violations[0]
    assert violation.segment_index == 0
    assert violation.data["v_entry"] == FIRST_HOP_V_ENTRY
    assert violation.data["limit"] == pytest.approx(reach_limit(250.0, 0.0))


def test_rule1_reports_a_target_above_the_jump_apex() -> None:
    # A stepped uphill hop of 64 u cannot be jumped: the apex is only 57 u.
    report = check_trajectory(
        _trajectory(
            [_platform(0, (0.0, 0.0, 0.0)), _platform(1, (600.0, 0.0, 64.0))],
            [_flat_hop(0, 88.0, -64.0)],
        ),
        preset="medium",
    )
    codes = _codes(report)
    assert codes["hop_above_apex"] == 1
    violation = next(v for v in report.violations if v.code == "hop_above_apex")
    assert violation.severity == "error"
    assert violation.data["delta_z"] == -64.0
    # The impossible hop has no route edge, so the finish is unreachable too.
    assert codes["finish_unreachable"] == 1
    assert report.blocks_compile


# --- rule 2: flight corridor ------------------------------------------------


def _corridor_fixture(blocker_z: float) -> Trajectory:
    """0 -> 1 -> 2 in a row with a small third platform inside the 0 -> 1 corridor."""
    blocker = _platform(3, (300.0, 0.0, blocker_z), size=(128.0, 128.0, 64.0))
    platforms = [
        _platform(0, (0.0, 0.0, 0.0)),
        _platform(1, (600.0, 0.0, 0.0)),
        _platform(2, (1200.0, 0.0, 0.0)),
        blocker,
    ]
    return _trajectory(
        platforms,
        [_flat_hop(0, 88.0), _flat_hop(1, 88.0)],
        finish_platform=2,
    )


def test_rule2_flags_a_blocked_flight_corridor() -> None:
    report = check_trajectory(_corridor_fixture(60.0), preset="medium")
    codes = _codes(report)
    assert codes["corridor_blocked"] == 1
    violation = next(v for v in report.violations if v.code == "corridor_blocked")
    assert violation.severity == "error"
    assert violation.segment_index == 0
    assert violation.data["obstacle"] == "platform 3"
    assert 0 <= violation.data["sample"] < 16
    # The blocked hop has no route edge, so the finish is unreachable too.
    assert codes["finish_unreachable"] == 1
    assert report.blocks_compile


def test_rule2_clears_a_corridor_that_passes_above_the_obstacle() -> None:
    report = check_trajectory(_corridor_fixture(200.0), preset="medium")
    assert report.ok
    assert report.lines() == ("reachability: OK",)


# --- rule 3: surf ramps and push boosters -----------------------------------


def _ramp_fixture(margin: float) -> Trajectory:
    """One wedge whose ballistic landing point sits ``margin`` inside the slab."""
    height = 128.0 * math.tan(math.radians(50.0))
    ramp = SurfRamp(
        center=(576.0, 64.0, -height / 2.0),
        length=512.0,
        base_width=128.0,
        slope_deg=50.0,
        heading=0.0,
        side=1,
    )
    exit_x, exit_y, _ = ramp.exit_point()
    assert exit_x == pytest.approx(832.0)
    landed = landing_point(
        (exit_x, exit_y, 0.0), ramp.exit_velocity(380.0), target_z=-64.0
    )
    assert landed[0] == pytest.approx(832.0 + 418.0 * 0.4)
    # The slab's leading edge is ``landing_exit`` behind its centre; pulling the
    # slab back by ``margin`` leaves exactly that much edge margin.
    landing = _platform(1, (landed[0] + 256.0 - margin, landed[1], -64.0))
    segment = Segment(0, 1, 0.0, 64.0, 0.0, True)
    return _trajectory(
        [_platform(0, (0.0, 0.0, 0.0)), landing],
        [segment],
        ramps=((0, ramp),),
        finish_platform=1,
    )


def test_rule3_ramp_landing_margin() -> None:
    # The generator puts the slab's leading edge exactly on the landing point.
    report = check_trajectory(_ramp_fixture(0.0), preset="medium")
    assert _codes(report) == {"ramp_landing_margin": 1}
    violation = report.violations[0]
    assert violation.severity == "warning"
    assert violation.data["margin"] == pytest.approx(0.0, abs=1e-6)
    assert not report.blocks_compile

    # 100 u of edge margin clears the 24 u minimum.
    clean = check_trajectory(_ramp_fixture(100.0), preset="medium")
    assert clean.ok
    assert RAMP_LANDING_MARGIN == 24.0


def _push_fixture(height: float) -> Trajectory:
    entry = _platform(0, (0.0, 0.0, 0.0))
    # A 256 u receiver beside the shaft exit: near edge 272 - 48 (half shaft)
    # leaves the 224 u gap the directed push arc needs to clear it.
    receiver = _platform(1, (400.0, 0.0, height), size=(256.0, 256.0, 64.0))
    shaft_height = height - receiver.size[2]
    shaft = Aabb.from_center_size(
        (0.0, 0.0, shaft_height / 2.0), (96.0, 96.0, shaft_height)
    )
    segment = Segment(0, 1, 0.0, -height, 0.0, False, True)
    tier = Tier(0, (0,), (0, 1), Ascent("push", 0, 0, shaft))
    return _trajectory([entry, receiver], [segment], tiers=(tier,))


def test_rule3_push_reach_margin(monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_layouts(monkeypatch)
    _install_catcher(monkeypatch)

    # The validator checks the analytic directed arc (scale 1.0) of a clean
    # 512 u rise; the emitted entity speed is that analytic speed scaled *down* by
    # the engine calibration scale (round(speed * PUSH_ENGINE_SCALE)).
    trajectory = _push_fixture(512.0)
    assert check_trajectory(trajectory, preset="medium").ok

    ascent = trajectory.ascents[0]
    spec = push_trigger_spec(trajectory, ascent)
    analytic = spec.solution.speed
    assert spec.speed == emitted_push_speed(spec.solution)
    assert spec.speed == int(analytic * PUSH_ENGINE_SCALE + 0.5)
    assert spec.speed <= analytic * PUSH_ENGINE_SCALE + 0.5
    # The arc lands on the receiver centre, so the full edge margin is kept.
    assert spec.solution.landing_xy == pytest.approx((400.0, 0.0))

    # A rise past PUSH_SPEED_MAX caps the emitted speed below the analytic need
    # (scale 1.0: the 0.45 calibration alone keeps a 4096 u rise under the cap).
    tall = _push_fixture(4096.0)
    tall_spec = push_trigger_spec(tall, tall.ascents[0])
    assert emitted_push_speed(tall_spec.solution) < PUSH_SPEED_MAX
    monkeypatch.setattr("bhop_gen.layouts.PUSH_ENGINE_SCALE", 1.0)
    assert push_trigger_spec(tall, tall.ascents[0]).speed == PUSH_SPEED_MAX
    assert tall_spec.solution.speed > PUSH_SPEED_MAX

    # A 200 u rise stays inside the arc envelope.
    assert check_trajectory(_push_fixture(200.0), preset="medium").ok


# --- rule 4: route graph ----------------------------------------------------


def test_rule4_reports_an_unreachable_finish_and_softlock() -> None:
    report = check_trajectory(_corridor_fixture(60.0), preset="medium")
    codes = _codes(report)
    assert codes["finish_unreachable"] == 1
    assert codes["softlock"] == 1
    assert report.blocks_compile
    assert all(v.severity == "error" for v in report.errors)


def test_rule4_reports_a_teleport_to_a_missing_destination(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Volume:
        tier_index = 0
        checkpoint_platform = 99
        box = Box((0.0, 0.0, -200.0), (16.0, 16.0, 16.0))
        boxes = (box,)

    monkeypatch.setattr(
        "bhop_gen.layouts.teleport_volumes", lambda trajectory: (_Volume(),)
    )
    _install_catcher(monkeypatch)
    report = check_trajectory(
        _trajectory(
            [_platform(0, (0.0, 0.0, 0.0)), _platform(1, (600.0, 0.0, 0.0))],
            [_flat_hop(0, 88.0)],
        ),
        preset="medium",
    )
    assert _codes(report) == {"teleport_target_missing": 1}
    assert report.blocks_compile


def test_rule4_accepts_a_clean_chain_with_secrets() -> None:
    # Generated maps with push waves and secrets must not report route errors.
    for seed in range(10):
        params = TrajectoryParams.for_preset("medium", count=SWEEP_COUNT, seed=seed)
        report = check_trajectory(generate(params), preset="medium")
        assert not report.blocks_compile, report.lines()


# --- property sweep ---------------------------------------------------------


@lru_cache(maxsize=1)
def _sweep() -> tuple[tuple[Difficulty, bool, int, ReachabilityReport], ...]:
    """50 seeds x Easy/Medium/Hard x count 24, waves push (default) and off."""
    results = []
    for waves in (DEFAULT_WAVE_LEN, None):
        for preset in (Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD):
            for seed in range(50):
                params = TrajectoryParams.for_preset(
                    preset, count=SWEEP_COUNT, seed=seed, wave_len=waves
                )
                results.append(
                    (preset, waves is not None, seed, check_trajectory(generate(params), preset=preset))
                )
    return tuple(results)


def test_property_report_is_well_formed() -> None:
    for preset, waves, seed, report in _sweep():
        assert isinstance(report, ReachabilityReport)
        assert report.ok == (not report.violations)
        assert report.blocks_compile == bool(report.errors)
        assert len(report.errors) + len(report.warnings) == len(report.violations)
        for violation in report.violations:
            assert isinstance(violation, Violation)
            assert isinstance(violation.code, str) and violation.code
            assert violation.segment_index is None or isinstance(
                violation.segment_index, int
            )
            assert isinstance(violation.message, str) and violation.message
            assert isinstance(violation.data, dict)
            assert violation.severity in ("error", "warning")
        lines = report.lines()
        if report.ok:
            assert lines == ("reachability: OK",)
        else:
            assert len(lines) == len(report.violations)
            assert all(line.startswith("reachability: ") for line in lines)


def _sweep_summary() -> str:
    """Full diagnostic: violation counts per preset/waves/code plus examples."""
    counts: collections.Counter = collections.Counter()
    maps_with: collections.Counter = collections.Counter()
    examples: dict[str, list[str]] = collections.defaultdict(list)
    for preset, waves, seed, report in _sweep():
        mode = "push" if waves else "off"
        maps_with[(preset.value, mode)] += 0
        if report.violations:
            maps_with[(preset.value, mode)] += 1
        for violation in report.violations:
            key = (preset.value, mode, violation.code)
            counts[key] += 1
            label = "/".join(key)
            if len(examples[label]) < 3:
                examples[label].append(f"seed={seed} {violation.message}")
    if not counts:
        return ""
    lines = ["reachability diagnostic (violations of the current generator):"]
    for key in sorted(counts):
        lines.append(f"  {key[0]}/{key[1]} [{key[2]}] x{counts[key]}")
        lines.extend(f"      {example}" for example in examples["/".join(key)])
    lines.append(
        "maps with >= 1 violation: "
        + ", ".join(f"{key[0]}/{key[1]}={maps_with[key]}/50" for key in sorted(maps_with))
    )
    return "\n".join(lines)


def test_property_no_violations_on_the_current_generator() -> None:
    summary = _sweep_summary()
    assert not summary, summary


def test_property_waves_ramp_is_reachable() -> None:
    # Stepped ramp ascents keep every step under the jump apex (rise <= 48 u).
    for preset in (Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD):
        for seed in range(20):
            params = TrajectoryParams.for_preset(
                preset, count=SWEEP_COUNT, seed=seed, ascent="ramp"
            )
            report = check_trajectory(generate(params), preset=preset)
            assert report.ok, report.lines()


# --- CLI integration --------------------------------------------------------


def test_cli_prints_ok_and_writes_a_clean_map(
    tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "clean.vmap"
    argv = [
        "gen",
        "--name",
        "reach_t",
        "--seed",
        "1",
        "--count",
        "2",
        "--ramp-every",
        "0",
        "--waves",
        "off",
        "--out",
        str(out),
    ]
    assert cli.main(argv) == 0
    assert out.is_file()
    assert "reachability: OK" in capsys.readouterr().out


def test_cli_blocks_a_map_with_errors_before_writing(
    tmp_path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "blocked.vmap"
    argv = [
        "gen",
        "--name",
        "reach_t",
        "--seed",
        "1",
        "--count",
        "12",
        "--waves",
        "ramp",
        "--out",
        str(out),
    ]
    # The current generator is clean, so inject a blocking error to exercise the
    # CLI gate: it must print the report, exit 1 and write no file.
    def _blocking(trajectory, preset=None) -> ReachabilityReport:
        return ReachabilityReport(
            (Violation("corridor_blocked", 0, "injected blocker", {}, "error"),)
        )

    monkeypatch.setattr(cli, "check_trajectory", _blocking)
    assert cli.main(argv) == 1
    assert not out.is_file()
    captured = capsys.readouterr()
    assert "reachability: error" in captured.out
    assert "error:" in captured.err

    assert cli.main([*argv, "--no-validate"]) == 0
    assert out.is_file()


def test_cli_validation_can_be_skipped_with_the_env_var(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BHOP_SKIP_REACHABILITY", "1")
    out = tmp_path / "env.vmap"
    argv = [
        "gen",
        "--name",
        "reach_t",
        "--seed",
        "1",
        "--count",
        "12",
        "--waves",
        "ramp",
        "--out",
        str(out),
    ]
    assert cli.main(argv) == 0
    assert out.is_file()


def test_cli_writes_maps_that_only_have_margin_warnings(
    tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "warn.vmap"
    assert cli.main(["gen", "--name", "reach_t", "--out", str(out)]) == 0
    assert out.is_file()
    assert "reachability:" in capsys.readouterr().out


# --- rule 4: layout clearances and destinations (new checks) -----------------


def _offset_push_fixture(offset_x: float, height: float = 512.0) -> Trajectory:
    """Push ascent whose 256 u receiver is shifted ``offset_x`` from the shaft.

    The shaft-to-receiver gap is ``offset_x - 176`` (near edge ``offset_x - 128``
    minus the 48 u half shaft).
    """
    entry = _platform(0, (0.0, 0.0, 0.0))
    receiver = _platform(1, (offset_x, 0.0, height), size=(256.0, 256.0, 64.0))
    shaft_height = height - receiver.size[2]
    shaft = Aabb.from_center_size(
        (0.0, 0.0, shaft_height / 2.0), (96.0, 96.0, shaft_height)
    )
    segment = Segment(0, 1, 0.0, -height, 0.0, False, True)
    tier = Tier(0, (0,), (0, 1), Ascent("push", 0, 0, shaft))
    return _trajectory([entry, receiver], [segment], tiers=(tier,))


def _isolate_layouts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Silence the default generated layouts unless a test supplies its own."""
    monkeypatch.setattr("bhop_gen.layouts.teleport_volumes", lambda trajectory: ())
    monkeypatch.setattr("bhop_gen.layouts.secret_zones", lambda trajectory: ())
    monkeypatch.setattr("bhop_gen.layouts.architecture_boxes", lambda trajectory: ())


def test_rule4_push_exit_clearance_and_gap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert PUSH_EXIT_GAP_MAX == 256.0
    assert PUSH_EXIT_CLEARANCE_Z == 96.0
    _isolate_layouts(monkeypatch)
    _install_catcher(monkeypatch)

    # The receiver directly over the shaft blocks the exit prism, covers it and
    # the vertical arc clips it too.
    covered = check_trajectory(_offset_push_fixture(0.0), preset="medium")
    codes = _codes(covered)
    assert codes == {
        "push_exit_blocked": 1,
        "push_receiver_covers_shaft": 1,
        "push_corridor_blocked": 1,
    }
    blocked = next(v for v in covered.violations if v.code == "push_exit_blocked")
    assert blocked.severity == "error"
    assert blocked.data["obstacle"] == "platform 1"
    covers = next(
        v for v in covered.violations if v.code == "push_receiver_covers_shaft"
    )
    assert covers.severity == "error"
    assert covers.data["gap"] == pytest.approx(0.0)

    # A 224 u gap (inside the 192..256 u exit window) clears the exit prism and
    # the directed arc.
    clean = check_trajectory(_offset_push_fixture(400.0), preset="medium")
    assert clean.ok, clean.lines()

    # Gap 324 u exceeds the 256 u window.
    far = check_trajectory(_offset_push_fixture(500.0), preset="medium")
    assert _codes(far) == {"push_exit_gap": 1}
    gap_violation = far.violations[0]
    assert gap_violation.severity == "error"
    assert gap_violation.data["gap"] == pytest.approx(324.0)
    assert gap_violation.data["max"] == PUSH_EXIT_GAP_MAX


def test_rule4_push_exit_blocked_by_architecture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _isolate_layouts(monkeypatch)
    _install_catcher(monkeypatch)
    monkeypatch.setattr(
        "bhop_gen.layouts.architecture_boxes",
        lambda trajectory: (Box((0.0, 0.0, 500.0), (64.0, 64.0, 64.0)),),
    )
    report = check_trajectory(_offset_push_fixture(400.0), preset="medium")
    assert _codes(report) == {"push_exit_blocked": 1}
    violation = report.violations[0]
    assert violation.severity == "error"
    assert violation.data["obstacle"] == "base_slab"


def _tier_volume(
    tier_index: int,
    checkpoint_platform: int,
    destination: tuple[float, float, float],
    *,
    box: Box | None = None,
    boxes: tuple[Box, ...] | None = None,
):
    values: dict[str, object] = {
        "tier_index": tier_index,
        "checkpoint_platform": checkpoint_platform,
        "destination": destination,
    }
    if boxes is not None:
        values["boxes"] = boxes
    else:
        values["box"] = box
    return SimpleNamespace(**values)


def _two_platform_trajectory() -> Trajectory:
    return _trajectory(
        [_platform(0, (0.0, 0.0, 0.0)), _platform(1, (600.0, 0.0, 0.0))],
        [_flat_hop(0, 88.0)],
    )


def test_rule4_teleport_slab_clearance_and_boxes_attr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert TELEPORT_TOP_CLEARANCE_MIN == 160.0
    monkeypatch.setattr("bhop_gen.layouts.secret_zones", lambda trajectory: ())
    _install_catcher(monkeypatch)
    trajectory = _two_platform_trajectory()

    high = _tier_volume(
        0,
        0,
        (0.0, 0.0, 16.0),
        box=Box((0.0, 0.0, -150.0), (100.0, 100.0, 32.0)),
    )
    monkeypatch.setattr(
        "bhop_gen.layouts.teleport_volumes", lambda t: (high,)
    )
    report = check_trajectory(trajectory, preset="medium")
    assert _codes(report) == {"teleport_slab_too_high": 1}
    violation = report.violations[0]
    assert violation.severity == "error"
    assert violation.data["tier"] == 0
    assert violation.data["top"] == pytest.approx(-134.0)
    assert violation.data["limit"] == pytest.approx(-160.0)

    # Slab top exactly at the -160 u limit is accepted.
    boundary = _tier_volume(
        0,
        0,
        (0.0, 0.0, 16.0),
        box=Box((0.0, 0.0, -176.0), (100.0, 100.0, 32.0)),
    )
    monkeypatch.setattr(
        "bhop_gen.layouts.teleport_volumes", lambda t: (boundary,)
    )
    assert check_trajectory(trajectory, preset="medium").ok

    # A volume exposing several trigger boxes via ``boxes`` is inspected box by box.
    multi = _tier_volume(
        0,
        0,
        (0.0, 0.0, 16.0),
        boxes=(
            Box((0.0, 0.0, -180.0), (100.0, 100.0, 32.0)),
            Box((0.0, 0.0, -150.0), (100.0, 100.0, 32.0)),
        ),
    )
    monkeypatch.setattr(
        "bhop_gen.layouts.teleport_volumes", lambda t: (multi,)
    )
    assert _codes(check_trajectory(trajectory, preset="medium")) == {
        "teleport_slab_too_high": 1
    }


def test_rule4_tier_teleport_xy_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("bhop_gen.layouts.finish_zone", lambda trajectory: None)
    monkeypatch.setattr("bhop_gen.layouts.secret_zones", lambda trajectory: ())

    # Different tiers with overlapping XY trigger projections.
    p0 = _platform(0, (0.0, 0.0, 0.0))
    p1 = _platform(1, (5000.0, 0.0, 0.0))
    tiers = (Tier(0, (), (0,)), Tier(1, (), (1,)))
    trajectory = _trajectory([p0, p1], [], tiers=tiers)
    first = _tier_volume(
        0,
        1,
        (5000.0, 0.0, 16.0),
        box=Box((10000.0, 0.0, -200.0), (100.0, 100.0, 32.0)),
    )
    second = _tier_volume(
        1,
        1,
        (5000.0, 0.0, 16.0),
        box=Box((10000.0, 0.0, -200.0), (100.0, 100.0, 32.0)),
    )
    monkeypatch.setattr(
        "bhop_gen.layouts.teleport_volumes", lambda t: (first, second)
    )
    report = check_trajectory(trajectory, preset="medium")
    assert _codes(report) == {"tier_teleport_overlap": 1}
    violation = report.violations[0]
    assert violation.severity == "error"
    assert violation.data["kind"] == "volume_volume"
    assert {violation.data["tier"], violation.data["other_tier"]} == {0, 1}

    # A tier's slab sitting under another tier's platform.
    high_platform = _platform(1, (0.0, 0.0, 1000.0))
    trajectory = _trajectory([p0, high_platform], [], tiers=tiers)
    under = _tier_volume(
        0,
        1,
        (0.0, 0.0, 1016.0),
        box=Box((0.0, 0.0, -200.0), (100.0, 100.0, 32.0)),
    )
    other = _tier_volume(
        1,
        1,
        (0.0, 0.0, 1016.0),
        box=Box((5000.0, 0.0, -200.0), (100.0, 100.0, 32.0)),
    )
    monkeypatch.setattr(
        "bhop_gen.layouts.teleport_volumes", lambda t: (under, other)
    )
    report = check_trajectory(trajectory, preset="medium")
    assert _codes(report) == {"tier_teleport_overlap": 1}
    violation = report.violations[0]
    assert violation.severity == "error"
    assert violation.data["kind"] == "under_platform"
    assert violation.data["tier"] == 0
    assert violation.data["platform"] == 1


def test_rule4_destination_height_and_floor_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert (DESTINATION_HEIGHT_MIN, DESTINATION_HEIGHT_MAX) == (16.0, 32.0)
    monkeypatch.setattr("bhop_gen.layouts.secret_zones", lambda trajectory: ())
    _install_catcher(monkeypatch)
    trajectory = _two_platform_trajectory()

    def run(destination: tuple[float, float, float]) -> ReachabilityReport:
        volume = _tier_volume(
            0,
            0,
            destination,
            box=Box((10000.0, 0.0, -200.0), (32.0, 32.0, 32.0)),
        )
        monkeypatch.setattr(
            "bhop_gen.layouts.teleport_volumes", lambda t: (volume,)
        )
        return check_trajectory(trajectory, preset="medium")

    for z in (8.0, 40.0):
        report = run((0.0, 0.0, z))
        assert _codes(report) == {"destination_height": 1}
        violation = report.violations[0]
        assert violation.severity == "error"
        assert violation.data["z"] == z
        assert violation.data["floor"] == 0.0
        assert violation.data["low"] == pytest.approx(16.0)
        assert violation.data["high"] == pytest.approx(32.0)

    for z in (16.0, 32.0):
        assert run((0.0, 0.0, z)).ok

    outside = run((1000.0, 0.0, 16.0))
    assert _codes(outside) == {"destination_outside_floor": 1}
    assert outside.violations[0].severity == "error"
    assert outside.violations[0].data["kind"] == "tier"


def test_rule4_destination_inside_trigger_teleport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("bhop_gen.layouts.finish_zone", lambda trajectory: None)
    monkeypatch.setattr("bhop_gen.layouts.secret_zones", lambda trajectory: ())
    p0 = _platform(0, (0.0, 0.0, 0.0))
    p1 = _platform(1, (600.0, 0.0, 250.0))
    tiers = (Tier(0, (), (0,)), Tier(1, (), (1,)))
    trajectory = _trajectory([p0, p1], [], tiers=tiers)
    far = _tier_volume(
        0,
        1,
        (600.0, 0.0, 266.0),
        box=Box((10000.0, 0.0, -200.0), (32.0, 32.0, 32.0)),
    )
    enclosing = _tier_volume(
        1,
        0,
        (0.0, 0.0, 16.0),
        box=Box((0.0, 0.0, 18.0), (200.0, 200.0, 64.0)),
    )
    monkeypatch.setattr(
        "bhop_gen.layouts.teleport_volumes", lambda t: (far, enclosing)
    )
    report = check_trajectory(trajectory, preset="medium")
    assert _codes(report) == {"destination_in_trigger": 1}
    violation = report.violations[0]
    assert violation.severity == "error"
    assert violation.data["kind"] == "tier"
    assert violation.data["tier"] == 1
    assert violation.data["trigger"] == 1


def test_rule4_room_destinations_and_back_destinations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    trajectory = _two_platform_trajectory()
    monkeypatch.setattr("bhop_gen.layouts.teleport_volumes", lambda t: ())
    _install_catcher(monkeypatch)

    # Finish room: bad destination height and back destination off platform 0.
    interior = Aabb.from_center_size((5000.0, 0.0, 128.0), (448.0, 448.0, 256.0))
    room = SimpleNamespace(
        interior=interior,
        back_trigger=Box((5000.0, 100.0, 64.0), (128.0, 128.0, 128.0)),
        back_destination=(5000.0, 0.0, 16.0),
    )
    finish = SimpleNamespace(
        platform_index=1,
        trigger=Box((600.0, 0.0, 64.0), (128.0, 128.0, 128.0)),
        destination=(5000.0, 0.0, 8.0),
        room=room,
    )
    monkeypatch.setattr(
        "bhop_gen.layouts.finish_zone", lambda t: finish
    )
    monkeypatch.setattr("bhop_gen.layouts.secret_zones", lambda t: ())
    report = check_trajectory(trajectory, preset="medium")
    assert _codes(report) == {
        "destination_height": 1,
        "destination_outside_floor": 1,
    }
    height = next(v for v in report.violations if v.code == "destination_height")
    assert height.data["kind"] == "finish_room"
    outside = next(
        v for v in report.violations if v.code == "destination_outside_floor"
    )
    assert outside.data["kind"] == "finish_back"
    assert outside.data["platform"] == 0

    # Secret room: destination outside the room interior, back destination clean.
    monkeypatch.setattr("bhop_gen.layouts.finish_zone", lambda t: None)
    secret_trajectory = _trajectory(
        list(trajectory.platforms),
        list(trajectory.segments),
        secrets=(
            Secret(
                segment_index=0,
                box=Aabb.from_center_size((1000.0, 0.0, 0.0), (64.0, 64.0, 64.0)),
                trigger_aabb=Aabb.from_center_size((1000.0, 0.0, 0.0), (32.0, 32.0, 32.0)),
                checkpoint_platform=1,
            ),
        ),
    )
    secret_room = SimpleNamespace(
        interior=interior,
        back_trigger=Box((5000.0, 100.0, 64.0), (128.0, 128.0, 128.0)),
        back_destination=(600.0, 0.0, 30.0),
    )
    zone = SimpleNamespace(
        index=0,
        source_platform=99,
        trigger=Box((600.0, 0.0, -200.0), (32.0, 32.0, 32.0)),
        destination=(6000.0, 0.0, 16.0),
        room=secret_room,
    )
    monkeypatch.setattr(
        "bhop_gen.layouts.secret_zones", lambda t: (zone,)
    )
    report = check_trajectory(secret_trajectory, preset="medium")
    assert _codes(report) == {"destination_outside_floor": 1}
    assert report.violations[0].data["kind"] == "secret_room"


def test_rule4_room_outside_safe_perimeter_is_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert WORLD_SAFE_LIMIT == 16000.0
    _isolate_layouts(monkeypatch)
    _install_catcher(monkeypatch)

    # Room support beyond the safe world perimeter.
    monkeypatch.setattr(
        "bhop_gen.layouts.room_supports",
        lambda trajectory: (
            Box((WORLD_SAFE_LIMIT + 16.0, 0.0, 0.0), (64.0, 64.0, 64.0)),
        ),
    )
    report = check_trajectory(_two_platform_trajectory(), preset="medium")
    assert _codes(report) == {"room_outside_safe_perimeter": 1}
    violation = report.violations[0]
    assert violation.severity == "error"
    assert report.blocks_compile
    assert violation.data["item"] == "room support 0"

    # Room boxes beyond the safe world perimeter via a finish room.
    monkeypatch.setattr("bhop_gen.layouts.room_supports", lambda t: ())
    interior = Aabb.from_center_size(
        (WORLD_SAFE_LIMIT + 100.0, 0.0, 128.0), (448.0, 448.0, 256.0)
    )
    room = SimpleNamespace(
        interior=interior,
        back_trigger=Box(
            (WORLD_SAFE_LIMIT + 100.0 - 150.0, 0.0, 64.0), (128.0, 128.0, 128.0)
        ),
        back_destination=(0.0, 0.0, 16.0),
    )
    finish = SimpleNamespace(
        platform_index=1,
        trigger=Box((600.0, 0.0, 64.0), (128.0, 128.0, 128.0)),
        destination=(WORLD_SAFE_LIMIT + 100.0, 0.0, 16.0),
        room=room,
    )
    monkeypatch.setattr("bhop_gen.layouts.finish_zone", lambda t: finish)
    report = check_trajectory(_two_platform_trajectory(), preset="medium")
    assert _codes(report) == {"room_outside_safe_perimeter": 5}
    assert all(v.severity == "error" for v in report.violations)
    assert report.blocks_compile
