"""Code-health guard: no source module may outgrow the hard line cap.

The cap keeps modules reviewable and forces a split before a file accretes
into a second 2000-line god-module. ``ALLOWLIST`` is temporary: every entry
must still be over the cap when the test runs, so a split that forgot to drop
its entry fails here instead of silently keeping the exemption alive.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT_ROOT / "src" / "bhop_gen"
PYPROJECT = PROJECT_ROOT / "pyproject.toml"

#: Hard cap (AGENTS.md: files < 350 lines, hard cap 450).
MAX_LINES = 450

#: Modules pending their own split (PLAN.md "Tech debt"), relative to SOURCE_ROOT.
ALLOWLIST = frozenset(
    {
        "geometry/trajectory.py",
        "geometry/reachability.py",
        "kv3/schema.py",
    }
)

#: Under the line cap but still over the complexity limits (wedge_mesh: one
#: block of matrix algebra guarded by golden hashes). Tracked in PLAN.md.
COMPLEXITY_ONLY = frozenset({"geometry/ramps.py"})


def _source_modules() -> dict[str, int]:
    return {
        path.relative_to(SOURCE_ROOT).as_posix(): len(path.read_text(encoding="utf-8").splitlines())
        for path in sorted(SOURCE_ROOT.rglob("*.py"))
    }


def test_every_module_fits_the_line_cap() -> None:
    oversized = {
        name: lines for name, lines in _source_modules().items() if lines > MAX_LINES
    }
    assert oversized.keys() <= ALLOWLIST, (
        f"modules over {MAX_LINES} lines must be split (or added to ALLOWLIST in "
        f"tests/test_code_health.py and to PLAN.md): {oversized}"
    )


def test_allowlist_entries_are_still_oversized() -> None:
    modules = _source_modules()
    stale = sorted(
        name
        for name, lines in modules.items()
        if name in ALLOWLIST and lines <= MAX_LINES
    )
    missing = sorted(ALLOWLIST - modules.keys())
    assert not stale and not missing, (
        f"drop these from ALLOWLIST (split or gone): stale={stale}, missing={missing}"
    )


def test_ruff_complexity_ignores_match_the_allowlist() -> None:
    """``per-file-ignores`` for PLR0912/PLR0915 must exempt exactly the tracked set."""
    assert not (ALLOWLIST & COMPLEXITY_ONLY), "a module is both oversized and complexity-only"
    config = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    ignores = config["tool"]["ruff"]["lint"]["per-file-ignores"]
    waived = {
        pattern.removeprefix("src/bhop_gen/").rstrip("/")
        for pattern, codes in ignores.items()
        if {"PLR0912", "PLR0915"} & set(codes) and pattern.startswith("src/")
    }
    expected = ALLOWLIST | COMPLEXITY_ONLY
    assert waived == expected, (
        f"ruff per-file-ignores ({sorted(waived)}) and the tracked exemptions "
        f"({sorted(expected)}) diverged"
    )
