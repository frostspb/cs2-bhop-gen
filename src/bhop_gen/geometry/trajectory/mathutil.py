"""Angle, direction and ray helpers shared by the trajectory planner."""

from __future__ import annotations

import math
from math import cos, sin

from ..aabb import Aabb, Vec2, overlap_mask, separation


def wrap_angle(degrees: float) -> float:
    """Wrap angle to (-180, 180], mapping 180 and -180 to 180."""
    while degrees > 180.0:
        degrees -= 360.0
    while degrees <= -180.0:
        degrees += 360.0
    return degrees


def unit_direction(heading: float) -> Vec2:
    """Convert heading in degrees to unit direction vector (cos, sin)."""
    rad = math.radians(heading)
    return (cos(rad), sin(rad))


def ray_exit(half_extents: Vec2, direction: Vec2) -> float:
    """Calculate the distance a ray travels before exiting an axis-aligned box.
    
    Args:
        half_extents: Half-size of the box in each dimension.
        direction: Direction vector of the ray.
        
    Returns:
        Distance to exit the box.
        
    Raises:
        ValueError: If direction is zero vector.
    """
    if all(d == 0.0 for d in direction):
        raise ValueError("Direction vector must not be zero.")
    
    t = float('inf')
    for i in range(2):
        if abs(direction[i]) > 1e-10:
            t = min(t, half_extents[i] / abs(direction[i]))
    return t


def _xy_overlap(a: Aabb, b: Aabb) -> bool:
    mask = overlap_mask(a, b)
    return mask[0] and mask[1]


def _xy_footprints_overlap(a: Aabb, b: Aabb) -> bool:
    """True when the XY footprints of ``a`` and ``b`` intersect."""
    sep = separation(a, b)
    return sep[0] <= 0.0 and sep[1] <= 0.0


def _z_gap(a: Aabb, b: Aabb) -> float:
    """Vertical air between two AABBs (0 when their Z spans touch or overlap)."""
    if a.min[2] >= b.max[2]:
        return a.min[2] - b.max[2]
    if b.min[2] >= a.max[2]:
        return b.min[2] - a.max[2]
    return 0.0
