"""Thin wrapper around Valve's ``resourcecompiler.exe``."""

from __future__ import annotations

import queue
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

_REAL_POPEN = subprocess.Popen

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


def _kill_process_tree(proc: subprocess.Popen[str]) -> None:
    """Force-kill ``proc`` and its children (``taskkill /T`` on Windows)."""
    if sys.platform == "win32":
        try:
            killer = _REAL_POPEN(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            killer.wait(timeout=10.0)
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        proc.kill()
    except OSError:
        pass


def _run_streaming(
    command: list[str],
    cwd: Path,
    timeout: float,
    on_line: Callable[[str], None],
) -> tuple[int, str]:
    """Run ``command``, forwarding every output line immediately; return (returncode, log)."""
    proc = subprocess.Popen(
        command,
        cwd=cwd,
        stdin=subprocess.PIPE,
        text=True,
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    if proc.stdin is not None:
        proc.stdin.write("")
        proc.stdin.close()
    lines: queue.Queue[str | None] = queue.Queue()

    def _reader() -> None:
        try:
            if proc.stdout is not None:
                for line in iter(proc.stdout.readline, ""):
                    lines.put(line)
        finally:
            lines.put(None)

    thread = threading.Thread(target=_reader, daemon=True)
    thread.start()
    deadline = time.perf_counter() + timeout
    buffer: list[str] = []
    try:
        while True:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(command, timeout, output="".join(buffer))
            try:
                line = lines.get(timeout=remaining)
            except queue.Empty:
                raise subprocess.TimeoutExpired(
                    command, timeout, output="".join(buffer)
                ) from None
            if line is None:
                break
            buffer.append(line)
            on_line(line)
        returncode = proc.wait(timeout=max(0.0, deadline - time.perf_counter()))
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        thread.join(timeout=2.0)
        raise
    return returncode, "".join(buffer)


def compile_map(
    vmap: Path,
    cs2_root: Path = DEFAULT_CS2_ROOT,
    timeout: float = 1800.0,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    on_line: Callable[[str], None] | None = None,
) -> CompileResult:
    exe = compiler_exe(cs2_root)
    command = build_command(cs2_root, vmap)
    started = time.perf_counter()
    if on_line is None:
        completed = runner(
            command,
            cwd=exe.parent,
            input="",
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
        )
        returncode = completed.returncode
        stdout = completed.stdout or ""
    else:
        returncode, stdout = _run_streaming(command, exe.parent, timeout, on_line)
    duration_s = time.perf_counter() - started
    try:
        stats: CompileStats | None = parse_summary(stdout)
    except ValueError:
        stats = None
    return CompileResult(
        command=command,
        returncode=returncode,
        duration_s=duration_s,
        stdout=stdout,
        stats=stats,
        output_vpk=expected_vpk(cs2_root, vmap),
        vmap=Path(vmap),
    )
