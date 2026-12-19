"""Shared ballistic constants and solvers (single source of truth).

Both the generator (:mod:`bhop_gen.geometry.trajectory`) and the reachability
validator (:mod:`bhop_gen.geometry.reachability`) import these, so the gap the
generator draws and the reach the validator checks can never drift apart.

The player is modelled as a point mass launched with ``sv_gravity`` 800 u/s^2
and a 302 u/s vertical jump speed (apex ~57 u).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from math import sqrt
from typing import Mapping, Sequence, Tuple

from .aabb import Aabb, overlap

#: CS2 ``sv_gravity`` in units / s^2.
SV_GRAVITY: float = 800.0

#: Player AABB swept along a flight corridor (Source units).
PLAYER_SIZE: Tuple[float, float, float] = (32.0, 32.0, 72.0)

#: Corridor samples per hop, both endpoints included.
CORRIDOR_SAMPLES: int = 16

#: Vertical launch speed of a standing jump (u/s): the apex is ~57 u.
JUMP_VZ: float = 302.0

#: Safety factor applied to the ballistic horizontal reach of a hop.
REACH_MARGIN: float = 0.65

#: Horizontal entry speed (u/s) of the straight warm-up hop off platform 0.
FIRST_HOP_V_ENTRY: float = 250.0

#: Horizontal entry speed (u/s) of an ordinary hop, per difficulty preset.
V_ENTRY: Mapping[str, float] = {
    "easy": 245.0,
    "medium": 275.0,
    "hard": 315.0,
}

#: Minimum edge margin of a surf ramp's ballistic landing point (u).
RAMP_LANDING_MARGIN: float = 24.0

#: A push trigger must reach ``ascent_height * PUSH_REACH_MARGIN``.
PUSH_REACH_MARGIN: float = 1.15

_DEFAULT_PRESET: str = "medium"

#: Apex clearance of a ``trigger_push`` arc above the receiving platform top (u).
PUSH_APEX_EXTRA: float = 56.0

#: Allowed range for ``apex_extra`` (u).
PUSH_APEX_EXTRA_RANGE: Tuple[float, float] = (48.0, 64.0)

#: Apex clearances tried in order by :func:`solve_push`.
PUSH_APEX_EXTRA_ORDER: Tuple[float, ...] = (56.0, 64.0, 48.0)

#: Launch margin applied to the analytic push speed on the emitted entity.  The
#: validator always checks the analytic speed (factor 1.0); only the entity
#: value is scaled.  Calibrated in the push lab: scale 1.0 lands tight on the
#: receiver's near edge, 1.10 puts the arc centre on the receiver.
#: Adjust after a CS2 playtest when the player overshoots or undershoots.
PUSH_ENGINE_SCALE: float = 1.10

#: Minimum distance of the push landing point from every receiver edge (u).
PUSH_LANDING_EDGE_MARGIN: float = 32.0

#: Maximum along-track distance from the receiver centre to the landing point (u).
PUSH_OVERSHOOT_MAX: float = 112.0

#: Samples of the dense near-edge clear test in :func:`solve_push`.
PUSH_CLEAR_SAMPLES: int = 401


@dataclass(frozen=True)
class PushSolution:
    """Analytic ``trigger_push`` arc from a launch point to a receiver top.

    The vertical speed is fixed by the apex clearance (``rise + apex_extra``
    above the launch); the horizontal speed is whatever carries the arc over
    the receiver centre while descending to ``receiver_top_z``.  ``speed`` is
    the analytic magnitude; the emitted entity speed is
    ``emitted_push_speed(solution)``.
    """

    launch: Tuple[float, float, float]
    receiver_top_z: float
    target_xy: Tuple[float, float]
    rise: float
    run: float
    apex_extra: float
    vz: float
    vh: float
    speed: float
    pitch: float
    yaw: float
    flight_time: float
    landing_xy: Tuple[float, float]

    @property
    def apex_height(self) -> float:
        """Apex height above the launch."""
        return self.vz * self.vz / (2.0 * SV_GRAVITY)

    def point_at(self, t: float) -> Tuple[float, float, float]:
        """Arc point at time ``t`` (seconds after launch)."""
        return (
            self.launch[0] + self.vh * math.cos(math.radians(self.yaw)) * t,
            self.launch[1] + self.vh * math.sin(math.radians(self.yaw)) * t,
            self.launch[2] + self.vz * t - 0.5 * SV_GRAVITY * t * t,
        )


def push_solution(
    launch: Tuple[float, float, float],
    receiver_top_z: float,
    target_xy: Tuple[float, float],
    apex_extra: float = PUSH_APEX_EXTRA,
) -> PushSolution:
    """Solve the ``trigger_push`` arc that lands on the receiver centre.

    ``pitch`` is a Source 2 pitch (negative = up, ``-90`` = straight up) and
    ``yaw`` a Source 2 yaw (degrees, 0 = +X, counter-clockwise).
    """
    low, high = PUSH_APEX_EXTRA_RANGE
    if not low - 1e-9 <= apex_extra <= high + 1e-9:
        raise ValueError(f"apex_extra must be within {low}..{high}, got {apex_extra!r}")
    rise = receiver_top_z - launch[2]
    if rise < 0.0:
        raise ValueError(f"push receiver top must not be below the launch, got rise {rise!r}")
    dx = target_xy[0] - launch[0]
    dy = target_xy[1] - launch[1]
    run = sqrt(dx * dx + dy * dy)
    vz = sqrt(2.0 * SV_GRAVITY * (rise + apex_extra))
    t = (vz + sqrt(2.0 * SV_GRAVITY * apex_extra)) / SV_GRAVITY
    vh = run / t
    speed = sqrt(vz * vz + vh * vh)
    yaw = math.degrees(math.atan2(dy, dx))
    pitch = -math.degrees(math.atan2(vz, vh)) if run > 0.0 else -90.0
    return PushSolution(
        launch=tuple(float(value) for value in launch),
        receiver_top_z=float(receiver_top_z),
        target_xy=(float(target_xy[0]), float(target_xy[1])),
        rise=rise,
        run=run,
        apex_extra=float(apex_extra),
        vz=vz,
        vh=vh,
        speed=speed,
        pitch=pitch,
        yaw=yaw,
        flight_time=t,
        landing_xy=(float(target_xy[0]), float(target_xy[1])),
    )


def emitted_push_speed(
    solution: PushSolution, engine_scale: float = PUSH_ENGINE_SCALE
) -> int:
    """Integer speed = round(analytic speed * engine_scale)."""
    if engine_scale <= 0.0:
        raise ValueError(f"engine_scale must be > 0, got {engine_scale!r}")
    return int(math.floor(solution.speed * engine_scale + 0.5))


def push_arc_hit(
    solution: PushSolution,
    obstacles: Sequence[Tuple[str, "Aabb"]],
    samples: int = CORRIDOR_SAMPLES,
    player_size: Tuple[float, float, float] = PLAYER_SIZE,
) -> Tuple[int, str, "Aabb"] | None:
    """First ``(sample, label, box)`` where the player AABB on the arc hits an obstacle.

    Samples the arc over ``[0, flight_time)`` (the landing sample excluded)
    with the player AABB's feet on the arc point; ``None`` when the arc is clear.
    """
    for sample_index in range(samples - 1):
        t = solution.flight_time * sample_index / (samples - 1)
        px, py, pz = solution.point_at(t)
        player = Aabb(
            (px - player_size[0] / 2.0, py - player_size[1] / 2.0, pz),
            (px + player_size[0] / 2.0, py + player_size[1] / 2.0, pz + player_size[2]),
        )
        for label, box in obstacles:
            if overlap(player, box):
                return sample_index, label, box
    return None


def solve_push(
    launch: Tuple[float, float, float],
    receiver: "Aabb",
    apex_extras: Sequence[float] = PUSH_APEX_EXTRA_ORDER,
    samples: int = PUSH_CLEAR_SAMPLES,
) -> PushSolution | None:
    """First arc (by ``apex_extras`` order) whose player AABB clears ``receiver``.

    The arc always targets the receiver centre at its top; ``None`` when no
    allowed apex clearance keeps the player off the receiver's near edge.
    ``samples`` is forwarded to :func:`push_arc_hit`; the default is dense so
    the generator and the layouts/validator always pick the same arc.
    """
    for apex_extra in apex_extras:
        solution = push_solution(
            launch, receiver.max[2], (receiver.center[0], receiver.center[1]), apex_extra
        )
        if push_arc_hit(solution, [("receiver", receiver)], samples=samples) is None:
            return solution
    return None


def edge_gap_2d(a, b) -> float:
    """Nearest-edge XY distance between two AABBs (0 when their footprints overlap)."""
    sx = max(a.min[0] - b.max[0], b.min[0] - a.max[0], 0.0)
    sy = max(a.min[1] - b.max[1], b.min[1] - a.max[1], 0.0)
    return sqrt(sx * sx + sy * sy)



def flight_time(
    delta_z: float,
    vz: float = JUMP_VZ,
    gravity: float = SV_GRAVITY,
) -> float | None:
    """Flight time of a jump landing ``delta_z`` below the takeoff (``None`` above the apex).

    Solves ``vz * t - 0.5 * gravity * t^2 = -delta_z`` for the positive root
    ``t = (vz + sqrt(vz^2 + 2 * gravity * delta_z)) / gravity``.  A negative
    discriminant means the target is above the apex ``vz^2 / (2 * gravity)``.
    """
    if gravity <= 0:
        raise ValueError(f"gravity must be > 0, got {gravity!r}")
    discriminant = vz * vz + 2.0 * gravity * delta_z
    if discriminant < 0.0:
        return None
    return (vz + sqrt(discriminant)) / gravity


def apex_height(vz: float = JUMP_VZ, gravity: float = SV_GRAVITY) -> float:
    """Height of the jump apex above the takeoff: ``vz^2 / (2 * gravity)``."""
    if gravity <= 0:
        raise ValueError(f"gravity must be > 0, got {gravity!r}")
    return vz * vz / (2.0 * gravity)


def reach_limit(v_entry: float, delta_z: float, margin: float = REACH_MARGIN) -> float | None:
    """Horizontal reach of a hop: ``v_entry * t * margin`` (``None`` above the apex)."""
    t = flight_time(delta_z)
    if t is None:
        return None
    return v_entry * t * margin


def v_entry_for(preset: str | object | None = None) -> float:
    """Ordinary-hop entry speed for ``preset`` (Medium when unknown)."""
    if preset is None:
        return V_ENTRY[_DEFAULT_PRESET]
    key = getattr(preset, "value", preset)
    return V_ENTRY[key]
