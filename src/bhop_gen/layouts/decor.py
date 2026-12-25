"""Decorative solids around platforms: support trusses and glow curbs.

Every returned box is checked by the shared :func:`safe_decor_box` guard: it
must miss every playable solid and trigger volume and pass the route guards of
:mod:`bhop_gen.layouts.architecture`; an unsafe element is skipped silently.
Trusses stand under every other platform (the odd parity, interleaving the
architecture support columns on platform 0, checkpoints and the finish); glow
curbs hug the lower perimeter of the start, finish, checkpoint and entry
platforms below their walking surface.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence, Tuple

from bhop_gen.geometry.aabb import Aabb, overlap
from bhop_gen.geometry.mesh import Box
from bhop_gen.geometry.trajectory import Trajectory

from .architecture import _column_blocks_route  # noqa: PLC2701 - package-internal guard

#: Material roles of the decor pieces (resolved by the theme emitter later).
DECOR_STRUCTURE = "structure"
DECOR_GLOW = "glow"
DECOR_GLOW_ACCENT = "glow_accent"
DECOR_GLOW_BEAM = "glow_beam"

#: Truss posts: slab top up to the platform underside near opposite corners.
TRUSS_POST_SIZE: float = 20.0
TRUSS_POST_INSET: float = 32.0
TRUSS_BEAM_SECTION: float = 24.0
TRUSS_BEAM_THICKNESS: float = 16.0
TRUSS_MIN_HEIGHT: float = 16.0

#: Glow curb strip: protrudes 8 u sideways, top 16 u below the platform top.
CURB_TOP_DROP: float = 16.0
CURB_THICKNESS: float = 12.0
CURB_PROTRUSION: float = 8.0


@dataclass(frozen=True)
class DecorPiece:
    """One decorative brush and its material role."""

    box: Box
    role: str


def obstacle_boxes(trajectory: Trajectory) -> Tuple[Aabb, ...]:
    """Every playable solid and trigger volume decor must never overlap.

    Late-bound ``layouts`` names on purpose (tests monkeypatch them).  The
    teleport volumes are split into their emitted trigger boxes; the push pads
    are the plates standing on the entry platform tops.  The base slab is not
    an obstacle: posts and truss legs stand on its top face (touching only).
    """
    from bhop_gen import layouts  # noqa: PLC0415

    boxes: list[Aabb] = [platform.aabb for platform in trajectory.platforms]
    boxes.extend(ramp.aabb for _, ramp in trajectory.ramp_solids)
    boxes.extend(chute.aabb for _, chute in trajectory.chutes)
    boxes.extend(secret.box for secret in trajectory.secrets)
    boxes.extend(
        ascent.shaft_aabb
        for ascent in trajectory.ascents
        if ascent.shaft_aabb is not None
    )
    for volume in layouts.teleport_volumes(trajectory):
        boxes.extend(
            Aabb.from_center_size(box.center, box.size) for box in volume.boxes
        )
    boxes.extend(
        Aabb.from_center_size(box.center, box.size)
        for box in layouts.push_pad_boxes(trajectory)
    )
    return tuple(boxes)


def safe_decor_box(
    box: Box, trajectory: Trajectory, obstacles: Sequence[Aabb]
) -> bool:
    """True when ``box`` touches no obstacle and blocks no route corridor."""
    aabb = Aabb.from_box(box)
    if any(overlap(aabb, obstacle) for obstacle in obstacles):
        return False
    return not _column_blocks_route(aabb, trajectory)


def _support_indices(trajectory: Trajectory) -> set[int]:
    """Platform indices owned by the architecture support columns."""
    indices = {0} | set(trajectory.checkpoints)
    if trajectory.finish_platform is not None:
        indices.add(trajectory.finish_platform)
    return indices


def _truss_posts(
    platform: Aabb, base_top: float, underside: float
) -> Tuple[Box, Box]:
    """Slim post boxes near two opposite corners from ``base_top`` to ``underside``."""
    half = TRUSS_POST_SIZE / 2.0
    height = underside - base_top
    z = (base_top + underside) / 2.0
    corners = (
        (platform.min[0] + TRUSS_POST_INSET + half, platform.max[1] - TRUSS_POST_INSET - half),
        (platform.max[0] - TRUSS_POST_INSET - half, platform.min[1] + TRUSS_POST_INSET + half),
    )
    boxes = [
        Box(center=(cx, cy, z), size=(TRUSS_POST_SIZE, TRUSS_POST_SIZE, height))
        for cx, cy in corners
    ]
    return boxes[0], boxes[1]


def _truss_beam(platform: Aabb, platform_size: Tuple[float, float], underside: float) -> Box | None:
    """Slim cross beam under the platform, along its longer footprint axis."""
    thickness = TRUSS_BEAM_THICKNESS
    section = TRUSS_BEAM_SECTION
    if platform_size[0] >= platform_size[1]:
        length = platform_size[0] - 2.0 * TRUSS_POST_INSET
        size = (length, section, thickness)
    else:
        length = platform_size[1] - 2.0 * TRUSS_POST_INSET
        size = (section, length, thickness)
    if length <= section:
        return None
    return Box(
        center=(platform.center[0], platform.center[1], underside - thickness / 2.0),
        size=size,
    )


def truss_pieces(trajectory: Trajectory, base_top: float) -> Tuple[DecorPiece, ...]:
    """Truss supports under every other platform (odd parity, skipping columns).

    Each truss is two slim posts from ``base_top`` up to the platform underside
    plus a cross beam under the platform.  Posts and beam are tested separately
    against every obstacle and route guard; a failing post is dropped and a
    truss without any passing post is omitted.
    """
    platforms = trajectory.platforms
    if not platforms:
        return ()
    obstacles = obstacle_boxes(trajectory)
    used = _support_indices(trajectory)
    pieces: list[DecorPiece] = []
    for index in range(1, len(platforms), 2):
        if index in used:
            continue
        platform = platforms[index]
        underside = platform.aabb.min[2]
        if underside - base_top < TRUSS_MIN_HEIGHT:
            continue
        posts = [
            DecorPiece(box, DECOR_STRUCTURE)
            for box in _truss_posts(platform.aabb, base_top, underside)
            if safe_decor_box(box, trajectory, obstacles)
        ]
        if not posts:
            continue
        pieces.extend(posts)
        beam = _truss_beam(
            platform.aabb, (platform.size[0], platform.size[1]), underside
        )
        if beam is not None and safe_decor_box(beam, trajectory, obstacles):
            pieces.append(DecorPiece(beam, DECOR_STRUCTURE))
    return tuple(pieces)


def _curb_indices(trajectory: Trajectory) -> Tuple[int, ...]:
    """Platforms wearing glow curbs: start, finish, checkpoints, pair/chute launch."""
    selected = _support_indices(trajectory)
    for segment_index, _ in trajectory.chutes:
        if 0 <= segment_index < len(trajectory.segments):
            selected.add(trajectory.segments[segment_index].start)
    for segment_index, _ in trajectory.ramp_pairs:
        if 0 <= segment_index < len(trajectory.segments):
            selected.add(trajectory.segments[segment_index].start)
    return tuple(
        index
        for index in sorted(selected)
        if 0 <= index < len(trajectory.platforms)
    )


def _curb_strips(platform: Aabb, top: float) -> Tuple[Box, Box, Box, Box]:
    """Four perimeter strips outside the side faces, tops ``CURB_TOP_DROP`` below ``top``."""
    min_x, min_y = platform.min[0], platform.min[1]
    max_x, max_y = platform.max[0], platform.max[1]
    width, depth = max_x - min_x, max_y - min_y
    centre_x, centre_y = (min_x + max_x) / 2.0, (min_y + max_y) / 2.0
    protrude = CURB_PROTRUSION
    z_top = top - CURB_TOP_DROP
    z = z_top - CURB_THICKNESS / 2.0
    thickness = CURB_THICKNESS
    return (
        Box(
            center=(centre_x, max_y + protrude / 2.0, z),
            size=(width + 2.0 * protrude, protrude, thickness),
        ),
        Box(
            center=(centre_x, min_y - protrude / 2.0, z),
            size=(width + 2.0 * protrude, protrude, thickness),
        ),
        Box(
            center=(max_x + protrude / 2.0, centre_y, z),
            size=(protrude, depth, thickness),
        ),
        Box(
            center=(min_x - protrude / 2.0, centre_y, z),
            size=(protrude, depth, thickness),
        ),
    )


def curb_pieces(trajectory: Trajectory) -> Tuple[DecorPiece, ...]:
    """Glow curb strips around the lower perimeter of selected platforms.

    Each of the four side strips is checked on its own; an unsafe side is
    skipped while the remaining strips stay.
    """
    if not trajectory.platforms:
        return ()
    obstacles = obstacle_boxes(trajectory)
    pieces: list[DecorPiece] = []
    for index in _curb_indices(trajectory):
        platform = trajectory.platforms[index]
        for box in _curb_strips(platform.aabb, platform.center[2]):
            if safe_decor_box(box, trajectory, obstacles):
                pieces.append(DecorPiece(box, DECOR_GLOW))
    return tuple(pieces)


def decor_pieces(trajectory: Trajectory, base_top: float) -> Tuple[DecorPiece, ...]:
    """All decor in emission order: trusses, curbs, then beacons and markers."""
    from .beacons import beacon_pieces  # noqa: PLC0415 - beacons reuses this module's guard

    return (
        truss_pieces(trajectory, base_top)
        + curb_pieces(trajectory)
        + beacon_pieces(trajectory)
    )
