"""Fall catcher (safety trigger) rule and layout-zone accessors."""

from __future__ import annotations

from typing import List, Sequence, Tuple

from ..aabb import Aabb
from ..trajectory import (
    Trajectory,
    unit_direction,
)
from .constants import _EPS, CATCHER_SAMPLES
from .geom import _box_top, _takeoff, _volume_boxes
from .model import Violation


def _safety_trigger(trajectory: Trajectory, volumes: Sequence):
    """Whole-map fall catcher from :mod:`bhop_gen.layouts` (``None`` when absent)."""
    try:
        from bhop_gen.layouts import safety_trigger

        return safety_trigger(trajectory, volumes)
    except Exception:  # noqa: BLE001 - diagnostics must not crash on a layout quirk
        return None


def _base_top(trajectory: Trajectory, volumes: Sequence) -> float | None:
    """Top Z of the base slab (``None`` when the layout emits no slab)."""
    try:
        from bhop_gen.layouts import base_slab

        base = base_slab(trajectory, volumes)
    except Exception:  # noqa: BLE001
        return None
    if base is None:
        return None
    return _box_top(base)


def _check_catcher(
    trajectory: Trajectory,
    volumes: Sequence,
    platforms: Sequence,
    violations: List[Violation],
) -> None:
    """Rule 5: a fall trigger strictly above the base slab lies under every segment.

    Per-tier catcher slabs plus the whole-map safety trigger must cover the XY
    line from every take-off point to its landing centre; a catcher whose top
    is not above the base slab cannot catch anything.
    """
    base_top = _base_top(trajectory, volumes)
    if base_top is None:
        return
    catchers: List[Tuple[str, Aabb]] = []
    for volume in volumes:
        for box in _volume_boxes(volume):
            catchers.append(
                (f"tier {getattr(volume, 'tier_index', '?')} catcher", Aabb.from_box(box))
            )
    safety = _safety_trigger(trajectory, volumes)
    if safety is not None and getattr(safety, "box", None) is not None:
        catchers.append(("safety trigger", Aabb.from_box(safety.box)))
    for label, catcher in catchers:
        if catcher.max[2] <= base_top + _EPS:
            violations.append(
                Violation(
                    "catcher_below_base",
                    None,
                    (
                        f"{label} top {catcher.max[2]:.1f} is not above the base slab "
                        f"top {base_top:.1f}"
                    ),
                    {"item": label, "top": catcher.max[2], "base_top": base_top},
                    severity="error",
                )
            )
    for index, segment in enumerate(trajectory.segments):
        if not (0 <= segment.start < len(platforms) and 0 <= segment.end < len(platforms)):
            continue
        departure = platforms[segment.start]
        landing = platforms[segment.end]
        start = _takeoff(departure, unit_direction(departure.heading))
        finish_point = (landing.center[0], landing.center[1])
        for sample_index in range(CATCHER_SAMPLES):
            frac = sample_index / (CATCHER_SAMPLES - 1)
            x = start[0] + (finish_point[0] - start[0]) * frac
            y = start[1] + (finish_point[1] - start[1]) * frac
            covered = any(
                catcher.min[0] - _EPS <= x <= catcher.max[0] + _EPS
                and catcher.min[1] - _EPS <= y <= catcher.max[1] + _EPS
                and catcher.max[2] > base_top + _EPS
                and catcher.max[2] < departure.center[2]
                for _, catcher in catchers
            )
            if not covered:
                violations.append(
                    Violation(
                        "segment_without_catcher",
                        index,
                        (
                            f"segment {index}: no fall trigger above the base slab "
                            f"under sample {sample_index}/{CATCHER_SAMPLES - 1} "
                            f"({x:.0f}, {y:.0f})"
                        ),
                        {
                            "sample": sample_index,
                            "point": (x, y),
                            "base_top": base_top,
                        },
                        severity="error",
                    )
                )
                break


# --- lazy layout accessors (layouts imports trajectory; keep this local) ----


def _teleport_volumes(trajectory: Trajectory):
    """Per-tier fall teleports from :mod:`bhop_gen.layouts` (empty on failure)."""
    try:
        from bhop_gen.layouts import teleport_volumes

        return teleport_volumes(trajectory)
    except Exception:  # noqa: BLE001 - diagnostics must not crash on a layout quirk
        return ()


def _finish_zone(trajectory: Trajectory):
    """Finish zone from :mod:`bhop_gen.layouts` (``None`` when absent)."""
    try:
        from bhop_gen.layouts import finish_zone

        return finish_zone(trajectory)
    except Exception:  # noqa: BLE001 - diagnostics must not crash on a layout quirk
        return None


def _secret_zones(trajectory: Trajectory):
    """Secret zones from :mod:`bhop_gen.layouts` (empty when absent)."""
    try:
        from bhop_gen.layouts import secret_zones

        return secret_zones(trajectory)
    except Exception:  # noqa: BLE001 - diagnostics must not crash on a layout quirk
        return ()
