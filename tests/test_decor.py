"""Tests for decorative solids (``layouts/decor.py`` and ``layouts/beacons.py``).

Every emitted piece must stay out of the play space: no overlap with platforms,
ramps, chutes, secrets, shafts, teleport catcher slabs or push pads, and no hit
from the route corridor guards.  Geometry rules: trusses under the odd-parity
platforms only, curbs 16 u below the platform top with at most 8 u overhang,
gates outside the footprint with the beam 120 u above the top, and low entry
markers flush with the launch platform top.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from functools import lru_cache
from types import SimpleNamespace

import pytest

from bhop_gen import layouts
from bhop_gen.cli import build_trajectory
from bhop_gen.geometry.aabb import Aabb, overlap
from bhop_gen.geometry.mesh import Box
from bhop_gen.geometry.reachability import check_trajectory
from bhop_gen.layouts.architecture import (
    _chute_corridor_blocked,
    _column_blocks_route,
    _pair_corridor_blocked,
)
from bhop_gen.layouts.beacons import (
    GATE_BEAM_HEIGHT,
    GATE_BEAM_UNDERSIDE,
    GATE_POST_SIZE,
    GATE_SIDE_CLEARANCE,
    MARKER_POST_HEIGHT,
    MARKER_POST_SIZE,
    beacon_pieces,
)
from bhop_gen.layouts.decor import (
    CURB_PROTRUSION,
    CURB_THICKNESS,
    CURB_TOP_DROP,
    DECOR_GLOW,
    DECOR_GLOW_ACCENT,
    DECOR_GLOW_BEAM,
    DECOR_STRUCTURE,
    TRUSS_BEAM_THICKNESS,
    TRUSS_POST_SIZE,
    DecorPiece,
    curb_pieces,
    decor_pieces,
    truss_pieces,
)
from bhop_gen.layouts.rooms import Room

PRESETS = ("easy", "medium", "hard")
ROLES = {DECOR_STRUCTURE, DECOR_GLOW, DECOR_GLOW_ACCENT, DECOR_GLOW_BEAM}


@lru_cache(maxsize=None)
def _case(preset: str, seed: int, count: int = 24):
    traj = build_trajectory(count=count, seed=seed, preset=preset)
    base = layouts.base_slab(traj)
    assert traj is not None and base is not None
    base_top = base.center[2] + base.size[2] / 2.0
    return traj, base_top


def _obstacles(traj) -> list[Aabb]:
    boxes = [platform.aabb for platform in traj.platforms]
    boxes.extend(ramp.aabb for _, ramp in traj.ramp_solids)
    boxes.extend(chute.aabb for _, chute in traj.chutes)
    boxes.extend(secret.box for secret in traj.secrets)
    boxes.extend(
        ascent.shaft_aabb for ascent in traj.ascents if ascent.shaft_aabb is not None
    )
    for volume in layouts.teleport_volumes(traj):
        boxes.extend(
            Aabb.from_center_size(box.center, box.size) for box in volume.boxes
        )
    boxes.extend(
        Aabb.from_center_size(box.center, box.size)
        for box in layouts.push_pad_boxes(traj)
    )
    return boxes


def _assert_safe(piece: DecorPiece, traj, obstacles) -> None:
    assert isinstance(piece, DecorPiece)
    assert piece.role in ROLES
    assert all(value > 0 for value in piece.box.size)
    aabb = Aabb.from_box(piece.box)
    for obstacle in obstacles:
        assert not overlap(aabb, obstacle), f"{piece} overlaps an obstacle"
    assert not _column_blocks_route(aabb, traj)
    assert not _chute_corridor_blocked(aabb, traj)
    assert not _pair_corridor_blocked(aabb, traj)


def _xy_clearance(a: Aabb, b: Aabb) -> float:
    gap_x = max(a.min[0] - b.max[0], b.min[0] - a.max[0])
    gap_y = max(a.min[1] - b.max[1], b.min[1] - a.max[1])
    if gap_x >= 0.0 or gap_y >= 0.0:
        return max(gap_x, gap_y)
    return -1.0


def _contains_xy(outer: Aabb, inner: Aabb, eps: float = 1e-6) -> bool:
    return (
        outer.min[0] - eps <= inner.min[0]
        and inner.max[0] <= outer.max[0] + eps
        and outer.min[1] - eps <= inner.min[1]
        and inner.max[1] <= outer.max[1] + eps
    )


def _selected_curb_indices(traj) -> set[int]:
    selected = {0} | set(traj.checkpoints)
    if traj.finish_platform is not None:
        selected.add(traj.finish_platform)
    for segment_index, _ in traj.chutes:
        selected.add(traj.segments[segment_index].start)
    for segment_index, _ in traj.ramp_pairs:
        selected.add(traj.segments[segment_index].start)
    return {index for index in selected if 0 <= index < len(traj.platforms)}


def test_constants_and_frozen_dataclass() -> None:
    assert DECOR_STRUCTURE == "structure"
    assert DECOR_GLOW == "glow"
    assert DECOR_GLOW_ACCENT == "glow_accent"
    assert DECOR_GLOW_BEAM == "glow_beam"
    assert CURB_TOP_DROP == 16.0
    assert CURB_THICKNESS == 12.0
    assert CURB_PROTRUSION == 8.0
    assert 16.0 <= TRUSS_POST_SIZE <= 24.0
    assert TRUSS_BEAM_THICKNESS == 16.0
    assert 24.0 <= GATE_POST_SIZE <= 32.0
    assert GATE_SIDE_CLEARANCE == 16.0
    assert GATE_BEAM_UNDERSIDE >= 120.0
    assert MARKER_POST_SIZE == 24.0
    assert MARKER_POST_HEIGHT == 48.0
    piece = DecorPiece(Box((0.0, 0.0, 0.0), (1.0, 1.0, 1.0)), DECOR_GLOW)
    with pytest.raises(FrozenInstanceError):
        piece.role = DECOR_GLOW_ACCENT  # type: ignore[misc]


@pytest.mark.parametrize("preset", PRESETS)
def test_every_piece_passes_safety_rule(preset: str) -> None:
    for seed in range(6):
        traj, base_top = _case(preset, seed)
        obstacles = _obstacles(traj)
        pieces = decor_pieces(traj, base_top)
        assert pieces
        assert len(pieces) == (
            len(truss_pieces(traj, base_top))
            + len(curb_pieces(traj))
            + len(beacon_pieces(traj))
        )
        for piece in pieces:
            _assert_safe(piece, traj, obstacles)


def test_categories_are_nonempty_sweep() -> None:
    for preset in PRESETS:
        for seed in range(6):
            traj, base_top = _case(preset, seed)
            assert truss_pieces(traj, base_top), f"{preset}/{seed} truss"
            assert curb_pieces(traj), f"{preset}/{seed} curb"
            assert beacon_pieces(traj), f"{preset}/{seed} beacon"


def test_trusses_under_every_other_platform_not_columns() -> None:
    for preset in PRESETS:
        traj, base_top = _case(preset, 0)
        columns = {index for index, _ in layouts.support_columns(traj, base_top)}
        allowed = {
            index
            for index in range(1, len(traj.platforms), 2)
            if index not in columns
            and index != traj.finish_platform
            and index not in set(traj.checkpoints)
        }
        pieces = truss_pieces(traj, base_top)
        assert len(pieces) <= 3 * len(allowed)
        for piece in pieces:
            aabb = Aabb.from_box(piece.box)
            owners = [
                index
                for index, platform in enumerate(traj.platforms)
                if abs(platform.aabb.min[2] - aabb.max[2]) <= 1e-6
                and _contains_xy(platform.aabb, aabb)
            ]
            assert owners, f"truss piece not under any platform: {piece}"
            assert all(index in allowed for index in owners), (piece, owners, allowed)
            assert all(index % 2 == 1 for index in owners)


def test_truss_posts_and_beam_geometry() -> None:
    traj, base_top = _case("medium", 0)
    pieces = truss_pieces(traj, base_top)
    posts = [piece for piece in pieces if piece.box.size[2] != TRUSS_BEAM_THICKNESS]
    beams = [piece for piece in pieces if piece.box.size[2] == TRUSS_BEAM_THICKNESS]
    assert posts and beams
    for piece in pieces:
        assert piece.role == DECOR_STRUCTURE
        aabb = Aabb.from_box(piece.box)
        owner = next(
            platform
            for platform in traj.platforms
            if abs(platform.aabb.min[2] - aabb.max[2]) <= 1e-6
            and _contains_xy(platform.aabb, aabb)
        )
        assert aabb.max[2] <= owner.center[2] + 1e-6
    for piece in posts:
        assert piece.box.size[0] == TRUSS_POST_SIZE
        assert piece.box.size[1] == TRUSS_POST_SIZE
        assert piece.box.center[2] - piece.box.size[2] / 2.0 == pytest.approx(
            base_top, abs=1e-6
        )
    for piece in beams:
        aabb = Aabb.from_box(piece.box)
        owner = next(
            platform
            for platform in traj.platforms
            if abs(platform.aabb.min[2] - aabb.max[2]) <= 1e-6
            and _contains_xy(platform.aabb, aabb)
        )
        thickness = piece.box.size[0] if piece.box.size[2] == piece.box.size[0] else piece.box.size[1]
        assert min(piece.box.size[0], piece.box.size[1]) == pytest.approx(24.0)
        assert piece.box.size[2] == TRUSS_BEAM_THICKNESS
        assert _contains_xy(owner.aabb, aabb)
        assert thickness > 0.0


def test_curbs_below_platform_and_protrude_at_most_8() -> None:
    for preset in PRESETS:
        for seed in range(3):
            traj, _ = _case(preset, seed)
            pieces = curb_pieces(traj)
            assert pieces
            selected = _selected_curb_indices(traj)
            for piece in pieces:
                assert piece.role == DECOR_GLOW
                aabb = Aabb.from_box(piece.box)
                owners = [
                    index
                    for index, platform in enumerate(traj.platforms)
                    if abs((platform.center[2] - CURB_TOP_DROP) - aabb.max[2]) <= 1e-6
                    and _contains_xy(platform.aabb.expanded(CURB_PROTRUSION), aabb)
                ]
                assert owners, f"curb not around any selected platform: {piece}"
                assert all(index in selected for index in owners)
                owner = traj.platforms[owners[0]]
                assert aabb.min[0] >= owner.aabb.min[0] - CURB_PROTRUSION - 1e-6
                assert aabb.max[0] <= owner.aabb.max[0] + CURB_PROTRUSION + 1e-6
                assert aabb.min[1] >= owner.aabb.min[1] - CURB_PROTRUSION - 1e-6
                assert aabb.max[1] <= owner.aabb.max[1] + CURB_PROTRUSION + 1e-6
                assert piece.box.size[2] == CURB_THICKNESS
                # Curb never covers the platform: its box stays outside the footprint.
                assert not overlap(aabb, owner.aabb)


def test_curbs_selected_platform_coverage() -> None:
    traj, _ = _case("medium", 0)
    selected = _selected_curb_indices(traj)
    assert 0 in selected and traj.finish_platform in selected
    assert set(traj.checkpoints) <= selected
    for segment_index, _ in traj.chutes:
        assert traj.segments[segment_index].start in selected
    for segment_index, _ in traj.ramp_pairs:
        assert traj.segments[segment_index].start in selected
    assert len(curb_pieces(traj)) <= 4 * len(selected)


def _gate_pieces_for(traj) -> list[tuple[DecorPiece, int]]:
    """``(piece, platform_index)`` for every gate post/beam in ``beacon_pieces``."""
    found: list[tuple[DecorPiece, int]] = []
    for piece in beacon_pieces(traj):
        if piece.box.size[2] == MARKER_POST_HEIGHT:
            continue
        aabb = Aabb.from_box(piece.box)
        match = None
        for index, platform in enumerate(traj.platforms):
            top = platform.center[2]
            if piece.box.size[2] == GATE_BEAM_HEIGHT:
                if (
                    abs(aabb.min[2] - (top + GATE_BEAM_UNDERSIDE)) <= 1e-6
                    and abs(piece.box.center[0] - platform.center[0]) <= 1e-6
                    and abs(piece.box.center[1] - platform.center[1]) <= 1e-6
                ):
                    match = index
                    break
            elif piece.role == DECOR_STRUCTURE and abs(aabb.min[2] - top) <= 1e-6:
                dx = abs(piece.box.center[0] - platform.center[0])
                dy = abs(piece.box.center[1] - platform.center[1])
                offset = platform.size[0] / 2.0 + GATE_SIDE_CLEARANCE + GATE_POST_SIZE / 2.0
                offset_y = platform.size[1] / 2.0 + GATE_SIDE_CLEARANCE + GATE_POST_SIZE / 2.0
                if (abs(piece.box.center[1] - platform.center[1]) <= 1e-6 and abs(dx - offset) <= 1e-6) or (
                    abs(piece.box.center[0] - platform.center[0]) <= 1e-6 and abs(dy - offset_y) <= 1e-6
                ):
                    match = index
                    break
        assert match is not None, f"unowned beacon piece {piece}"
        found.append((piece, match))
    return found


def test_gates_on_checkpoints_and_finish() -> None:
    traj, _ = _case("medium", 0)
    gated = _gate_pieces_for(traj)
    by_platform: dict[int, list[DecorPiece]] = {}
    for piece, index in gated:
        by_platform.setdefault(index, []).append(piece)
    expected = set(traj.checkpoints)
    assert traj.finish_platform not in expected
    if traj.finish_platform is not None:
        expected.add(traj.finish_platform)
    assert set(by_platform) == expected
    for index, pieces in by_platform.items():
        platform = traj.platforms[index]
        posts = [piece for piece in pieces if piece.role == DECOR_STRUCTURE]
        beams = [piece for piece in pieces if piece.role != DECOR_STRUCTURE]
        assert len(posts) == 2 and len(beams) == 1
        role = DECOR_GLOW_BEAM if index == traj.finish_platform else DECOR_GLOW_ACCENT
        beam = beams[0]
        assert beam.role == role
        beam_aabb = Aabb.from_box(beam.box)
        assert beam_aabb.min[2] >= platform.center[2] + 120.0 - 1e-6
        for post in posts:
            assert post.box.size == (GATE_POST_SIZE, GATE_POST_SIZE, 144.0)
            post_aabb = Aabb.from_box(post.box)
            assert post_aabb.min[2] == pytest.approx(platform.center[2], abs=1e-6)
            assert _xy_clearance(post_aabb, platform.aabb) >= GATE_SIDE_CLEARANCE - 1e-6
            assert not overlap(post_aabb, platform.aabb)
            inside = _contains_xy(
                Aabb.from_box(beam.box),
                Aabb(
                    (post.box.center[0], post.box.center[1], beam_aabb.min[2]),
                    (post.box.center[0], post.box.center[1], beam_aabb.max[2]),
                ),
            )
            assert inside


def test_checkpoint_gate_roles_and_beam_height() -> None:
    traj, _ = _case("easy", 0)
    gated = _gate_pieces_for(traj)
    roles = {piece.role for piece, index in gated if index == traj.finish_platform}
    assert roles == {DECOR_STRUCTURE, DECOR_GLOW_BEAM}
    checkpoint_roles = {
        piece.role for piece, index in gated if index in set(traj.checkpoints)
    }
    assert checkpoint_roles == {DECOR_STRUCTURE, DECOR_GLOW_ACCENT}


def test_no_finish_gate_without_finish_platform() -> None:
    traj, base_top = _case("medium", 0)
    traj = replace(traj, finish_platform=None)
    pieces = beacon_pieces(traj)
    assert all(piece.role != DECOR_GLOW_BEAM for piece in pieces)
    assert _gate_pieces_for(traj)
    _assert_all_safe(traj, pieces, base_top)


def test_finish_gate_skipped_when_room_encloses_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    traj, base_top = _case("medium", 0)
    index = traj.finish_platform
    assert index is not None
    platform = traj.platforms[index]
    interior = Aabb.from_center_size(
        (platform.center[0], platform.center[1], platform.center[2] + 128.0),
        (448.0, 448.0, 256.0),
    )
    room = Room(
        interior=interior,
        destination=(platform.center[0], platform.center[1], platform.center[2]),
        destination_heading=0.0,
        back_trigger=Box(
            (platform.center[0], platform.center[1], platform.center[2] + 64.0),
            (128.0, 128.0, 128.0),
        ),
        back_target="back",
        back_destination=(0.0, 0.0, 0.0),
        back_heading=0.0,
    )
    monkeypatch.setattr(layouts, "finish_zone", lambda trajectory: SimpleNamespace(room=room))
    pieces = beacon_pieces(traj)
    assert all(piece.role != DECOR_GLOW_BEAM for piece in pieces)
    assert all(index != traj.finish_platform for _, index in _gate_pieces_for(traj))


def test_gate_dropped_when_one_post_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    traj, base_top = _case("medium", 0)
    gated = _gate_pieces_for(traj)
    post, index = next(
        (piece, idx)
        for piece, idx in gated
        if piece.role == DECOR_STRUCTURE and idx in set(traj.checkpoints)
    )
    blocker = Box(center=post.box.center, size=(40.0, 40.0, 40.0))
    volume = SimpleNamespace(tier_index=99, boxes=(blocker,))
    monkeypatch.setattr(layouts, "teleport_volumes", lambda trajectory: (volume,))
    after = _gate_pieces_for(traj)
    assert all(idx != index for _, idx in after), "gate with blocked post must vanish"
    _assert_all_safe(traj, beacon_pieces(traj), base_top)


def test_entry_markers_start_and_launch_edges() -> None:
    traj, _ = _case("medium", 0)
    pieces = beacon_pieces(traj)
    markers = [piece for piece in pieces if piece.box.size[2] == MARKER_POST_HEIGHT]
    start = [piece for piece in markers if piece.role == DECOR_GLOW]
    accent = [piece for piece in markers if piece.role == DECOR_GLOW_ACCENT]
    assert len(start) == 2
    assert accent, "chutes/pairs on medium/0 must produce entry markers"
    for piece in markers:
        assert piece.box.size == (MARKER_POST_SIZE, MARKER_POST_SIZE, MARKER_POST_HEIGHT)
        aabb = Aabb.from_box(piece.box)
        owners = [
            platform
            for platform in traj.platforms
            if abs(aabb.max[2] - platform.center[2]) <= 1e-6
        ]
        assert owners, f"marker top is not flush with a platform top: {piece}"
        assert any(
            _xy_clearance(aabb, platform.aabb) >= 0.0 for platform in owners
        )
        assert all(not overlap(aabb, platform.aabb) for platform in owners)
    start_platform = traj.platforms[0]
    from bhop_gen.geometry.trajectory import unit_direction

    dx, dy = unit_direction(start_platform.heading)
    for piece in start:
        offset_x = piece.box.center[0] - start_platform.center[0]
        offset_y = piece.box.center[1] - start_platform.center[1]
        assert offset_x * dx + offset_y * dy < 0.0, "start markers must sit behind spawn"


def test_no_entry_markers_without_pairs_or_chutes() -> None:
    traj, _ = _case("medium", 0)
    plain = replace(traj, ramp_pairs=(), chutes=())
    markers = [
        piece
        for piece in beacon_pieces(plain)
        if piece.box.size[2] == MARKER_POST_HEIGHT
    ]
    assert all(piece.role == DECOR_GLOW for piece in markers)
    assert len(markers) == 2
    assert truss_pieces(plain, _case("medium", 0)[1])


def test_determinism_all_categories() -> None:
    traj, base_top = _case("medium", 1)
    for first, second in (
        (truss_pieces(traj, base_top), truss_pieces(traj, base_top)),
        (curb_pieces(traj), curb_pieces(traj)),
        (beacon_pieces(traj), beacon_pieces(traj)),
        (decor_pieces(traj, base_top), decor_pieces(traj, base_top)),
    ):
        assert first == second
        assert isinstance(first, tuple)
        assert all(isinstance(piece, DecorPiece) for piece in first)


def test_empty_trajectory_returns_empty() -> None:
    traj, base_top = _case("medium", 0)
    empty = replace(traj, platforms=(), segments=(), ramps=(), ramp_pairs=(), chutes=())
    assert truss_pieces(empty, base_top) == ()
    assert curb_pieces(empty) == ()
    assert beacon_pieces(empty) == ()
    assert decor_pieces(empty, base_top) == ()


def _assert_all_safe(traj, pieces, base_top) -> None:
    assert isinstance(base_top, float)
    obstacles = _obstacles(traj)
    for piece in pieces:
        _assert_safe(piece, traj, obstacles)


def test_validate_report_unchanged_and_clean_for_easy_medium() -> None:
    for preset in PRESETS:
        for seed in range(3):
            traj, base_top = _case(preset, seed)
            before = check_trajectory(traj)
            decor_pieces(traj, base_top)
            after = check_trajectory(traj)
            assert after == before
            assert after.violations == check_trajectory(traj).violations
            if preset in ("easy", "medium"):
                assert not after.violations, (preset, seed, after.violations)


def test_pieces_have_positive_sizes_and_known_roles_sweep() -> None:
    for preset in PRESETS:
        for seed in range(2):
            traj, base_top = _case(preset, seed)
            for piece in decor_pieces(traj, base_top):
                assert all(value > 0.0 for value in piece.box.size)
                assert piece.role in ROLES


def test_decor_pieces_order_and_concatenation() -> None:
    traj, base_top = _case("hard", 0)
    combined = decor_pieces(traj, base_top)
    expected = (
        truss_pieces(traj, base_top)
        + curb_pieces(traj)
        + beacon_pieces(traj)
    )
    assert combined == expected
    split = len(truss_pieces(traj, base_top))
    assert combined[split : split + len(curb_pieces(traj))] == curb_pieces(traj)
