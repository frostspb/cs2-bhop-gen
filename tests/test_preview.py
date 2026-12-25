from __future__ import annotations

import json
from pathlib import Path

import pytest

import bhop_gen.cli as cli
from bhop_gen.cli import build_trajectory
from bhop_gen.preview import COORDINATE_NOTE, PREVIEW_VERSION, build_preview, write_preview

VALID_KINDS = {"start", "platform", "ramp", "chute", "push", "finish"}


def test_preview_items_and_schema() -> None:
    trajectory = build_trajectory(count=12, seed=1)
    assert trajectory is not None
    payload = build_preview(trajectory)

    assert payload["version"] == PREVIEW_VERSION
    assert payload["coordinate_note"] == COORDINATE_NOTE
    assert set(payload) == {"version", "coordinate_note", "bounds", "items"}
    items = payload["items"]
    assert items
    assert set(payload["bounds"]) == {"min", "max"}
    for item in items:
        assert item["kind"] in VALID_KINDS
        assert isinstance(item["segment"], int)
        assert len(item["center"]) == 3
        assert len(item["size"]) == 3
        assert all(size > 0 for size in item["size"])
        assert "yaw" not in item or isinstance(item["yaw"], float)
    kinds = {item["kind"] for item in items}
    assert {"start", "platform"} <= kinds


def test_preview_items_inside_bounds() -> None:
    trajectory = build_trajectory(count=24, seed=0)
    assert trajectory is not None
    payload = build_preview(trajectory)
    low = payload["bounds"]["min"]
    high = payload["bounds"]["max"]
    for item in payload["items"]:
        for axis in range(3):
            half = item["size"][axis] / 2.0
            assert item["center"][axis] - half >= low[axis] - 1e-6
            assert item["center"][axis] + half <= high[axis] + 1e-6


def test_write_preview_next_to_vmap(tmp_path: Path) -> None:
    trajectory = build_trajectory(count=6, seed=1)
    assert trajectory is not None
    vmap = tmp_path / "bhop_pv.vmap"
    target = write_preview(trajectory, vmap.with_suffix(".preview.json"))

    assert target == tmp_path / "bhop_pv.preview.json"
    assert target.is_file()
    loaded = json.loads(target.read_text(encoding="utf-8"))
    assert loaded["items"]
    assert loaded["version"] == PREVIEW_VERSION


def test_cli_gen_writes_preview_sidecar(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    vmap = tmp_path / "bhop_pv.vmap"
    code = cli.main(
        ["gen", "--name", "bhop_pv", "--out", str(vmap), "--count", "6", "--seed", "1", "--no-validate"]
    )

    assert code == 0
    preview = tmp_path / "bhop_pv.preview.json"
    assert preview.is_file()
    assert json.loads(preview.read_text(encoding="utf-8"))["items"]
    out = capsys.readouterr().out
    assert f"preview: {preview}" in out


def test_cli_gen_linear_branch_has_no_preview(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    vmap = tmp_path / "bhop_lin.vmap"
    code = cli.main(
        ["gen", "--name", "bhop_lin", "--out", str(vmap), "--count", "6", "--seed", "0", "--ramp-every", "0"]
    )

    assert code == 0
    assert vmap.is_file()
    assert not (tmp_path / "bhop_lin.preview.json").exists()
    assert "preview:" not in capsys.readouterr().out
