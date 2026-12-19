"""Acceptance snapshot for behaviour-preserving refactors (tech debt pass 2).

The snapshot pins two things: the SHA-256 of the masked ``.vmap`` text for
10 seeds x 3 presets (the CLI ``all`` defaults, generated without touching the
compiler) and the ``TrajectoryParams.validate()`` messages of the cases pinned
in ``tests/test_params_validate.py``.  Usage::

    python scripts/snapshot_hashes.py [--write PATH] [--compare PATH]

Without arguments the snapshot is compared with ``tests/data/hashes_sprint_start.json``
(the current feature baseline, refreshed after each accepted feature step; the older
``hashes_before_pass2.json`` is kept as the pass-2 record)
(exit 0 identical, 1 different, 2 unreadable reference).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from bhop_gen.cli import build_document  # noqa: E402
from bhop_gen.geometry.trajectory import TrajectoryParams  # noqa: E402
from test_params_validate import CASES  # noqa: E402
from test_time import _mask_ids  # noqa: E402  (shared GUID/reference mask)

PRESETS: tuple[str, ...] = ("easy", "medium", "hard")
SEEDS: range = range(10)
DEFAULT_REFERENCE = ROOT / "tests" / "data" / "hashes_sprint_start.json"


def vmap_hashes() -> dict[str, str]:
    """Masked ``.vmap`` SHA-256 per (preset, seed) with the CLI ``all`` defaults."""
    hashes: dict[str, str] = {}
    for preset in PRESETS:
        for seed in SEEDS:
            masked = _mask_ids(build_document(preset=preset, seed=seed).dump())
            hashes[f"vmap/{preset}/{seed}"] = hashlib.sha256(masked.encode()).hexdigest()
    return hashes


def validate_messages() -> dict[str, str]:
    """``str(ValueError)`` reported for every case in ``test_params_validate.CASES``."""
    messages: dict[str, str] = {}
    for index, (overrides, _expected) in enumerate(CASES):
        try:
            TrajectoryParams.for_preset("medium", **overrides)
        except ValueError as exc:
            messages[f"params/{index:02d}"] = str(exc)
        else:
            messages[f"params/{index:02d}"] = "<no error raised>"
    return messages


def build_snapshot() -> dict[str, str]:
    """Full snapshot keyed ``vmap/<preset>/<seed>`` and ``params/<index>``."""
    snapshot = vmap_hashes()
    snapshot.update(validate_messages())
    return dict(sorted(snapshot.items()))


def render(snapshot: dict[str, str]) -> str:
    """Stable JSON text: sorted keys, 2-space indent, trailing newline."""
    return json.dumps(snapshot, indent=2, sort_keys=True) + "\n"


def diff_lines(current: dict[str, str], reference: dict[str, str], limit: int = 30) -> list[str]:
    """Human-readable diff summary (changed/added/removed keys, capped)."""
    changed = sorted(k for k in current if k in reference and current[k] != reference[k])
    added = sorted(k for k in current if k not in reference)
    removed = sorted(k for k in reference if k not in current)
    lines = [f"changed: {k}" for k in changed]
    lines += [f"added: {k}" for k in added]
    lines += [f"removed: {k}" for k in removed]
    if len(lines) > limit:
        hidden = len(lines) - limit + 1
        lines = lines[: limit - 1] + [f"... and {hidden} more differing keys"]
    return lines


def _write(target: Path, snapshot: dict[str, str]) -> int:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render(snapshot), encoding="utf-8")
    print(f"wrote {target} ({len(snapshot)} entries)")
    return 0


def _compare(target: Path) -> int:
    try:
        reference = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"error: cannot read snapshot {target}: {exc}")
        return 2
    current = build_snapshot()
    lines = diff_lines(current, reference)
    if not lines:
        print(f"snapshot: {len(current)} entries identical to {target}")
        return 0
    print(f"snapshot differs from {target} ({len(current)} entries):")
    for line in lines:
        print(line)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="pass-2 refactor acceptance snapshot")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--write", type=Path, help="write the snapshot JSON to this path")
    action.add_argument(
        "--compare", type=Path, default=DEFAULT_REFERENCE, help="reference snapshot JSON"
    )
    args = parser.parse_args(argv)
    if args.write is not None:
        return _write(args.write, build_snapshot())
    return _compare(args.compare)


if __name__ == "__main__":
    raise SystemExit(main())
