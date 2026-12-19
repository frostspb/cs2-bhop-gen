"""``trigger_push`` layout: the analytic launch arc solved for a ``push``
ascent, the emitted entity spec (``pushdir`` + integer ``speed``), the thin
trigger zone and the thematic pad under the shaft.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import sqrt
from typing import Tuple

from bhop_gen.geometry.ballistics import (
    PushSolution,
    emitted_push_speed,
    push_solution,
    solve_push,
)
from bhop_gen.geometry.mesh import Box
from bhop_gen.geometry.trajectory import Ascent, Trajectory

#: ``trigger_push`` launch margin above the required ascent height (Stage 3.2b).
PUSH_HEIGHT_MARGIN: float = 64.0


PUSH_SPEED_MIN: int = 1


PUSH_SPEED_MAX: int = 2048


#: Source pitch/yaw/roll for a straight-up launch: positive pitch looks down
#: in Source QAngle, so straight up is pitch -90.
PUSHDIR_UP: Tuple[float, float, float] = (-90.0, 0.0, 0.0)


#: Push pad (Stage 3.5): an 8 u plate on the entry platform top under each
#: ``trigger_push`` shaft, footprint = shaft XY expanded by 32 u on each side.
PUSH_PAD_THICKNESS: float = 8.0


PUSH_PAD_MARGIN: float = 32.0


#: ``trigger_push`` volume (calibrated in CS2, push lab round 2): a zone on the
#: push pad under the shaft footprint instead of the whole analytic shaft.  64 u
#: catches both a running and a jumped entry (a 24 u zone missed the jumped
#: one).  The shaft AABB itself stays untouched: the validator checks the
#: analytic arc with it.
PUSH_TRIGGER_HEIGHT: float = 64.0


@dataclass(frozen=True)
class PushTriggerSpec:
    """``trigger_push`` launch direction (pitch, yaw, roll), integer entity speed
    and the analytic ``PushSolution`` the validator checks (tick factor 1.0)."""

    direction: Tuple[float, float, float]
    speed: int
    solution: PushSolution


def push_solution_for(trajectory: Trajectory, ascent: Ascent) -> PushSolution:
    """Analytic push arc: entry top under the shaft centre -> receiver centre."""
    segment = trajectory.segments[ascent.receiving_segment]
    entry = trajectory.platforms[segment.start]
    receiver = trajectory.platforms[segment.end]
    shaft = ascent.shaft_aabb
    launch = (shaft.center[0], shaft.center[1], entry.center[2])
    solution = solve_push(launch, receiver.aabb)
    if solution is None:
        solution = push_solution(launch, receiver.center[2], receiver.center[:2])
    return solution


def push_trigger_spec(trajectory: Trajectory, ascent: Ascent) -> PushTriggerSpec:
    """Directed ballistic push for a ``push`` :class:`Ascent` (Bug 5).

    The launch point is the entry platform top under the shaft centre and the
    arc is solved to land on the receiver centre with ``PUSH_APEX_EXTRA`` of
    apex clearance above it.  ``direction`` is the Source 2 ``pushdir`` (pitch
    negative = up, yaw towards the receiver); ``speed`` is the analytic speed
    scaled by ``bhop_gen.layouts.PUSH_ENGINE_SCALE`` (launch margin: scale 1.0
    lands tight on the receiver's near edge) and clamped to
    ``PUSH_SPEED_MIN..PUSH_SPEED_MAX``.  The shaft
    footprint must not be covered by the receiver and the axis-wise gap must
    stay within ``PUSH_EXIT_GAP_MAX``.
    """
    from bhop_gen.geometry.reachability import PUSH_EXIT_GAP_MAX  # noqa: PLC0415 - validator owns the bound

    if ascent.kind != "push" or ascent.shaft_aabb is None:
        raise ValueError("push_trigger_spec requires a push ascent with a shaft_aabb")
    segment = trajectory.segments[ascent.receiving_segment]
    entry = trajectory.platforms[segment.start]
    receiver = trajectory.platforms[segment.end]
    shaft = ascent.shaft_aabb
    height = receiver.center[2] - entry.center[2]
    if height <= 0:
        raise ValueError(f"push ascent height must be > 0, got {height!r}")
    if receiver.aabb.min[2] < shaft.max[2] - 1e-9:
        raise ValueError(
            "push receiver must sit above the shaft exit: receiver bottom "
            f"{receiver.aabb.min[2]} is below shaft top {shaft.max[2]}"
        )
    dx = max(
        receiver.aabb.min[0] - shaft.max[0],
        shaft.min[0] - receiver.aabb.max[0],
        0.0,
    )
    dy = max(
        receiver.aabb.min[1] - shaft.max[1],
        shaft.min[1] - receiver.aabb.max[1],
        0.0,
    )
    gap = sqrt(dx * dx + dy * dy)
    if gap <= 1e-6:
        raise ValueError(
            "push receiver must not cover the shaft exit footprint (gap 0)"
        )
    if gap > PUSH_EXIT_GAP_MAX + 1e-9:
        raise ValueError(
            f"push shaft-to-receiver gap {gap:.1f} u exceeds PUSH_EXIT_GAP_MAX "
            f"{PUSH_EXIT_GAP_MAX:.0f} u"
        )
    solution = push_solution_for(trajectory, ascent)
    # Late-bound on purpose: tests monkeypatch ``bhop_gen.layouts.PUSH_ENGINE_SCALE``.
    from bhop_gen import layouts  # noqa: PLC0415

    speed = min(
        PUSH_SPEED_MAX,
        max(PUSH_SPEED_MIN, emitted_push_speed(solution, layouts.PUSH_ENGINE_SCALE)),
    )
    return PushTriggerSpec(
        direction=(solution.pitch, solution.yaw, 0.0), speed=speed, solution=solution
    )


def push_trigger_box(trajectory: Trajectory, ascent: Ascent) -> Box:
    """Thin ``trigger_push`` zone on the pad under a ``push`` ascent's shaft."""
    if ascent.kind != "push" or ascent.shaft_aabb is None:
        raise ValueError("push_trigger_box requires a push ascent with a shaft_aabb")
    shaft = ascent.shaft_aabb
    segment = trajectory.segments[ascent.receiving_segment]
    entry = trajectory.platforms[segment.start]
    bottom = entry.center[2] + PUSH_PAD_THICKNESS
    return Box(
        center=(shaft.center[0], shaft.center[1], bottom + PUSH_TRIGGER_HEIGHT / 2.0),
        size=(shaft.size[0], shaft.size[1], PUSH_TRIGGER_HEIGHT),
    )


def push_pad_boxes(trajectory: Trajectory) -> Tuple[Box, ...]:
    """Thematic push pads: one plate per ``push`` ascent, in ascent order.

    Each pad is ``PUSH_PAD_THICKNESS`` thick and sits directly on the entry
    platform top under its ``trigger_push`` shaft, centred on the shaft XY and
    widened by ``PUSH_PAD_MARGIN`` on every side.
    """
    pads: list[Box] = []
    for ascent in trajectory.ascents:
        if ascent.kind != "push" or ascent.shaft_aabb is None:
            continue
        shaft = ascent.shaft_aabb
        segment = trajectory.segments[ascent.receiving_segment]
        entry = trajectory.platforms[segment.start]
        top_z = entry.center[2]
        pads.append(
            Box(
                center=(shaft.center[0], shaft.center[1], top_z + PUSH_PAD_THICKNESS / 2.0),
                size=(
                    shaft.size[0] + 2.0 * PUSH_PAD_MARGIN,
                    shaft.size[1] + 2.0 * PUSH_PAD_MARGIN,
                    PUSH_PAD_THICKNESS,
                ),
            )
        )
    return tuple(pads)
