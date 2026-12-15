from __future__ import annotations

import shutil
from pathlib import Path

import pytest

import bhop_gen.cli as cli
from bhop_gen.compiler.runner import CompileResult, CompileStats


def _fake_result(vpk: Path, vmap: Path) -> CompileResult:
    return CompileResult(
        command=["resourcecompiler.exe", "-v", "-i", str(vmap)],
        returncode=0,
        duration_s=0.5,
        stdout=" OK: 15 compiled, 0 failed, 0 skipped, 0m:23s\n",
        stats=CompileStats(15, 0, 0),
        output_vpk=vpk,
        vmap=vmap,
    )


def _recording_copy(calls: list[tuple[Path, Path]]):
    def copy(src, dst):
        calls.append((Path(src), Path(dst)))

    return copy


def test_publish_vpk_creates_parents_and_returns_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "addon" / "pub_t.vpk"
    src.parent.mkdir(parents=True)
    src.write_text("vpk")
    cs2_root = tmp_path / "cs2"

    calls: list[tuple[Path, Path]] = []
    monkeypatch.setattr(shutil, "copy2", _recording_copy(calls))

    dest = cli.publish_vpk(src, cs2_root, "pub_t")

    expected = cs2_root / "game" / "csgo" / "maps" / "pub_t.vpk"
    assert dest == expected
    assert dest.parent.is_dir()
    assert calls == [(src, expected)]


def test_cli_all_publishes_the_vpk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    vmap = tmp_path / "pub_t.vmap"
    vpk = tmp_path / "addon" / "pub_t.vpk"
    vpk.parent.mkdir(parents=True)
    vpk.write_text("vpk")
    cs2_root = tmp_path / "cs2"

    monkeypatch.setattr(cli, "compile_map", lambda *a, **k: _fake_result(vpk, vmap))
    calls: list[tuple[Path, Path]] = []
    monkeypatch.setattr(shutil, "copy2", _recording_copy(calls))

    code = cli.main(["all", "--name", "pub_t", "--out", str(vmap), "--cs2-root", str(cs2_root)])

    assert code == 0
    out = capsys.readouterr().out
    assert "published:" in out
    assert calls == [(vpk, cs2_root / "game" / "csgo" / "maps" / "pub_t.vpk")]


def test_cli_all_publish_failure_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    vmap = tmp_path / "pub_t.vmap"
    vpk = tmp_path / "addon" / "pub_t.vpk"
    vpk.parent.mkdir(parents=True)
    vpk.write_text("vpk")
    cs2_root = tmp_path / "cs2"

    monkeypatch.setattr(cli, "compile_map", lambda *a, **k: _fake_result(vpk, vmap))

    def boom(src, dst):
        raise OSError("no space left on device")

    monkeypatch.setattr(shutil, "copy2", boom)

    code = cli.main(["all", "--name", "pub_t", "--out", str(vmap), "--cs2-root", str(cs2_root)])

    assert code == 1
    assert "error:" in capsys.readouterr().err
