"""Code-health guard: no source module may outgrow the hard line cap.

The cap keeps modules reviewable and forces a split before a file accretes
into a second 2000-line god-module. Complexity waivers live in
``COMPLEXITY_ONLY`` and must match ``ruff`` exactly.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT_ROOT / "src" / "bhop_gen"
PYPROJECT = PROJECT_ROOT / "pyproject.toml"

#: Hard cap (AGENTS.md: files < 350 lines, hard cap 450).
MAX_LINES = 450

#: Under the line cap but still over the complexity limits, relative to
#: SOURCE_ROOT.  ``ramps.py``: ``wedge_mesh`` (matrix algebra guarded by golden
#: hashes).  The rest: pass 2 of the module split (PLAN.md) - functions still to
#: be decomposed one by one.
COMPLEXITY_ONLY = frozenset(
    {
        "geometry/ramps.py",
        "geometry/reachability/destinations.py",
        "geometry/reachability/rules.py",
        "geometry/trajectory/generate.py",
        "geometry/trajectory/plan.py",
        "geometry/trajectory/wave_candidates.py",
        "geometry/trajectory/waves.py",
    }
)


def _source_modules() -> dict[str, int]:
    return {
        path.relative_to(SOURCE_ROOT).as_posix(): len(path.read_text(encoding="utf-8").splitlines())
        for path in sorted(SOURCE_ROOT.rglob("*.py"))
    }


def test_every_module_fits_the_line_cap() -> None:
    oversized = {
        name: lines for name, lines in _source_modules().items() if lines > MAX_LINES
    }
    assert not oversized, f"modules over {MAX_LINES} lines must be split: {oversized}"


def test_ruff_complexity_ignores_match_the_allowlist() -> None:
    """``per-file-ignores`` for PLR0912/PLR0915 must exempt exactly the tracked set."""
    config = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    ignores = config["tool"]["ruff"]["lint"]["per-file-ignores"]
    waived = {
        pattern.removeprefix("src/bhop_gen/").rstrip("/")
        for pattern, codes in ignores.items()
        if {"PLR0912", "PLR0915"} & set(codes) and pattern.startswith("src/")
    }
    expected = COMPLEXITY_ONLY
    assert waived == expected, (
        f"ruff per-file-ignores ({sorted(waived)}) and the tracked exemptions "
        f"({sorted(expected)}) diverged"
    )


def test_complexity_only_entries_still_exist() -> None:
    """A decomposed or removed module must be dropped from ``COMPLEXITY_ONLY``."""
    modules = _source_modules()

    assert not (COMPLEXITY_ONLY - modules.keys()), (
        f"drop these from COMPLEXITY_ONLY (gone or decomposed): {sorted(COMPLEXITY_ONLY - modules.keys())}"
    )
