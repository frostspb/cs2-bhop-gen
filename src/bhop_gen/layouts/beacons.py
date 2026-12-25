"""Gate beacons on checkpoint/finish platforms and emissive entry markers.

A gate is two posts outside the platform footprint (at least 16 u clear of its
side faces) joined by a cross beam whose underside sits 120 u above the platform
top: ``glow_beam`` for the finish, ``glow_accent`` for a checkpoint.  A gate is
emitted only when both posts and the beam pass :func:`safe_decor_box`; the
finish gate is skipped when the finish platform is enclosed by its finish room.

Entry markers are pairs of low emissive posts flanking the launch platform's
exit edge for every chute and ramp pair (``glow_accent``) and the spawn side of
platform 0 (``glow``).  Their tops stay flush with the platform top.
"""

from __future__ import annotations

from typing import Tuple

from bhop_gen.geometry.aabb import Aabb, overlap
from bhop_gen.geometry.mesh import Box
from bhop_gen.geometry.trajectory import Trajectory, unit_direction

from .decor import (
    DECOR_GLOW,
    DECOR_GLOW_ACCENT,
    DECOR_GLOW_BEAM,
    DECOR_STRUCTURE,
    DecorPiece,
    obstacle_boxes,
    safe_decor_box,
)

#: Gate posts stand outside the platform footprint and hold the beam high.
GATE_POST_SIZE: float = 28.0
GATE_SIDE_CLEARANCE: float = 16.0
GATE_BEAM_UNDERSIDE: float = 120.0
GATE_BEAM_HEIGHT: float = 24.0
GATE_BEAM_SECTION: float = 24.0

#: Entry marker posts flank the launch edge flush with the platform top.
MARKER_POST_SIZE: float = 24.0
MARKER_POST_HEIGHT: float = 48.0
MARKER_SIDE_CLEARANCE: float = 16.0


def _post_support(half: float, direction: Tuple[float, float]) -> float:
    """Half-extent of a square post of half-width ``half`` along ``direction``."""
    return half * (abs(direction[0]) + abs(direction[1]))


def _gate_axis(platform: Aabb, heading: float) -> int:
    """Dominant footprint axis across the heading (0 = X, 1 = Y)."""
    dx, dy = unit_direction(heading)
    left_x, left_y = -dy, dx
    if abs(left_x) >= abs(left_y):
        return 0
    return 1


def _gate_pieces(
    trajectory: Trajectory, platform, role: str, obstacles
) -> Tuple[DecorPiece, ...]:
    """Posts plus beam of one gate, or ``()`` when any piece is unsafe."""
    top = platform.center[2]
    axis = _gate_axis(platform.aabb, platform.heading)
    half_post = GATE_POST_SIZE / 2.0
    extent = platform.size[axis] / 2.0
    offset = extent + GATE_SIDE_CLEARANCE + half_post
    height = GATE_BEAM_UNDERSIDE + GATE_BEAM_HEIGHT
    cx, cy = platform.center[0], platform.center[1]
    post_centres = (
        (cx + offset, cy) if axis == 0 else (cx, cy + offset),
        (cx - offset, cy) if axis == 0 else (cx, cy - offset),
    )
    posts = tuple(
        Box(
            center=(px, py, top + height / 2.0),
            size=(GATE_POST_SIZE, GATE_POST_SIZE, height),
        )
        for px, py in post_centres
    )
    beam_span = 2.0 * offset + GATE_POST_SIZE
    beam_size = (
        (GATE_BEAM_SECTION, beam_span, GATE_BEAM_HEIGHT)
        if axis == 1
        else (beam_span, GATE_BEAM_SECTION, GATE_BEAM_HEIGHT)
    )
    beam = Box(
        center=(cx, cy, top + GATE_BEAM_UNDERSIDE + GATE_BEAM_HEIGHT / 2.0),
        size=beam_size,
    )
    boxes = posts + (beam,)
    if not all(safe_decor_box(box, trajectory, obstacles) for box in boxes):
        return ()
    pieces = tuple(DecorPiece(box, DECOR_STRUCTURE) for box in posts)
    return pieces + (DecorPiece(beam, role),)


def _finish_enclosed(trajectory: Trajectory, index: int) -> bool:
    """True when a finish room surrounds the finish platform (no gate there)."""
    if index >= len(trajectory.platforms):
        return True
    from bhop_gen import layouts  # noqa: PLC0415 - late-bound for tests

    from .rooms import room_outer_aabb  # noqa: PLC0415

    zone = layouts.finish_zone(trajectory)
    if zone is None:
        return False
    outer = room_outer_aabb(zone.room)
    return overlap(trajectory.platforms[index].aabb, outer)


