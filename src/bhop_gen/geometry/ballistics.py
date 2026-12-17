"""Shared ballistic constants and solvers (single source of truth).

Both the generator (:mod:`bhop_gen.geometry.trajectory`) and the reachability
validator (:mod:`bhop_gen.geometry.reachability`) import these, so the gap the
generator draws and the reach the validator checks can never drift apart.

The player is modelled as a point mass launched with ``sv_gravity`` 800 u/s^2
and a 302 u/s vertical jump speed (apex ~57 u).
"""

from __future__ import annotations

from math import sqrt
from typing import Mapping, Tuple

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
