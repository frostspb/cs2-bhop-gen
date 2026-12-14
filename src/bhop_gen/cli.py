"""Command line entry point: ``python -m bhop_gen {gen,compile,all}``."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from bhop_gen.compiler.runner import DEFAULT_CS2_ROOT, compile_map
from bhop_gen.layouts import linear_map

ADDON: str = "bhop_ai"
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
DEFAULT_COUNT: int = 5


def default_vmap(cs2_root: Path, name: str) -> Path:
    """``<cs2_root>/content/csgo_addons/bhop_ai/maps/<name>.vmap``."""
    return Path(cs2_root) / "content" / "csgo_addons" / ADDON / "maps" / f"{name}.vmap"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bhop_gen", description="CS2 bhop map generator")
    commands = parser.add_subparsers(dest="command", required=True)

    generate = commands.add_parser("gen", help="write a .vmap")
    generate.add_argument("--name", required=True, help="map name (bhop_test_v1)")
    generate.add_argument("--out", help="output .vmap path (default: CS2 addon maps dir)")

    compile_cmd = commands.add_parser("compile", help="compile an existing .vmap")
    compile_cmd.add_argument("--name", required=True, help="map name (bhop_test_v1)")
    compile_cmd.add_argument("--cs2-root", type=Path, default=DEFAULT_CS2_ROOT)

    both = commands.add_parser("all", help="write a .vmap and compile it")
    both.add_argument("--name", required=True, help="map name (bhop_test_v1)")
    both.add_argument("--cs2-root", type=Path, default=DEFAULT_CS2_ROOT)
    both.add_argument("--count", type=int, default=DEFAULT_COUNT, help="number of platforms")
    return parser


def _generate(vmap: Path, count: int) -> None:
    text = linear_map(count).dump()
    vmap.parent.mkdir(parents=True, exist_ok=True)
    vmap.write_text(text, encoding="utf-8")
    print(f"wrote {vmap} ({len(text.encode('utf-8'))} bytes)")


def _compile(vmap: Path, cs2_root: Path) -> int:
    result = compile_map(vmap, cs2_root=cs2_root)
    stats = result.stats
    print(f"compiled: {stats.compiled if stats else 'unknown'}")
    print(f"failed: {stats.failed if stats else 'unknown'}")
    print(f"duration: {result.duration_s:.1f}s")
    print(f"vpk: {result.output_vpk}")
    if not result.ok:
        print(f"error: resourcecompiler failed (exit {result.returncode})", file=sys.stderr)
        return 1
    return 0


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
            _generate(vmap, getattr(args, "count", DEFAULT_COUNT))
        if args.command in ("compile", "all"):
            return _compile(vmap, cs2_root)
    except Exception as exc:  # noqa: BLE001 - the CLI boundary turns failures into exit codes
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
