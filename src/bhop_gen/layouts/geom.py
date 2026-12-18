"""Pure XY helpers shared by the fall catchers and the rooms: splitting a
container minus obstacles into free rectangles, and nudging a
teleport destination off the triggers on its floor.
"""

from __future__ import annotations

from typing import Tuple

from bhop_gen.geometry.aabb import Aabb

#: Smallest leftover rectangle kept when splitting a tier's catcher footprint.
TELEPORT_SPLIT_MIN: float = 64.0


#: Teleport destinations sit this far above their floor (16..32 u is the
#: validator's accepted band; 32 is the top of it).
DESTINATION_HEIGHT: float = 32.0

#: A nudged destination stays at least this far inside its platform edge.
DESTINATION_EDGE_INSET: float = 16.0


_EPS: float = 1e-6

#: An axis-aligned XY rectangle ``(x0, y0, x1, y1)``.
_Rect = Tuple[float, float, float, float]


def _nudge_destination(
    center: Tuple[float, float],
    floor_z: float,
    floor_aabb: Aabb,
    triggers: Tuple[Aabb, ...] | list[Aabb],
) -> Tuple[float, float, float]:
    """Destination point inside ``floor_aabb`` XY and outside every trigger.

    Starts at ``center`` and, when that point lies inside a
    ``trigger_teleport``, walks a small grid toward the platform edges (staying
    ``DESTINATION_EDGE_INSET`` inside) until a free point is found.
    """
    z = floor_z + DESTINATION_HEIGHT
    half_x = floor_aabb.size[0] / 2.0
    half_y = floor_aabb.size[1] / 2.0
    inset_x = min(DESTINATION_EDGE_INSET, half_x / 2.0)
    inset_y = min(DESTINATION_EDGE_INSET, half_y / 2.0)
    step_x = half_x - inset_x
    step_y = half_y - inset_y
    candidates = [(center[0], center[1])]
    for fraction in (0.5, 1.0):
        for fx, fy in (
            (1.0, 0.0),
            (-1.0, 0.0),
            (0.0, 1.0),
            (0.0, -1.0),
            (1.0, 1.0),
            (1.0, -1.0),
            (-1.0, 1.0),
            (-1.0, -1.0),
        ):
            candidates.append(
                (center[0] + fx * fraction * step_x, center[1] + fy * fraction * step_y)
            )
    for x, y in candidates:
        if not (
            floor_aabb.min[0] - _EPS <= x <= floor_aabb.max[0] + _EPS
            and floor_aabb.min[1] - _EPS <= y <= floor_aabb.max[1] + _EPS
        ):
            continue
        point = (x, y, z)
        if any(trigger.contains_point(point, _EPS) for trigger in triggers):
            continue
        return point
    return (center[0], center[1], z)


def _clipped_grid(
    container: _Rect, obstacles: Tuple[_Rect, ...]
) -> Tuple[list[_Rect], list[float], list[float]]:
    """Obstacles clipped to ``container`` plus the sorted grid lines through their edges."""
    low_x, low_y, high_x, high_y = container
    xs = {low_x, high_x}
    ys = {low_y, high_y}
    clipped: list[_Rect] = []
    for obs_x0, obs_y0, obs_x1, obs_y1 in obstacles:
        x0 = max(obs_x0, low_x)
        x1 = min(obs_x1, high_x)
        y0 = max(obs_y0, low_y)
        y1 = min(obs_y1, high_y)
        if x1 - x0 <= _EPS or y1 - y0 <= _EPS:
            continue
        clipped.append((x0, y0, x1, y1))
        xs.update((x0, x1))
        ys.update((y0, y1))
    return clipped, sorted(xs), sorted(ys)


def _free_cells(
    clipped: list[_Rect], xs: list[float], ys: list[float]
) -> set[Tuple[int, int]]:
    """Grid cells whose centre lies in no clipped obstacle."""
    cells: set[Tuple[int, int]] = set()
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            mid_x = (xs[i] + xs[i + 1]) / 2.0
            mid_y = (ys[j] + ys[j + 1]) / 2.0
            if any(
                x0 + _EPS < mid_x < x1 - _EPS and y0 + _EPS < mid_y < y1 - _EPS
                for x0, y0, x1, y1 in clipped
            ):
                continue
            cells.add((i, j))
    return cells


def _row_strips(
    cells: set[Tuple[int, int]], xs: list[float], ys: list[float]
) -> list[list[float]]:
    """Free cells greedily merged along each row into horizontal strips."""
    rects: list[list[float]] = []
    for j in range(len(ys) - 1):
        i = 0
        while i < len(xs) - 1:
            if (i, j) not in cells:
                i += 1
                continue
            k = i
            while (k + 1, j) in cells:
                k += 1
            rects.append([xs[i], ys[j], xs[k + 1], ys[j + 1]])
            i = k + 1
    return rects


def _merge_stacked(rects: list[list[float]]) -> list[list[float]]:
    """Merge strips that share both X edges and touch along Y (in place)."""
    merged = True
    while merged:
        merged = False
        for a in range(len(rects)):
            for b in range(a + 1, len(rects)):
                first, second = rects[a], rects[b]
                if first[0] != second[0] or first[2] != second[2]:
                    continue
                if abs(first[3] - second[1]) <= _EPS:
                    first[3] = second[3]
                elif abs(second[3] - first[1]) <= _EPS:
                    first[1] = second[1]
                else:
                    continue
                rects.pop(b)
                merged = True
                break
            if merged:
                break
    return rects


def _split_xy_rectangles(
    container: _Rect, obstacles: Tuple[_Rect, ...]
) -> Tuple[_Rect, ...]:
    """Split ``container`` (x0, y0, x1, y1) minus ``obstacles`` into rectangles.

    Uses a coordinate grid through every obstacle edge, keeps the free cells
    and greedily merges them along rows and then columns. Rectangles may touch
    an obstacle edge but never overlap one.
    """
    clipped, xs, ys = _clipped_grid(container, obstacles)
    rects = _merge_stacked(_row_strips(_free_cells(clipped, xs, ys), xs, ys))
    kept = [
        rect
        for rect in rects
        if rect[2] - rect[0] >= TELEPORT_SPLIT_MIN - _EPS
        and rect[3] - rect[1] >= TELEPORT_SPLIT_MIN - _EPS
    ]
    return tuple(tuple(rect) for rect in (kept or rects))
