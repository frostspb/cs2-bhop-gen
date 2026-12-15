from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Tuple

Vec3 = tuple[float, float, float]
Vec2 = tuple[float, float]

EPS = 1e-6


@dataclass(frozen=True)
class Aabb:
    min: Vec3   # inclusive lower bound
    max: Vec3   # inclusive upper bound

    @classmethod
    def from_bounds(cls, low: Vec3, high: Vec3) -> Aabb:
        """Create an AABB from low and high bounds.
        
        Args:
            low: The lower bounds (inclusive)
            high: The upper bounds (inclusive)
            
        Raises:
            ValueError: If any component of low is greater than the corresponding component of high
        """
        for i in range(3):
            if low[i] > high[i]:
                raise ValueError("low[i] must be <= high[i] for all axes")
        return cls(low, high)

    @classmethod
    def from_center_size(cls, center: Vec3, size: Vec3) -> Aabb:
        """Create an AABB from center and size.
        
        Args:
            center: The center point of the box
            size: The size (width, height, depth) of the box
            
        Raises:
            ValueError: If any component of size is zero or negative
        """
        for i in range(3):
            if size[i] <= 0:
                raise ValueError("size[i] must be > 0 for all axes")
        half_size = (size[0] / 2, size[1] / 2, size[2] / 2)
        min_point = (center[0] - half_size[0], center[1] - half_size[1], center[2] - half_size[2])
        max_point = (center[0] + half_size[0], center[1] + half_size[1], center[2] + half_size[2])
        return cls(min_point, max_point)

    @classmethod
    def from_points(cls, points: Iterable[Vec3]) -> Aabb:
        """Create an AABB from a collection of points.
        
        Args:
            points: An iterable of 3D points
            
        Raises:
            ValueError: If the points collection is empty
        """
        points_list = list(points)
        if not points_list:
            raise ValueError("Cannot create AABB from empty points collection")
            
        min_point = [float('inf')] * 3
        max_point = [-float('inf')] * 3
        
        for point in points_list:
            for i in range(3):
                if point[i] < min_point[i]:
                    min_point[i] = point[i]
                if point[i] > max_point[i]:
                    max_point[i] = point[i]
                    
        return cls(tuple(min_point), tuple(max_point))

    @classmethod
    def from_box(cls, box) -> Aabb:
        """Create an AABB from a duck-typed box object with center and size attributes.
        
        Args:
            box: An object with .center and .size attributes
            
        Returns:
            An AABB representing the box
        """
        return cls.from_center_size(box.center, box.size)

    @property
    def center(self) -> Vec3:
        """Get the center point of the AABB."""
        return (
            (self.min[0] + self.max[0]) / 2,
            (self.min[1] + self.max[1]) / 2,
            (self.min[2] + self.max[2]) / 2
        )

    @property
    def size(self) -> Vec3:
        """Get the size (width, height, depth) of the AABB."""
        return (
            self.max[0] - self.min[0],
            self.max[1] - self.min[1],
            self.max[2] - self.min[2]
        )

    def expanded(self, delta: float | Vec3) -> Aabb:
        """Create a new AABB expanded by delta on all sides.
        
        Args:
            delta: The amount to expand by (float for uniform expansion, Vec3 for per-axis)
            
        Returns:
            A new expanded AABB
        """
        if isinstance(delta, (int, float)):
            delta = (delta, delta, delta)
            
        min_point = (
            self.min[0] - delta[0],
            self.min[1] - delta[1],
            self.min[2] - delta[2]
        )
        
        max_point = (
            self.max[0] + delta[0],
            self.max[1] + delta[1],
            self.max[2] + delta[2]
        )
        
        return Aabb(min_point, max_point)

    def translated(self, offset: Vec3) -> Aabb:
        """Create a new AABB translated by the given offset.
        
        Args:
            offset: The translation vector
            
        Returns:
            A new translated AABB
        """
        min_point = (
            self.min[0] + offset[0],
            self.min[1] + offset[1],
            self.min[2] + offset[2]
        )
        
        max_point = (
            self.max[0] + offset[0],
            self.max[1] + offset[1],
            self.max[2] + offset[2]
        )
        
        return Aabb(min_point, max_point)

    def union(self, other: Aabb) -> Aabb:
        """Create the union of this AABB and another.
        
        Args:
            other: Another AABB
            
        Returns:
            The union of both AABBs
        """
        min_point = (
            min(self.min[0], other.min[0]),
            min(self.min[1], other.min[1]),
            min(self.min[2], other.min[2])
        )
        
        max_point = (
            max(self.max[0], other.max[0]),
            max(self.max[1], other.max[1]),
            max(self.max[2], other.max[2])
        )
        
        return Aabb(min_point, max_point)

    def contains_point(self, point: Vec3, eps: float = EPS) -> bool:
        """Check if this AABB contains a point (inclusive within eps).
        
        Args:
            point: The 3D point to check
            eps: The epsilon for inclusive comparison
            
        Returns:
            True if the point is contained within the AABB
        """
        return (
            self.min[0] - eps <= point[0] <= self.max[0] + eps and
            self.min[1] - eps <= point[1] <= self.max[1] + eps and
            self.min[2] - eps <= point[2] <= self.max[2] + eps
        )

    def contains(self, other: Aabb, eps: float = EPS) -> bool:
        """Check if this AABB contains another AABB (inclusive within eps).
        
        Args:
            other: Another AABB
            eps: The epsilon for inclusive comparison
            
        Returns:
            True if the other AABB is contained within this AABB
        """
        return (
            self.min[0] - eps <= other.min[0] and other.max[0] <= self.max[0] + eps and
            self.min[1] - eps <= other.min[1] and other.max[1] <= self.max[1] + eps and
            self.min[2] - eps <= other.min[2] and other.max[2] <= self.max[2] + eps
        )


