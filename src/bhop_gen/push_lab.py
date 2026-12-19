"""``trigger_push`` calibration lab (``python -m bhop_gen lab``).

One start slab with three side-by-side push lanes that share the geometry of a
production push ascent (pad, trigger zone, shaft-to-receiver gap, rise) and the
analytic launch direction.  Only the entity knobs differ, so one playtest
isolates what the engine does with ``speed``:

* **A** - ``spawnflags 4225`` (Clients + account for mass + Once Only),
  ``triggeronstarttouch 1``, full analytic speed (scale 1.0).
* **B** - as A, speed scale 0.65.
* **C** - ``spawnflags 4097`` (no Once Only), ``triggeronstarttouch 0``, scale 0.25.

Round 1 (2026-12-19) showed that spawnflag 1 (Clients) is mandatory for
players (``4224`` never fired) and that a 24 u zone catches a running entry
but only clips a jumped one, so the lab zone is ``LAB_TRIGGER_HEIGHT`` (64 u)
tall.  Once Only lanes are spent after one use: restart the round to retry.

Facing the receivers (+X), lane A is on the right, B in the middle, C on the
left.  Every receiver is three brushes: two ``base_alt`` edge strips around a
``base`` centre strip, so the landing point can be read against the centre.
A fall under the map teleports back to the middle of the slab.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

from bhop_gen.geometry.aabb import Aabb
from bhop_gen.geometry.ballistics import (
    PushSolution,
    emitted_push_speed,
    push_solution,
    solve_push,
)
from bhop_gen.geometry.mesh import Box
from bhop_gen.geometry.trajectory import (
    ASCENT_SHAFT_SIZE,
    DEFAULT_ASCENT_HEIGHT,
    PUSH_EXIT_GAP,
    PUSH_GAP_STEP,
    PUSH_RECEIVER_SIZE,
)
from bhop_gen.kv3.schema import MapDocument
from bhop_gen.layouts.geom import DESTINATION_HEIGHT
from bhop_gen.layouts.linear import SPAWN_HEIGHT, _apply_light, _coerce_theme
from bhop_gen.layouts.push import PUSH_PAD_MARGIN, PUSH_PAD_THICKNESS
from bhop_gen.layouts.teleports import (
    TELEPORT_HIGH_Z,
    TELEPORT_LOW_Z,
    TELEPORT_MARGIN,
)
from bhop_gen.themes import DEFAULT_TIME, ThemePreset, TimePreset

#: Start slab (X along the lanes, Y across the three lanes, Z thickness).
LAB_SLAB_SIZE: Tuple[float, float, float] = (1024.0, 1920.0, 64.0)

#: Lane spacing in Y: a 256 u receiver plus 384 u of free air between lanes.
LAB_LANE_PITCH: float = 640.0

#: Height of the lab ``trigger_push`` zone above the pad: catches a running
#: entry and a jumped one alike (the production zone is 24 u tall).
LAB_TRIGGER_HEIGHT: float = 64.0

#: Speed scales of the lab variants.
LAB_SCALE_FULL: float = 1.0
LAB_SCALE_065: float = 0.65
LAB_SCALE_025: float = 0.25

#: ``trigger_push`` spawnflags: Clients (1) | account for mass (4096) [+ Once Only (128)].
SPAWNFLAGS_PRODUCTION: int = 4097
SPAWNFLAGS_ONCE_ONLY: int = 4097 | 128

#: Centre strip of a receiver (X extent); the edge strips take the rest.
RECEIVER_CENTRE_STRIP: float = 128.0

LAB_START_TARGETNAME = "lab_start"

#: Spawn offset from the slab's rear edge.
LAB_SPAWN_INSET: float = 128.0


@dataclass(frozen=True)
class LabVariant:
    """One lane: entity knobs, the analytic solution and the emitted boxes."""

    key: str
    spawnflags: int
    triggeronstarttouch: bool
    speed_scale: float
    pad_material_slot: str
    lane_y: float
    solution: PushSolution
    trigger_box: Box
    pad_box: Box
    receiver: Aabb
    speed: int

    @property
    def direction(self) -> Tuple[float, float, float]:
        """Source 2 ``pushdir`` (pitch, yaw, roll) of the analytic arc."""
        return (self.solution.pitch, self.solution.yaw, 0.0)


def _lane_geometry(lane_y: float) -> Tuple[Aabb, Box]:
    """Receiver AABB and ``trigger_push`` zone of the lane at ``lane_y``.

    The pad sits flush with the slab's front edge, exactly as a production
    shaft does; the receiver starts ``PUSH_EXIT_GAP + 2 * PUSH_GAP_STEP`` (224 u)
    beyond the shaft and its top is ``DEFAULT_ASCENT_HEIGHT`` above the slab.
    """
    shaft_x = (
        LAB_SLAB_SIZE[0] / 2.0 - PUSH_PAD_MARGIN - ASCENT_SHAFT_SIZE / 2.0
    )
    receiver_min_x = shaft_x + ASCENT_SHAFT_SIZE / 2.0 + PUSH_EXIT_GAP + 2.0 * PUSH_GAP_STEP
    receiver = Aabb.from_center_size(
        (
            receiver_min_x + PUSH_RECEIVER_SIZE / 2.0,
            lane_y,
            DEFAULT_ASCENT_HEIGHT - LAB_SLAB_SIZE[2] / 2.0,
        ),
        (PUSH_RECEIVER_SIZE, PUSH_RECEIVER_SIZE, LAB_SLAB_SIZE[2]),
    )
    trigger = Box(
        center=(shaft_x, lane_y, PUSH_PAD_THICKNESS + LAB_TRIGGER_HEIGHT / 2.0),
        size=(ASCENT_SHAFT_SIZE, ASCENT_SHAFT_SIZE, LAB_TRIGGER_HEIGHT),
    )
    return receiver, trigger


def lab_variants() -> Tuple[LabVariant, ...]:
    """Lanes A, B, C in spawn order (A at the lowest Y)."""
    knobs = (
        ("A", SPAWNFLAGS_ONCE_ONLY, True, LAB_SCALE_FULL, "push"),
        ("B", SPAWNFLAGS_ONCE_ONLY, True, LAB_SCALE_065, "checkpoint"),
        ("C", SPAWNFLAGS_PRODUCTION, False, LAB_SCALE_025, "finish"),
    )
    variants: list[LabVariant] = []
    for index, (key, spawnflags, starttouch, scale, slot) in enumerate(knobs):
        lane_y = (index - 1) * LAB_LANE_PITCH
        receiver, trigger = _lane_geometry(lane_y)
        launch = (trigger.center[0], lane_y, 0.0)
        solution = solve_push(launch, receiver)
        if solution is None:
            solution = push_solution(
                launch, receiver.max[2], (receiver.center[0], receiver.center[1])
            )
        pad_side = ASCENT_SHAFT_SIZE + 2.0 * PUSH_PAD_MARGIN
        pad = Box(
            center=(trigger.center[0], lane_y, PUSH_PAD_THICKNESS / 2.0),
            size=(pad_side, pad_side, PUSH_PAD_THICKNESS),
        )
        variants.append(
            LabVariant(
                key=key,
                spawnflags=spawnflags,
                triggeronstarttouch=starttouch,
                speed_scale=scale,
                pad_material_slot=slot,
                lane_y=lane_y,
                solution=solution,
                trigger_box=trigger,
                pad_box=pad,
                receiver=receiver,
                speed=emitted_push_speed(solution, scale),
            )
        )
    return tuple(variants)


def _receiver_strips(receiver: Aabb) -> Tuple[Box, Box, Box]:
    """``(near edge strip, centre strip, far edge strip)`` covering ``receiver``."""
    edge = (receiver.size[0] - RECEIVER_CENTRE_STRIP) / 2.0
    z = (receiver.min[2] + receiver.max[2]) / 2.0
    strips: list[Box] = []
    for x, size_x in (
        (receiver.min[0] + edge / 2.0, edge),
        (receiver.center[0], RECEIVER_CENTRE_STRIP),
        (receiver.max[0] - edge / 2.0, edge),
    ):
        strips.append(
            Box(
                center=(x, receiver.center[1], z),
                size=(size_x, receiver.size[1], receiver.size[2]),
            )
        )
    return strips[0], strips[1], strips[2]


def push_lab_map(
    theme: ThemePreset | str | None = None,
    time: TimePreset | str = DEFAULT_TIME,
) -> MapDocument:
    """The lab document: slab, pads, trigger zones, receivers, spawns, light, safety net."""
    preset = _coerce_theme(theme)
    document = MapDocument.from_template()
    document.clear_world()
    variants = lab_variants()

    slab = Box(center=(0.0, 0.0, -LAB_SLAB_SIZE[2] / 2.0), size=LAB_SLAB_SIZE)
    document.platform(slab, preset.base)
    for variant in variants:
        document.platform(variant.pad_box, getattr(preset, variant.pad_material_slot))
        for strip in _receiver_strips(variant.receiver):
            centre_strip = strip.size[0] == RECEIVER_CENTRE_STRIP
            document.platform(strip, preset.base if centre_strip else preset.base_alt)
        spawn = (
            -LAB_SLAB_SIZE[0] / 2.0 + LAB_SPAWN_INSET,
            variant.lane_y,
            SPAWN_HEIGHT,
        )
        document.spawn_point(spawn, "0 0 0")

    _apply_light(document, preset, (0.0, 0.0, 256.0), (0.0, 4096.0, 0.0), time)

    # Safety net: one fall catcher under the slab and the receivers.
    reach = max(variant.receiver.max[0] for variant in variants)
    low_x = -LAB_SLAB_SIZE[0] / 2.0 - TELEPORT_MARGIN
    high_x = reach + TELEPORT_MARGIN
    low_y = variants[0].lane_y - LAB_LANE_PITCH / 2.0 - TELEPORT_MARGIN
    high_y = variants[-1].lane_y + LAB_LANE_PITCH / 2.0 + TELEPORT_MARGIN
    centre = ((low_x + high_x) / 2.0, (low_y + high_y) / 2.0)
    height = TELEPORT_HIGH_Z - TELEPORT_LOW_Z
    document.teleport_destination(
        (0.0, 0.0, DESTINATION_HEIGHT), LAB_START_TARGETNAME, "0 0 0"
    )
    document.trigger_teleport(
        Box(
            center=(centre[0], centre[1], TELEPORT_LOW_Z + height / 2.0),
            size=(high_x - low_x, high_y - low_y, height),
        ),
        LAB_START_TARGETNAME,
    )

    # Emitted last so the lanes are easy to tell apart in a dump.
    for variant in variants:
        document.trigger_push(
            variant.trigger_box,
            variant.direction,
            variant.speed,
            spawnflags=variant.spawnflags,
            triggeronstarttouch=variant.triggeronstarttouch,
        )
    return document


def format_lab_report(variants: Tuple[LabVariant, ...]) -> str:
    """Human-readable table of the three lanes (printed by the CLI)."""
    lines = [
        "lane spawnflags starttouch scale   speed  pushdir            pad material"
    ]
    for variant in variants:
        lines.append(
            f"{variant.key:>4} {variant.spawnflags:>10} "
            f"{int(variant.triggeronstarttouch):>10} {variant.speed_scale:>5.2f} "
            f"{variant.speed:>6}  {variant.direction[0]:>6.1f} {variant.direction[1]:>5.1f} 0 "
            f" {variant.pad_material_slot}"
        )
    first = variants[0]
    lines.append(
        f"analytic speed {first.solution.speed:.1f} u/s, rise {first.solution.rise:.0f} u, "
        f"run {first.solution.run:.0f} u, flight {first.solution.flight_time:.3f} s"
    )
    lines.append(
        "facing +X: lane A is on the right (-Y), B in the middle, C on the left (+Y); "
        "receiver centre strip = base material, edge strips = base_alt"
    )
    lines.append(f"trigger zone height {LAB_TRIGGER_HEIGHT:.0f} u; Once Only lanes need a round restart")
    return "\n".join(lines)
