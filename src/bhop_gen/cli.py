"""Command line entry point: ``python -m bhop_gen {gen,compile,all,lab}``."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from dataclasses import replace
from pathlib import Path

from bhop_gen.compiler.runner import DEFAULT_CS2_ROOT, CompileResult, compile_map
from bhop_gen.geometry.reachability import check_trajectory
from bhop_gen.geometry.trajectory import (
    DEFAULT_WAVE_LEN,
    PRESETS,
    Difficulty,
    Trajectory,
    TrajectoryParams,
    generate,
)
from bhop_gen.kv3.schema import MapDocument
from bhop_gen.layouts import linear_map, trajectory_map
from bhop_gen.preview import write_preview
from bhop_gen.push_lab import format_lab_report, lab_variants, push_lab_map
from bhop_gen.themes import (
    DEFAULT_THEME,
    DEFAULT_TIME,
    TIME_DAY,
    TIME_NAMES,
    get_time,
    resolve_theme,
)

ADDON: str = "bhop_ai"
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
DEFAULT_COUNT: int = 24
DEFAULT_SEED: int = 0
DEFAULT_RAMP_EVERY: int | None = None
DEFAULT_PRESET: str = "medium"
WAVE_MODES: tuple[str, ...] = ("off", "push", "ramp")
SECRET_MODES: tuple[str, ...] = ("on", "off")


def resolve_ramp_every(ramp_every: int | None, preset: str = DEFAULT_PRESET) -> int:
    """``None`` follows the preset's density; an explicit value always wins (``0`` = no ramps)."""
    if ramp_every is not None:
        return ramp_every
    return int(PRESETS[Difficulty(preset)]["ramp_every"])


def build_trajectory(
    count: int = DEFAULT_COUNT,
    seed: int = DEFAULT_SEED,
    ramp_every: int | None = DEFAULT_RAMP_EVERY,
    preset: str = DEFAULT_PRESET,
    waves: str | None = None,
    ascent_height: int | float | None = None,
    secrets: str | None = None,
) -> Trajectory | None:
    """Trajectory for the layout arguments, or ``None`` for the plain linear row.

    ``ramp_every=None`` takes the density from ``preset``; ``waves`` overrides
    the preset wave mode (``"off"`` -> ``wave_len=None``, ``"push"``/``"ramp"``
    enables tiers with that ascent) and ``secrets="off"`` disables the hidden
    side platforms.  The plain linear row has no trajectory, so it is reported
    as ``None`` and the reachability validator is skipped for it.
    """
    every = resolve_ramp_every(ramp_every, preset)
    if seed == DEFAULT_SEED and every == 0:
        return None
    params = TrajectoryParams.for_preset(preset, count=count, seed=seed, ramp_every=every)
    if waves is not None:
        if waves not in WAVE_MODES:
            raise ValueError(f"waves must be one of {WAVE_MODES}, got {waves!r}")
        if waves == "off":
            params = replace(params, wave_len=None)
        else:
            params = replace(params, wave_len=DEFAULT_WAVE_LEN, ascent=waves)
    if ascent_height is not None:
        params = replace(params, ascent_height=float(ascent_height))
    if secrets is not None:
        if secrets not in SECRET_MODES:
            raise ValueError(f"secrets must be one of {SECRET_MODES}, got {secrets!r}")
        if secrets == "off":
            params = replace(params, secrets_count=0)
    params.validate()
    return generate(params)


def build_document(
    count: int = DEFAULT_COUNT,
    seed: int = DEFAULT_SEED,
    ramp_every: int | None = DEFAULT_RAMP_EVERY,
    preset: str = DEFAULT_PRESET,
    waves: str | None = None,
    ascent_height: int | float | None = None,
    secrets: str | None = None,
    theme: str | None = None,
    time: str = DEFAULT_TIME,
    cvars: bool = True,
) -> MapDocument:
    """Pick the layout: the plain linear row only for the default seed without ramps.

    ``ramp_every=None`` takes the density from ``preset``, so the default call
    ``build_document(count, seed)`` yields the Medium preset with ramps and
    waves, while ``build_document(count, seed, 0)`` keeps the rampless map.
    ``waves`` overrides the preset wave mode: ``"off"`` disables tiers
    (``wave_len=None``), ``"push"``/``"ramp"`` enables them with that ascent.
    ``secrets="off"`` disables the hidden side platforms (``secrets_count=0``).
    ``theme`` is a theme name, ``"random"`` (deterministic from ``seed``) or
    ``None`` for the default theme.  ``time`` is ``"day"`` (theme light) or
    ``"night"`` (night sky + cold light preset).  ``cvars=False`` leaves out the
    bhop cvar chain.
    """
    time_preset = get_time(time)
    trajectory = build_trajectory(
        count, seed, ramp_every, preset, waves, ascent_height, secrets
    )
    preset_theme = resolve_theme(theme, seed)
    if trajectory is None:
        return linear_map(count, theme=preset_theme, time=time_preset, cvars=cvars)
    return trajectory_map(trajectory, preset_theme, time=time_preset, seed=seed, cvars=cvars)