def _gate_pieces_all(
    trajectory: Trajectory, obstacles
) -> Tuple[DecorPiece, ...]:
    """Gates on checkpoints (``glow_accent``) and the finish (``glow_beam``)."""
    platforms = trajectory.platforms
    gates: list[DecorPiece] = []
    seen: set[int] = set()
    for index in trajectory.checkpoints:
        if not 0 <= index < len(platforms) or index in seen:
            continue
        seen.add(index)
        gates.extend(
            _gate_pieces(trajectory, platforms[index], DECOR_GLOW_ACCENT, obstacles)
        )
    finish = trajectory.finish_platform
    if (
        finish is not None
        and 0 <= finish < len(platforms)
        and finish not in seen
        and not _finish_enclosed(trajectory, finish)
    ):
        gates.extend(
            _gate_pieces(trajectory, platforms[finish], DECOR_GLOW_BEAM, obstacles)
        )
    return tuple(gates)


def _marker_posts(
    platform, edge_direction: Tuple[float, float]
) -> Tuple[Box, Box]:
    """Two low posts flanking the platform edge along ``edge_direction``."""
    dx, dy = edge_direction
    left_x, left_y = -dy, dx
    half = MARKER_POST_SIZE / 2.0
    along_support = (
        abs(dx) * platform.size[0] / 2.0 + abs(dy) * platform.size[1] / 2.0
    )
    lateral_support = (
        abs(left_x) * platform.size[0] / 2.0 + abs(left_y) * platform.size[1] / 2.0
    )
    post_support = _post_support(half, (left_x, left_y))
    lateral = lateral_support + MARKER_SIDE_CLEARANCE + post_support
    top = platform.center[2]
    z = top - MARKER_POST_HEIGHT / 2.0
    base_x = platform.center[0] + dx * along_support
    base_y = platform.center[1] + dy * along_support
    return (
        Box(
            center=(
                base_x - left_x * lateral,
                base_y - left_y * lateral,
                z,
            ),
            size=(MARKER_POST_SIZE, MARKER_POST_SIZE, MARKER_POST_HEIGHT),
        ),
        Box(
            center=(
                base_x + left_x * lateral,
                base_y + left_y * lateral,
                z,
            ),
            size=(MARKER_POST_SIZE, MARKER_POST_SIZE, MARKER_POST_HEIGHT),
        ),
    )


def _entry_markers(
    trajectory: Trajectory, obstacles
) -> Tuple[DecorPiece, ...]:
    """Marker pairs for chute/pair launch edges and the spawn side of platform 0."""
    platforms = trajectory.platforms
    if not platforms:
        return ()
    sources: list[Tuple[int, float, str, bool]] = []
    for segment_index, _ in trajectory.chutes:
        if 0 <= segment_index < len(trajectory.segments):
            start = trajectory.segments[segment_index].start
            if 0 <= start < len(platforms):
                sources.append((start, platforms[start].heading, DECOR_GLOW_ACCENT, False))
    for segment_index, _ in trajectory.ramp_pairs:
        if 0 <= segment_index < len(trajectory.segments):
            start = trajectory.segments[segment_index].start
            if 0 <= start < len(platforms):
                sources.append((start, platforms[start].heading, DECOR_GLOW_ACCENT, False))
    sources.append((0, platforms[0].heading, DECOR_GLOW, True))

    pieces: list[DecorPiece] = []
    seen: set[Tuple[int, str, bool]] = set()
    for index, heading, role, behind in sources:
        key = (index, role, behind)
        if key in seen:
            continue
        seen.add(key)
        dx, dy = unit_direction(heading)
        edge_direction = (-dx, -dy) if behind else (dx, dy)
        for box in _marker_posts(platforms[index], edge_direction):
            if safe_decor_box(box, trajectory, obstacles):
                pieces.append(DecorPiece(box, role))
    return tuple(pieces)


def beacon_pieces(trajectory: Trajectory) -> Tuple[DecorPiece, ...]:
    """Gates on checkpoint/finish platforms, then entry markers."""
    if not trajectory.platforms:
        return ()
    obstacles = obstacle_boxes(trajectory)
    return _gate_pieces_all(trajectory, obstacles) + _entry_markers(
        trajectory, obstacles
    )
