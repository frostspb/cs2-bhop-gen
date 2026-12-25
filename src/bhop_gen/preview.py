"""Compact trajectory preview sidecar for external viewers (e.g. the C# launcher).

The JSON document is intentionally small and stable so a viewer can draw a
top-down and a side view of the whole course without parsing the binary
``.vmap``::

    {
      "version": 1,
      "coordinate_note": "Source 2 units; z up; platform top = center z",
      "bounds": {"min": [x, y, z], "max": [x, y, z]},
      "items": [
        {"kind": "start"|"platform"|"ramp"|"chute"|"push"|"finish",
         "segment": int, "center": [x, y, z], "size": [x, y, z],
         "yaw": float}
      ]
    }

Every item is an axis-aligned box: ``center``/``size`` are the geometric centre
and extents of its bounds (for platforms the z centre sits half a thickness
below the platform top, which is ``Platform.center[2]`` in the model).  ``yaw``
is the source heading in degrees (0 = +X, 90 = +Y) and is only present when
the source object carries a heading directly (platforms, ramps, chutes); push
shafts have no yaw.  ``segment`` is the traversed segment index for ramps,
chutes and push zones, and the platform index for platform/start/finish items.
A chute is emitted once using the overall AABB of its three trough brushes.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from bhop_gen.geometry.aabb import Aabb
from bhop_gen.geometry.trajectory import Trajectory

PREVIEW_VERSION = 1
COORDINATE_NOTE = "Source 2 units; z up; platform top = center z"


def _vec(values: tuple[float, float, float]) -> list[float]:
    return [round(float(value), 2) for value in values]


def _item(
    kind: str,
    segment: int,
    box: Aabb,
    yaw: float | None = None,
) -> dict[str, object]:
    center = box.center
    size = tuple(box.max[i] - box.min[i] for i in range(3))
    item: dict[str, object] = {
        "kind": kind,
        "segment": int(segment),
        "center": _vec(center),
        "size": _vec(size),
    }
    if yaw is not None:
        item["yaw"] = round(float(yaw), 3)
    return item


def build_preview(trajectory: Trajectory) -> dict[str, object]:
    """Build the preview JSON document for ``trajectory``."""
    platforms = trajectory.platforms
    if not platforms:
        raise ValueError("trajectory must contain at least one platform")

    items: list[dict[str, object]] = []
    for index, platform in enumerate(platforms):
        if index == 0:
            kind = "start"
        elif index == trajectory.finish_platform:
            kind = "finish"
        else:
            kind = "platform"
        box = Aabb.from_center_size(
            (platform.center[0], platform.center[1], platform.center[2] - platform.size[2] / 2.0),
            platform.size,
        )
        items.append(_item(kind, index, box, platform.heading))

    ramp_entries = list(trajectory.ramps)
    for segment, pair in trajectory.ramp_pairs:
        ramp_entries.extend((segment, wedge) for wedge in pair.ramps)
    for segment, ramp in ramp_entries:
        items.append(_item("ramp", segment, ramp.aabb, ramp.heading))

    for segment, chute in trajectory.chutes:
        items.append(_item("chute", segment, chute.aabb, chute.heading))

    for ascent in trajectory.ascents:
        if ascent.kind == "push" and ascent.shaft_aabb is not None:
            items.append(_item("push", ascent.entry_segment, ascent.shaft_aabb))

    low = [
        math.floor(round(min(item["center"][i] - item["size"][i] / 2.0 for item in items) * 100.0, 6))
        / 100.0
        for i in range(3)
    ]
    high = [
        math.ceil(round(max(item["center"][i] + item["size"][i] / 2.0 for item in items) * 100.0, 6))
        / 100.0
        for i in range(3)
    ]
    return {
        "version": PREVIEW_VERSION,
        "coordinate_note": COORDINATE_NOTE,
        "bounds": {"min": low, "max": high},
        "items": items,
    }


def write_preview(trajectory: Trajectory, path: Path) -> Path:
    """Write the preview JSON for ``trajectory`` to ``path`` and return ``path``."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = build_preview(trajectory)
    target.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    return target
