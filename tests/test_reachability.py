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

import pytest

import bhop_gen.cli as cli
from bhop_gen.geometry.aabb import Aabb
from bhop_gen.geometry.mesh import Box
from bhop_gen.geometry.ramps import SurfRamp, landing_point
from bhop_gen.geometry.reachability import (
    FIRST_HOP_V_ENTRY,
    JUMP_VZ,
    PUSH_REACH_MARGIN,
    RAMP_LANDING_MARGIN,
    REACH_MARGIN,
    SV_GRAVITY,
    V_ENTRY,
    ReachabilityReport,
    Violation,
    apex_height,
    check_trajectory,
    flight_time,
    reach_limit,
    v_entry_for,
)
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
    assert reach_limit(275.0, 0.0) == pytest.approx(149.49, abs=1e-2)
    assert reach_limit(275.0, -64.0) is None
    assert v_entry_for("easy") == 245.0
    assert v_entry_for(Difficulty.MEDIUM) == 275.0
    assert v_entry_for("hard") == 315.0
    assert v_entry_for(None) == V_ENTRY[Difficulty.MEDIUM]
    assert set(V_ENTRY) == set(Difficulty)
    assert FIRST_HOP_V_ENTRY == 250.0
    assert REACH_MARGIN == 0.72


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
    # 140 u is beyond the 250 u/s warm-up reach (~136) but inside the 275 u/s one (~149).
    platforms = [
        _platform(0, (0.0, 0.0, 0.0)),
        _platform(1, (652.0, 0.0, 0.0)),
        _platform(2, (1304.0, 0.0, 0.0)),
    ]
    report = check_trajectory(
        _trajectory(platforms, [_flat_hop(0, 140.0), _flat_hop(1, 140.0)]),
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
    receiver = _platform(1, (0.0, 0.0, height))
    shaft_height = height - receiver.size[2]
    shaft = Aabb.from_center_size(
        (0.0, 0.0, shaft_height / 2.0), (96.0, 96.0, shaft_height)
    )
    segment = Segment(0, 1, 0.0, -height, 0.0, False, True)
    tier = Tier(0, (0,), (0, 1), Ascent("push", 0, 0, shaft))
    return _trajectory([entry, receiver], [segment], tiers=(tier,))


def test_rule3_push_reach_margin() -> None:
    # The emitted speed ``ceil(sqrt(2 g h * 1.15))`` clears the 15% margin:
    # 971^2 / 1600 = 589.3 u >= 512 * 1.15 = 588.8 u.
    assert check_trajectory(_push_fixture(512.0), preset="medium").ok

    # A rise past ``PUSH_SPEED_MAX`` caps the speed, so the reach falls short.
    report = check_trajectory(_push_fixture(3000.0), preset="medium")
    assert _codes(report) == {"push_underpowered": 1}
    violation = report.violations[0]
    assert violation.severity == "warning"
    assert violation.data["speed"] == 2048
    assert violation.data["reach"] == pytest.approx(2048.0 ** 2 / (2.0 * SV_GRAVITY))
    assert violation.data["required"] == pytest.approx(3000.0 * PUSH_REACH_MARGIN)
    assert not report.blocks_compile

    # A 200 u rise is inside the 15% margin: 650^2 / 1600 = 264 u >= 230 u.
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
        box = Box((0.0, 0.0, 0.0), (16.0, 16.0, 16.0))

    monkeypatch.setattr(
        "bhop_gen.layouts.teleport_volumes", lambda trajectory: (_Volume(),)
    )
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