def _add_layout_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT, help="number of platforms")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="trajectory RNG seed")
    parser.add_argument(
        "--ramp-every",
        type=int,
        default=DEFAULT_RAMP_EVERY,
        help="target one surf ramp per N segments (default: preset value, 0 = none)",
    )
    parser.add_argument(
        "--preset",
        choices=("easy", "medium", "hard"),
        default=DEFAULT_PRESET,
        help="difficulty preset (default: medium)",
    )
    parser.add_argument(
        "--waves",
        choices=WAVE_MODES,
        default=None,
        help="tier waves: off, or ascent kind push/ramp (default: preset = push)",
    )
    parser.add_argument(
        "--ascent-height",
        type=float,
        default=None,
        help="push ascent rise in units (default: preset value)",
    )
    parser.add_argument(
        "--secrets",
        choices=SECRET_MODES,
        default=None,
        help="hidden side platforms: on (default) or off",
    )
    parser.add_argument(
        "--theme",
        default=DEFAULT_THEME,
        help=f"map theme name or 'random' (default: {DEFAULT_THEME})",
    )
    parser.add_argument(
        "--time",
        choices=TIME_NAMES,
        default=DEFAULT_TIME,
        help=f"time of day: {TIME_DAY} (theme light) or night (default: {DEFAULT_TIME})",
    )
    parser.add_argument(
        "--no-cvars",
        dest="cvars",
        action="store_false",
        help="leave out the bhop server cvars (logic_auto + point_servercommand)",
    )
    parser.add_argument(
        "--no-validate",
        action="store_true",
        help="skip the reachability validator (also BHOP_SKIP_REACHABILITY=1)",
    )


def default_vmap(cs2_root: Path, name: str) -> Path:
    """``<cs2_root>/content/csgo_addons/bhop_ai/maps/<name>.vmap``."""
    return Path(cs2_root) / "content" / "csgo_addons" / ADDON / "maps" / f"{name}.vmap"


def publish_vpk(vpk: Path, cs2_root: Path, name: str) -> Path:
    """Copy a compiled VPK into ``<cs2_root>/game/csgo/maps`` and return the destination.

    The addon asset registry does not pick up a freshly compiled addon VPK, so
    ``map <name>`` only works when the VPK lives in the shared ``csgo/maps``
    directory and CS2 is launched without ``-addon``.
    """
    dest = Path(cs2_root) / "game" / "csgo" / "maps" / f"{name}.vpk"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(vpk, dest)
    return dest


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bhop_gen", description="CS2 bhop map generator")
    commands = parser.add_subparsers(dest="command", required=True)

    gen_cmd = commands.add_parser("gen", help="write a .vmap")
    gen_cmd.add_argument("--name", required=True, help="map name (bhop_test_v1)")
    gen_cmd.add_argument("--out", help="output .vmap path (default: CS2 addon maps dir)")
    _add_layout_arguments(gen_cmd)

    compile_cmd = commands.add_parser("compile", help="compile an existing .vmap")
    compile_cmd.add_argument("--name", required=True, help="map name (bhop_test_v1)")
    compile_cmd.add_argument("--cs2-root", type=Path, default=DEFAULT_CS2_ROOT)

    both = commands.add_parser("all", help="write a .vmap and compile it")
    both.add_argument("--name", required=True, help="map name (bhop_test_v1)")
    both.add_argument("--out", help="output .vmap path (default: CS2 addon maps dir)")
    both.add_argument("--cs2-root", type=Path, default=DEFAULT_CS2_ROOT)
    _add_layout_arguments(both)

    lab = commands.add_parser("lab", help="write and compile the trigger_push lab")
    lab.add_argument("--name", required=True, help="map name (bhop_push_lab)")
    lab.add_argument("--out", help="output .vmap path (default: CS2 addon maps dir)")
    lab.add_argument("--cs2-root", type=Path, default=DEFAULT_CS2_ROOT)
    lab.add_argument(
        "--theme", default=DEFAULT_THEME, help=f"map theme name (default: {DEFAULT_THEME})"
    )
    lab.add_argument(
        "--time",
        choices=TIME_NAMES,
        default=DEFAULT_TIME,
        help=f"time of day: {TIME_DAY} (theme light) or night (default: {DEFAULT_TIME})",
    )
    return parser


