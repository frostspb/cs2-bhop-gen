"""Thin wrapper around Valve's ``resourcecompiler.exe``."""

from __future__ import annotations

import re
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CS2_ROOT = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive"
)

_SUMMARY_RE = re.compile(
    r"OK:\s*(\d+)\s+compiled,\s*(\d+)\s+failed,\s*(\d+)\s+skipped",
    re.MULTILINE,
)


def compiler_exe(cs2_root: Path = DEFAULT_CS2_ROOT) -> Path:
    return Path(cs2_root) / "game" / "bin" / "win64" / "resourcecompiler.exe"


def build_command(
    cs2_root: Path,
    vmap: Path,
    extra: Sequence[str] = (),
) -> list[str]:
    return [str(compiler_exe(cs2_root)), "-v", "-i", str(vmap), *extra]


def expected_vpk(cs2_root: Path, vmap: Path) -> Path:
    """Map ``<root>/content/csgo_addons/<addon>/.../x.vmap`` to ``<root>/game/csgo_addons/<addon>/maps/x.vpk``."""
    parts = Path(vmap).parts
    try:
        idx = parts.index("csgo_addons")
    except ValueError:
        raise ValueError(f"vmap is not under a csgo_addons directory: {vmap}") from None
    if idx + 1 >= len(parts):
        raise ValueError(f"cannot derive addon name from vmap path: {vmap}")
    addon = parts[idx + 1]
    return Path(cs2_root) / "game" / "csgo_addons" / addon / "maps" / f"{Path(vmap).stem}.vpk"


@dataclass(frozen=True)
class CompileStats:
    compiled: int
    failed: int
    skipped: int


def parse_summary(log: str) -> CompileStats:
    matches = _SUMMARY_RE.findall(log)
    if not matches:
        raise ValueError("no 'OK: N compiled, N failed, N skipped' line found in log")
    compiled, failed, skipped = matches[-1]
    return CompileStats(int(compiled), int(failed), int(skipped))


@dataclass
class CompileResult:
    command: list[str]
    returncode: int
    duration_s: float
    stdout: str
    stats: CompileStats | None
    output_vpk: Path
    vmap: Path

    @property
    def ok(self) -> bool:
        return (
            self.returncode == 0
            and self.stats is not None
            and self.stats.failed == 0
            and self.output_vpk.exists()
        )


def compile_map(
    vmap: Path,
    cs2_root: Path = DEFAULT_CS2_ROOT,
    timeout: float = 1800.0,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> CompileResult:
    exe = compiler_exe(cs2_root)
    command = build_command(cs2_root, vmap)
    started = time.perf_counter()
    completed = runner(
        command,
        cwd=exe.parent,
        input="",
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
    )
    duration_s = time.perf_counter() - started
    stdout = completed.stdout or ""
    try:
        stats: CompileStats | None = parse_summary(stdout)
    except ValueError:
        stats = None
    return CompileResult(
        command=command,
        returncode=completed.returncode,
        duration_s=duration_s,
        stdout=stdout,
        stats=stats,
        output_vpk=expected_vpk(cs2_root, vmap),
        vmap=Path(vmap),
    )
