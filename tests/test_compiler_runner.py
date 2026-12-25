from __future__ import annotations

import subprocess
import threading
from pathlib import Path

import pytest

from bhop_gen.compiler import runner as rc

FAKE_ROOT = Path(r"C:\FakeCS2")
VMAP = FAKE_ROOT / "content" / "csgo_addons" / "bhop_ai" / "maps" / "x.vmap"
VPK = FAKE_ROOT / "game" / "csgo_addons" / "bhop_ai" / "maps" / "x.vpk"
EXE = FAKE_ROOT / "game" / "bin" / "win64" / "resourcecompiler.exe"

SUCCESS_LOG = (
    "Starting compile...\n"
    " OK: 15 compiled, 0 failed, 0 skipped, 0m:32s\n"
)


def test_build_command_exact() -> None:
    assert rc.build_command(FAKE_ROOT, VMAP) == [
        str(EXE),
        "-v",
        "-i",
        str(VMAP),
    ]
    assert rc.build_command(FAKE_ROOT, VMAP, extra=["-novpk"]) == [
        str(EXE),
        "-v",
        "-i",
        str(VMAP),
        "-novpk",
    ]


def test_compiler_exe_default_root() -> None:
    assert rc.compiler_exe().name == "resourcecompiler.exe"
    assert rc.compiler_exe().parent.name == "win64"


def test_expected_vpk() -> None:
    assert rc.expected_vpk(FAKE_ROOT, VMAP) == VPK


def test_expected_vpk_rejects_path_outside_csgo_addons() -> None:
    with pytest.raises(ValueError):
        rc.expected_vpk(FAKE_ROOT, FAKE_ROOT / "content" / "somewhere" / "x.vmap")


def test_parse_summary_success() -> None:
    stats = rc.parse_summary(SUCCESS_LOG)
    assert stats == rc.CompileStats(compiled=15, failed=0, skipped=0)


def test_parse_summary_failures_and_last_match() -> None:
    log = (
        " OK: 1 compiled, 0 failed, 0 skipped, 0m:1s\n"
        "some error\n"
        " OK: 3 compiled, 2 failed, 1 skipped, 0m:4s\n"
    )
    stats = rc.parse_summary(log)
    assert stats == rc.CompileStats(compiled=3, failed=2, skipped=1)


def test_parse_summary_missing() -> None:
    with pytest.raises(ValueError):
        rc.parse_summary("nothing useful here\n")


class _FakeRunner:
    def __init__(self, returncode: int, stdout: str) -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.calls: list[tuple[object, dict[str, object]]] = []

    def __call__(self, cmd, **kwargs) -> subprocess.CompletedProcess[str]:
        self.calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, self.returncode, self.stdout, "")


