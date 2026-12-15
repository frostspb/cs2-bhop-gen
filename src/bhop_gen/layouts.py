"""Ready-made map layouts built on top of :mod:`bhop_gen.kv3.schema`."""

from __future__ import annotations

from bhop_gen.geometry.mesh import Box
from bhop_gen.geometry.trajectory import Trajectory
from bhop_gen.kv3.schema import MapDocument

SPAWN_HEIGHT: float = 0.4147644043  # player origin above the platform top
DESTINATION_HEIGHT: float = 0.0000305176  # teleport destination above the top
TELEPORT_MARGIN: float = 1024.0
TELEPORT_LOW_Z: float = -1024.0
TELEPORT_HIGH_Z: float = -64.0


def linear_map(
    count: int = 5,
    size: tuple[float, float, float] = (512, 512, 64),
    gap: float = 128.0,
) -> MapDocument:
    """``count`` platforms in a row along +X, tops at Z = 0, with a fell-off teleport.

    Platform ``i`` is centred at ``(i * (size_x + gap), 0, -size_z / 2)`` so that
    every top surface sits on the Z = 0 plane; the single ``trigger_teleport``
    spans the whole XY footprint (plus a margin) below the platforms.
    """
    if count < 1:
        raise ValueError(f"count must be at least 1, got {count!r}")
    size_x, size_y, size_z = (float(value) for value in size)
    if size_x <= 0 or size_y <= 0 or size_z <= 0:
        raise ValueError(f"size must be positive, got {size!r}")

    document = MapDocument.from_template()
    document.clear_world()

    stride = size_x + float(gap)
    for index in range(count):
        document.platform(
            Box(
                center=(index * stride, 0.0, -size_z / 2),
                size=(size_x, size_y, size_z),
            )
        )

    document.spawn_point((0.0, 0.0, SPAWN_HEIGHT))
    document.sun((0.0, 0.0, 256.0), "45 45 0")
    document.sky((0.0, 4096.0, 0.0))
    document.teleport_destination((0.0, 0.0, DESTINATION_HEIGHT), "tp_startB")

    low_x = -size_x / 2 - TELEPORT_MARGIN
    high_x = (count - 1) * stride + size_x / 2 + TELEPORT_MARGIN
    low_y = -size_y / 2 - TELEPORT_MARGIN
    high_y = size_y / 2 + TELEPORT_MARGIN
    document.trigger_teleport(
        Box(
            center=((low_x + high_x) / 2, (low_y + high_y) / 2, (TELEPORT_LOW_Z + TELEPORT_HIGH_Z) / 2),
            size=(high_x - low_x, high_y - low_y, TELEPORT_HIGH_Z - TELEPORT_LOW_Z),
        ),
        "tp_startB",
    )
    return document


TELEPORT_FLOOR_DROP: float = 512.0  # trigger bottom sits this far below the trajectory bounds
TELEPORT_TOP_OFFSET: float = 16.0  # trigger top sits this far below the lowest platform top


def trajectory_map(trajectory: Trajectory) -> MapDocument:
    """Map for ``trajectory``: its platforms and ramps plus lighting and a fell-off teleport."""
    if not trajectory.platforms:
        raise ValueError("trajectory must contain at least one platform")

    document = MapDocument.from_template()
    document.clear_world()

    for platform in trajectory.platforms:
        cx, cy, top_z = platform.center
        size_x, size_y, size_z = platform.size
        document.platform(
            Box(center=(cx, cy, top_z - size_z / 2), size=(size_x, size_y, size_z))
        )
    for _, ramp in trajectory.ramps:
        document.ramp(ramp)

    first = trajectory.platforms[0]
    px, py, top_z = first.center
    document.spawn_point((px, py, top_z + SPAWN_HEIGHT))
    document.teleport_destination((px, py, top_z + DESTINATION_HEIGHT), "tp_startB")

    bounds = trajectory.bounds
    center_x, center_y, _ = bounds.center
    document.sun((center_x, center_y, bounds.max[2] + 256.0), "45 45 0")
    document.sky((center_x, center_y, bounds.max[2]))

    low_x = bounds.min[0] - TELEPORT_MARGIN
    high_x = bounds.max[0] + TELEPORT_MARGIN
    low_y = bounds.min[1] - TELEPORT_MARGIN
    high_y = bounds.max[1] + TELEPORT_MARGIN
    low_z = bounds.min[2] - TELEPORT_FLOOR_DROP
    high_z = min(platform.center[2] for platform in trajectory.platforms) - TELEPORT_TOP_OFFSET
    document.trigger_teleport(
        Box(
            center=((low_x + high_x) / 2, (low_y + high_y) / 2, (low_z + high_z) / 2),
            size=(high_x - low_x, high_y - low_y, high_z - low_z),
        ),
        "tp_startB",
    )
    return document