def overlap(a: Aabb, b: Aabb, eps: float = EPS) -> bool:
    """Check if two AABBs overlap.
    
    Two AABBs overlap if they overlap on every axis.
    Touching faces (zero gap) are NOT considered an overlap.
    
    Args:
        a: First AABB
        b: Second AABB
        eps: Epsilon for comparison
        
    Returns:
        True if the AABBs overlap
    """
    return (
        a.min[0] + eps < b.max[0] and b.min[0] + eps < a.max[0] and
        a.min[1] + eps < b.max[1] and b.min[1] + eps < a.max[1] and
        a.min[2] + eps < b.max[2] and b.min[2] + eps < a.max[2]
    )


def overlap_mask(a: Aabb, b: Aabb, eps: float = EPS) -> Tuple[bool, bool, bool]:
    """Get the overlap mask for each axis.
    
    Args:
        a: First AABB
        b: Second AABB
        eps: Epsilon for comparison
        
    Returns:
        A tuple of booleans indicating overlap on each axis (x, y, z)
    """
    return (
        a.min[0] < b.max[0] - eps and b.min[0] < a.max[0] - eps,
        a.min[1] < b.max[1] - eps and b.min[1] < a.max[1] - eps,
        a.min[2] < b.max[2] - eps and b.min[2] < a.max[2] - eps
    )


def intersection(a: Aabb, b: Aabb, eps: float = EPS) -> Aabb | None:
    """Get the intersection of two AABBs.
    
    Args:
        a: First AABB
        b: Second AABB
        eps: Epsilon for comparison
        
    Returns:
        The intersection AABB if they overlap, None otherwise
    """
    if not overlap(a, b, eps):
        return None
        
    min_point = (
        max(a.min[0], b.min[0]),
        max(a.min[1], b.min[1]),
        max(a.min[2], b.min[2])
    )
    
    max_point = (
        min(a.max[0], b.max[0]),
        min(a.max[1], b.max[1]),
        min(a.max[2], b.max[2])
    )
    
    return Aabb(min_point, max_point)


def separation(a: Aabb, b: Aabb, eps: float = EPS) -> Vec3:
    """Calculate the separation vector between two AABBs.
    
    For each axis, the separation is calculated as:
    s = max(b.min[i] - a.max[i], a.min[i] - b.max[i])
    
    Args:
        a: First AABB
        b: Second AABB
        eps: Epsilon for comparison
        
    Returns:
        The separation vector (positive = gap, negative = penetration)
    """
    s0 = max(b.min[0] - a.max[0], a.min[0] - b.max[0])
    s1 = max(b.min[1] - a.max[1], a.min[1] - b.max[1])
    s2 = max(b.min[2] - a.max[2], a.min[2] - b.max[2])
    
    # Values within eps of zero are reported as an exact 0.0 (touching faces)
    return tuple(0.0 if abs(s) <= eps else s for s in (s0, s1, s2))


def clearance(a: Aabb, b: Aabb, eps: float = EPS) -> float:
    """Calculate the clearance between two AABBs.
    
    Args:
        a: First AABB
        b: Second AABB
        eps: Epsilon for comparison
        
    Returns:
        The clearance (0.0 if overlapping)
    """
    sep = separation(a, b, eps)
    # Calculate the sum of positive components squared
    positive_separations = [max(s, 0) for s in sep]
    return sum(s * s for s in positive_separations) ** 0.5


def overlaps_any(subject: Aabb, others: Iterable[Aabb], ignore=(), eps: float = EPS) -> bool:
    """Check if the subject AABB overlaps with any of the others.
    
    Args:
        subject: The AABB to check
        others: An iterable of AABBs to check against
        ignore: Indices of others to skip
        eps: Epsilon for comparison
        
    Returns:
        True if subject overlaps with any of the others (excluding ignored ones)
    """
    for i, other in enumerate(others):
        if i in ignore:
            continue
        if overlap(subject, other, eps):
            return True
    return False


def min_clearance(subject: Aabb, others: Iterable[Aabb], ignore=(), eps: float = EPS) -> float:
    """Calculate the minimum clearance between the subject and all others.
    
    Args:
        subject: The AABB to check
        others: An iterable of AABBs to check against
        ignore: Indices of others to skip
        eps: Epsilon for comparison
        
    Returns:
        The minimum clearance
        
    Raises:
        ValueError: If no other AABBs are left after ignoring
    """
    min_clear = float('inf')
    found_any = False
    
    for i, other in enumerate(others):
        if i in ignore:
            continue
        found_any = True
        clear = clearance(subject, other, eps)
        if clear < min_clear:
            min_clear = clear
            
    if not found_any:
        raise ValueError("No AABBs left to test after ignoring")
        
    return min_clear


def nearest_index(subject: Aabb, others: Iterable[Aabb], ignore=(), eps: float = EPS) -> int:
    """Find the index of the nearest AABB.
    
    Args:
        subject: The AABB to check
        others: An iterable of AABBs to check against
        ignore: Indices of others to skip
        eps: Epsilon for comparison
        
    Returns:
        The index of the nearest AABB (lowest index in case of ties)
    """
    min_clear = float('inf')
    nearest_idx = -1
    
    for i, other in enumerate(others):
        if i in ignore:
            continue
        clear = clearance(subject, other, eps)
        if clear < min_clear:
            min_clear = clear
            nearest_idx = i
            
    if nearest_idx == -1:
        raise ValueError("No AABBs left to test after ignoring")
        
    return nearest_idx