def test_compile_map_success(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    vmap = tmp_path / "content" / "csgo_addons" / "bhop_ai" / "maps" / "x.vmap"
    vmap.parent.mkdir(parents=True)
    vmap.write_text("dummy")
    vpk = tmp_path / "game" / "csgo_addons" / "bhop_ai" / "maps" / "x.vpk"
    vpk.parent.mkdir(parents=True)
    vpk.write_text("vpk")

    fake = _FakeRunner(0, SUCCESS_LOG)
    result = rc.compile_map(vmap, cs2_root=tmp_path, timeout=60.0, runner=fake)

    assert len(fake.calls) == 1
    cmd, kwargs = fake.calls[0]
    expected_exe = tmp_path / "game" / "bin" / "win64" / "resourcecompiler.exe"
    assert cmd == [str(expected_exe), "-v", "-i", str(vmap)]
    assert kwargs["input"] == ""
    assert kwargs["cwd"] == expected_exe.parent
    assert kwargs["capture_output"] is True
    assert kwargs["text"] is True
    assert kwargs["errors"] == "replace"
    assert kwargs["timeout"] == 60.0
    assert result.returncode == 0
    assert result.stats == rc.CompileStats(15, 0, 0)
    assert result.output_vpk == vpk
    assert result.vmap == vmap
    assert result.command == cmd
    assert result.duration_s >= 0
    assert result.ok is True


def test_compile_map_fails_on_nonzero_returncode(tmp_path: Path) -> None:
    vmap = tmp_path / "content" / "csgo_addons" / "bhop_ai" / "maps" / "x.vmap"
    vpk = tmp_path / "game" / "csgo_addons" / "bhop_ai" / "maps" / "x.vpk"
    vpk.parent.mkdir(parents=True)
    vpk.write_text("vpk")

    result = rc.compile_map(
        vmap, cs2_root=tmp_path, runner=_FakeRunner(1, SUCCESS_LOG)
    )
    assert result.ok is False


def test_compile_map_fails_on_failed_stats(tmp_path: Path) -> None:
    vmap = tmp_path / "content" / "csgo_addons" / "bhop_ai" / "maps" / "x.vmap"
    vpk = tmp_path / "game" / "csgo_addons" / "bhop_ai" / "maps" / "x.vpk"
    vpk.parent.mkdir(parents=True)
    vpk.write_text("vpk")

    log = " OK: 3 compiled, 2 failed, 0 skipped, 0m:4s\n"
    result = rc.compile_map(
        vmap, cs2_root=tmp_path, runner=_FakeRunner(0, log)
    )
    assert result.stats == rc.CompileStats(3, 2, 0)
    assert result.ok is False


class _FakeStdin:
    def __init__(self) -> None:
        self.writes: list[str] = []
        self.closed = False

    def write(self, text: str) -> None:
        self.writes.append(text)

    def close(self) -> None:
        self.closed = True


class _FakeStdout:
    def __init__(self, lines: list[str], release) -> None:
        self._lines = list(lines)
        self._release = release

    def readline(self) -> str:
        if self._lines:
            return self._lines.pop(0)
        if self._release is not None:
            self._release.wait()
        return ""


class _FakePopen:
    instances: list["_FakePopen"] = []
    block_after_lines = False

    def __init__(self, cmd, **kwargs) -> None:
        self.cmd = cmd
        self.kwargs = kwargs
        self.pid = 999999
        self.stdin = _FakeStdin()
        self.returncode: int | None = None
        self.killed = False
        self._release = threading.Event() if self.block_after_lines else None
        self.stdout = _FakeStdout(["Starting compile...\n", SUCCESS_LOG.splitlines(True)[-1]], self._release)
        if not self.block_after_lines:
            self.returncode = 0
        _FakePopen.instances.append(self)

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9
        if self._release is not None:
            self._release.set()

    def wait(self, timeout=None) -> int:
        if self.returncode is None:
            self.returncode = 0
        return self.returncode


def test_compile_map_on_line_streams_and_accumulates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vmap = tmp_path / "content" / "csgo_addons" / "bhop_ai" / "maps" / "x.vmap"
    vmap.parent.mkdir(parents=True)
    vmap.write_text("dummy")
    vpk = tmp_path / "game" / "csgo_addons" / "bhop_ai" / "maps" / "x.vpk"
    vpk.parent.mkdir(parents=True)
    vpk.write_text("vpk")

    _FakePopen.instances = []
    _FakePopen.block_after_lines = False
    monkeypatch.setattr(rc.subprocess, "Popen", _FakePopen)
    seen: list[str] = []
    result = rc.compile_map(
        vmap, cs2_root=tmp_path, timeout=60.0, on_line=seen.append
    )

    assert seen == ["Starting compile...\n", SUCCESS_LOG.splitlines(True)[-1]]
    assert result.stdout == "".join(seen)
    assert result.stats == rc.CompileStats(15, 0, 0)
    assert result.returncode == 0
    assert result.ok is True
    proc = _FakePopen.instances[0]
    expected_exe = tmp_path / "game" / "bin" / "win64" / "resourcecompiler.exe"
    assert proc.cmd == [str(expected_exe), "-v", "-i", str(vmap)]
    assert proc.kwargs["cwd"] == expected_exe.parent
    assert proc.kwargs["stdin"] is subprocess.PIPE
    assert proc.kwargs["stdout"] is subprocess.PIPE
    assert proc.kwargs["stderr"] is subprocess.STDOUT
    assert proc.kwargs["text"] is True
    assert proc.kwargs["errors"] == "replace"
    assert proc.stdin.writes == [""]
    assert proc.stdin.closed is True
    assert proc.killed is False


def test_compile_map_on_line_timeout_kills_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vmap = tmp_path / "content" / "csgo_addons" / "bhop_ai" / "maps" / "x.vmap"
    vmap.parent.mkdir(parents=True)
    vmap.write_text("dummy")

    _FakePopen.instances = []
    _FakePopen.block_after_lines = True
    try:
        monkeypatch.setattr(rc.subprocess, "Popen", _FakePopen)
        seen: list[str] = []
        with pytest.raises(subprocess.TimeoutExpired) as excinfo:
            rc.compile_map(vmap, cs2_root=tmp_path, timeout=0.2, on_line=seen.append)
        assert excinfo.value.timeout == 0.2
        assert seen == ["Starting compile...\n", SUCCESS_LOG.splitlines(True)[-1]]
        assert _FakePopen.instances[0].killed is True
    finally:
        _FakePopen.block_after_lines = False
