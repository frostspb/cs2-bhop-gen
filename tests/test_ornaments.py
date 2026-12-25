"""Emission of decor pieces and skyline towers into the map document."""

from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache

import pytest

from bhop_gen import layouts
from bhop_gen.geometry.aabb import Aabb
from bhop_gen.geometry.mesh import Box, mesh_world_aabb
from bhop_gen.geometry.trajectory import TrajectoryParams, generate
from bhop_gen.kv3 import Element
from bhop_gen.kv3.schema import MapDocument
from bhop_gen.layouts import (
    architecture_boxes,
    decor_pieces,
    linear_map,
    ornaments,
    push_pad_boxes,
    room_supports,
    skyline_boxes,
    trajectory_map,
    zone_boxes,
)
from bhop_gen.layouts.decor import (
    DECOR_GLOW,
    DECOR_GLOW_ACCENT,
    DECOR_GLOW_BEAM,
    DECOR_STRUCTURE,
    DecorPiece,
)
from bhop_gen.layouts.ornaments import emit_decor, emit_skyline
from bhop_gen.themes import get_theme, load_themes

DECOR_MATERIALS = {
    DECOR_STRUCTURE: "base_alt",
    DECOR_GLOW: "glow",
    DECOR_GLOW_ACCENT: "glow_accent",
    DECOR_GLOW_BEAM: "glow_beam",
}

REEXPORTED = (
    "emit_decor",
    "emit_skyline",
    "DecorPiece",
    "DECOR_STRUCTURE",
    "DECOR_GLOW",
    "DECOR_GLOW_ACCENT",
    "DECOR_GLOW_BEAM",
    "decor_pieces",
    "truss_pieces",
    "curb_pieces",
    "beacon_pieces",
    "skyline_boxes",
    "route_box",
    "SKYLINE_MARGIN",
    "SKYLINE_RING_WIDTH",
    "SKYLINE_HEIGHT_MIN",
    "SKYLINE_HEIGHT_MAX",
    "SKYLINE_FOOTPRINT_MIN",
    "SKYLINE_FOOTPRINT_MAX",
    "SKYLINE_COUNT_MIN",
    "SKYLINE_COUNT_MAX",
    "SKYLINE_PERIMETER_PER_TOWER",
    "SKYLINE_SPACING",
    "SKYLINE_ATTEMPTS",
    "SKYLINE_TIERS_MAX",
    "SKYLINE_TAPER_MIN",
    "SKYLINE_TAPER_MAX",
    "SKYLINE_SEED_NAMESPACE",
    "SKYLINE_VARIANT_COUNT",
)


def _mesh_material(mesh: Element) -> str:
    mesh_data = mesh.get("meshData")
    assert isinstance(mesh_data, Element)
    materials = mesh_data.get("materials")
    assert isinstance(materials, list) and len(materials) == 1
    return materials[0]


def _assert_mesh_box(mesh: Element, box: Box) -> None:
    low, high = mesh_world_aabb(mesh)
    aabb = Aabb.from_box(box)
    assert low == pytest.approx(aabb.min, abs=1e-6)
    assert high == pytest.approx(aabb.max, abs=1e-6)


@lru_cache(maxsize=None)
def _sample():
    traj = generate(TrajectoryParams.for_preset("medium", count=25, seed=1))
    architecture = architecture_boxes(traj)
    base = architecture[0]
    base_top = base.center[2] + base.size[2] / 2.0
    return traj, architecture, base, base_top


def _decor_offset(traj, architecture) -> int:
    """World-mesh index of the first decor piece in ``trajectory_map`` order."""
    return (
        len(traj.platforms)
        + len(traj.ramps)
        + 2 * len(traj.ramp_pairs)
        + 3 * len(traj.chutes)
        + len(architecture)
        + len(zone_boxes(traj))
        + len(room_supports(traj))
    )


def test_decor_meshes_match_pieces_roles_and_boxes() -> None:
    traj, architecture, _, base_top = _sample()
    theme = get_theme("hazard_industrial")
    document = trajectory_map(traj, theme.name)
    meshes = document.world_meshes()
    decor = decor_pieces(traj, base_top)
    assert decor, "sample trajectory must carry decor"
    offset = _decor_offset(traj, architecture)
    expected = {role: getattr(theme, slot) for role, slot in DECOR_MATERIALS.items()}
    slice_meshes = meshes[offset : offset + len(decor)]
    assert len(slice_meshes) == len(decor)
    for mesh, piece in zip(slice_meshes, decor):
        assert _mesh_material(mesh) == expected[piece.role]
        _assert_mesh_box(mesh, piece.box)
    counts = Counter(_mesh_material(mesh) for mesh in slice_meshes)
    role_counts = Counter(expected[piece.role] for piece in decor)
    assert counts == role_counts