def _generate(
    vmap: Path,
    count: int,
    seed: int = DEFAULT_SEED,
    ramp_every: int | None = DEFAULT_RAMP_EVERY,
    preset: str = DEFAULT_PRESET,
    waves: str | None = None,
    ascent_height: int | float | None = None,
    secrets: str | None = None,
    theme: str | None = None,
    validate: bool = True,
    time: str = DEFAULT_TIME,
    cvars: bool = True,
) -> None:
    """Write ``vmap``; a blocking reachability violation aborts before any write."""
    time_preset = get_time(time)
    trajectory = build_trajectory(
        count, seed, ramp_every, preset, waves, ascent_height, secrets
    )
    preset_theme = resolve_theme(theme, seed)
    print(f"theme: {preset_theme.name}", flush=True)
    print(f"time: {time_preset.name}", flush=True)
    if trajectory is not None and validate:
        report = check_trajectory(trajectory, preset=preset)
        for line in report.lines():
            print(line, flush=True)
        if not report.ok:
            raise ValueError(
                f"reachability: {len(report.violations)} violation(s), no .vmap written"
            )
    document = (
        linear_map(count, theme=preset_theme, time=time_preset, cvars=cvars)
        if trajectory is None
        else trajectory_map(trajectory, preset_theme, time=time_preset, seed=seed, cvars=cvars)
    )
    text = document.dump()
    vmap.parent.mkdir(parents=True, exist_ok=True)
    vmap.write_text(text, encoding="utf-8")
    print(f"wrote {vmap} ({len(text.encode('utf-8'))} bytes)", flush=True)
    if trajectory is not None:
        preview_path = write_preview(trajectory, vmap.with_suffix(".preview.json"))
        print(f"preview: {preview_path}", flush=True)


def _validation_enabled(args: argparse.Namespace) -> bool:
    """Reachability validation is on by default; ``--no-validate`` or the env var disables it."""
    if getattr(args, "no_validate", False):
        return False
    return os.environ.get("BHOP_SKIP_REACHABILITY", "").strip().lower() not in (
        "1",
        "true",
        "yes",
    )


def _stream_line(line: str) -> None:
    """Print one compiler output line immediately without doubling its newline."""
    if not line.endswith("\n"):
        line += "\n"
    print(line, end="", flush=True)


def _compile(vmap: Path, cs2_root: Path) -> CompileResult:
    result = compile_map(vmap, cs2_root=cs2_root, on_line=_stream_line)
    stats = result.stats
    print(f"compiled: {stats.compiled if stats else 'unknown'}")
    print(f"failed: {stats.failed if stats else 'unknown'}")
    print(f"duration: {result.duration_s:.1f}s")
    print(f"vpk: {result.output_vpk}")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse reports usage errors / --help through SystemExit
        return exc.code if isinstance(exc.code, int) else 1

    if not NAME_PATTERN.match(args.name):
        print(
            f"error: invalid map name {args.name!r} (expected {NAME_PATTERN.pattern})",
            file=sys.stderr,
        )
        return 2

    cs2_root = Path(getattr(args, "cs2_root", DEFAULT_CS2_ROOT))
    out = getattr(args, "out", None)
    vmap = Path(out) if out else default_vmap(cs2_root, args.name)

    try:
        if args.command == "lab":
            document = push_lab_map(
                getattr(args, "theme", DEFAULT_THEME), getattr(args, "time", DEFAULT_TIME)
            )
            print(format_lab_report(lab_variants()))
            text = document.dump()
            vmap.parent.mkdir(parents=True, exist_ok=True)
            vmap.write_text(text, encoding="utf-8")
            print(f"wrote {vmap} ({len(text.encode('utf-8'))} bytes)")
        if args.command in ("gen", "all"):
            _generate(
                vmap,
                getattr(args, "count", DEFAULT_COUNT),
                getattr(args, "seed", DEFAULT_SEED),
                getattr(args, "ramp_every", DEFAULT_RAMP_EVERY),
                getattr(args, "preset", DEFAULT_PRESET),
                getattr(args, "waves", None),
                getattr(args, "ascent_height", None),
                getattr(args, "secrets", None),
                getattr(args, "theme", DEFAULT_THEME),
                validate=_validation_enabled(args),
                time=getattr(args, "time", DEFAULT_TIME),
                cvars=getattr(args, "cvars", True),
            )
        if args.command in ("compile", "all", "lab"):
            result = _compile(vmap, cs2_root)
            if not result.ok:
                print(f"error: resourcecompiler failed (exit {result.returncode})", file=sys.stderr)
                return 1
            if args.command in ("all", "lab"):
                dest = publish_vpk(result.output_vpk, cs2_root, args.name)
                print(f"published: {dest}")
    except Exception as exc:  # noqa: BLE001 - the CLI boundary turns failures into exit codes
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
