"""Command line entry point: ``python -m bhop_gen {gen,compile,all}``."""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from dataclasses import replace
from pathlib import Path

from bhop_gen.compiler.runner import DEFAULT_CS2_ROOT, CompileResult, compile_map
from bhop_gen.geometry.trajectory import (
    DEFAULT_WAVE_LEN,
    PRESETS,
    Difficulty,
    TrajectoryParams,
    generate,
)
from bhop_gen.kv3.schema import MapDocument
from bhop_gen.layouts import linear_map, trajectory_map

ADDON: str = "bhop_ai"
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
DEFAULT_COUNT: int = 5
DEFAULT_SEED: int = 0
DEFAULT_RAMP_EVERY: int | None = None
DEFAULT_PRESET: str = "medium"
WAVE_MODES: tuple[str, ...] = ("off", "push", "ramp")


def resolve_ramp_every(ramp_every: int | None, preset: str = DEFAULT_PRESET) -> int:
    """``None`` follows the preset's density; an explicit value always wins (``0`` = no ramps)."""
    if ramp_every is not None:
        return ramp_every
    return int(PRESETS[Difficulty(preset)]["ramp_every"])


def build_document(
    count: int = DEFAULT_COUNT,
    seed: int = DEFAULT_SEED,
    ramp_every: int | None = DEFAULT_RAMP_EVERY,
    preset: str = DEFAULT_PRESET,
    waves: str | None = None,
    ascent_height: int | float | None = None,
) -> MapDocument:
    """Pick the layout: the plain linear row only for the default seed without ramps.

    ``ramp_every=None`` takes the density from ``preset``, so the default call
    ``build_document(count, seed)`` yields the Medium preset with ramps and
    waves, while ``build_document(count, seed, 0)`` keeps the rampless map.
    ``waves`` overrides the preset wave mode: ``"off"`` disables tiers
    (``wave_len=None``), ``"push"``/``"ramp"`` enables them with that ascent.
    """
    every = resolve_ramp_every(ramp_every, preset)
    if seed == DEFAULT_SEED and every == 0:
        return linear_map(count)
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
    params.validate()
    return trajectory_map(generate(params))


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
    return parser


def _generate(
    vmap: Path,
    count: int,
    seed: int = DEFAULT_SEED,
    ramp_every: int | None = DEFAULT_RAMP_EVERY,
    preset: str = DEFAULT_PRESET,
    waves: str | None = None,
    ascent_height: int | float | None = None,
) -> None:
    text = build_document(
        count, seed, ramp_every, preset, waves=waves, ascent_height=ascent_height
    ).dump()
    vmap.parent.mkdir(parents=True, exist_ok=True)
    vmap.write_text(text, encoding="utf-8")
    print(f"wrote {vmap} ({len(text.encode('utf-8'))} bytes)")


def _compile(vmap: Path, cs2_root: Path) -> CompileResult:
    result = compile_map(vmap, cs2_root=cs2_root)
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
        if args.command in ("gen", "all"):
            _generate(
                vmap,
                getattr(args, "count", DEFAULT_COUNT),
                getattr(args, "seed", DEFAULT_SEED),
                getattr(args, "ramp_every", DEFAULT_RAMP_EVERY),
                getattr(args, "preset", DEFAULT_PRESET),
                getattr(args, "waves", None),
                getattr(args, "ascent_height", None),
            )
        if args.command in ("compile", "all"):
            result = _compile(vmap, cs2_root)
            if not result.ok:
                print(f"error: resourcecompiler failed (exit {result.returncode})", file=sys.stderr)
                return 1
            if args.command == "all":
                dest = publish_vpk(result.output_vpk, cs2_root, args.name)
                print(f"published: {dest}")
    except Exception as exc:  # noqa: BLE001 - the CLI boundary turns failures into exit codes
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