def test_skyline_meshes_match_towers_and_materials() -> None:
    traj, architecture, base, base_top = _sample()
    theme = get_theme("hazard_industrial")
    document = trajectory_map(traj, theme.name)
    meshes = document.world_meshes()
    skyline = skyline_boxes(traj, base, 0, len(theme.skyline))
    assert skyline, "sample trajectory must carry skyline towers"
    offset = _decor_offset(traj, architecture) + len(decor_pieces(traj, base_top))
    slice_meshes = meshes[offset : offset + len(skyline)]
    assert len(slice_meshes) == len(skyline)
    for mesh, (box, variant) in zip(slice_meshes, skyline):
        assert _mesh_material(mesh) == theme.skyline[variant]
        _assert_mesh_box(mesh, box)
    counts = Counter(_mesh_material(mesh) for mesh in slice_meshes)
    variant_counts = Counter(theme.skyline[variant] for _, variant in skyline)
    assert counts == variant_counts
    # Push pads stay the last world meshes, after decor and skyline.
    pads = push_pad_boxes(traj)
    assert offset + len(skyline) + len(pads) == len(meshes)


def test_decor_materials_are_exactly_theme_slots_for_every_theme() -> None:
    traj, architecture, _, base_top = _sample()
    decor = decor_pieces(traj, base_top)
    roles = {piece.role for piece in decor}
    assert roles == set(DECOR_MATERIALS)
    offset = _decor_offset(traj, architecture)
    for name in sorted(load_themes()):
        theme = get_theme(name)
        document = trajectory_map(traj, name)
        slice_meshes = document.world_meshes()[offset : offset + len(decor)]
        materials = {_mesh_material(mesh) for mesh in slice_meshes}
        expected = {getattr(theme, DECOR_MATERIALS[role]) for role in roles}
        assert materials == expected


def test_skyline_materials_follow_theme_variant_list() -> None:
    traj, architecture, base, base_top = _sample()
    offset = _decor_offset(traj, architecture) + len(decor_pieces(traj, base_top))
    for name in sorted(load_themes()):
        theme = get_theme(name)
        assert theme.skyline
        skyline = skyline_boxes(traj, base, 0, len(theme.skyline))
        assert skyline
        document = trajectory_map(traj, name)
        slice_meshes = document.world_meshes()[offset : offset + len(skyline)]
        assert len(slice_meshes) == len(skyline)
        for mesh, (_, variant) in zip(slice_meshes, skyline):
            assert 0 <= variant < len(theme.skyline)
            assert _mesh_material(mesh) == theme.skyline[variant]


def test_skyline_without_base_is_a_no_op() -> None:
    traj, _, _, _ = _sample()
    theme = get_theme("hazard_industrial")
    assert skyline_boxes(traj, None, 0) == ()
    document = MapDocument.from_template()
    document.clear_world()
    document.platform(Box(center=(0.0, 0.0, 0.0), size=(64.0, 64.0, 64.0)))
    emit_skyline(document, traj, None, 0, theme)
    assert len(document.world_meshes()) == 1


def test_emit_decor_skips_nothing_for_safe_pieces_and_rejects_bad_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    traj, _, _, base_top = _sample()
    theme = get_theme("hazard_industrial")
    document = MapDocument.from_template()
    document.clear_world()
    pieces = decor_pieces(traj, base_top)
    emit_decor(document, traj, theme, base_top)
    assert len(document.world_meshes()) == len(pieces)

    monkeypatch.setattr(
        ornaments,
        "decor_pieces",
        lambda *_args: (DecorPiece(Box(center=(0.0, 0.0, 0.0), size=(8.0, 8.0, 8.0)), "bogus"),),
    )
    with pytest.raises(ValueError, match="unknown decor role"):
        emit_decor(document, traj, theme, base_top)


def test_linear_map_has_no_decor_or_skyline_materials() -> None:
    theme = get_theme("hazard_industrial")
    document = linear_map(7, theme=theme.name)
    materials = {_mesh_material(mesh) for mesh in document.world_meshes()}
    forbidden = {theme.glow, theme.glow_accent, theme.glow_beam, *theme.skyline}
    assert materials <= {theme.base, theme.base_alt}
    assert materials.isdisjoint(forbidden)


def _mask_ids(text: str) -> str:
    text = re.sub(
        r'"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"',
        '"<guid>"',
        text,
    )
    return re.sub(r'("referenceID" "uint64" )"0x[0-9a-fA-F]+"', r'\1"<ref>"', text)


def test_trajectory_map_is_deterministic_for_fixed_seed() -> None:
    traj, architecture, base, base_top = _sample()
    assert skyline_boxes(traj, base, 0)
    assert decor_pieces(traj, base_top)
    first = trajectory_map(traj, "hazard_industrial", seed=0)
    second = trajectory_map(traj, "hazard_industrial", seed=0)
    assert _mask_ids(first.dump()) == _mask_ids(second.dump())


def test_reexports_in_layouts_package() -> None:
    for name in REEXPORTED:
        assert hasattr(layouts, name), name
        assert name in layouts.__all__, name
    assert layouts.emit_decor is ornaments.emit_decor
    assert layouts.emit_skyline is ornaments.emit_skyline
