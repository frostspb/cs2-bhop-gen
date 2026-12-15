import pytest
from bhop_gen.geometry.aabb import (
    Aabb, 
    overlap, 
    overlap_mask, 
    intersection, 
    separation, 
    clearance, 
    overlaps_any, 
    min_clearance, 
    nearest_index,
    EPS
)
from bhop_gen.geometry.mesh import Vec3


def test_from_center_size():
    # Test basic functionality
    aabb = Aabb.from_center_size((0, 0, 0), (2, 4, 6))
    assert aabb.min == (-1, -2, -3)
    assert aabb.max == (1, 2, 3)
    
    # Test center/size round-trip
    center = aabb.center
    size = aabb.size
    aabb2 = Aabb.from_center_size(center, size)
    assert aabb.min == aabb2.min
    assert aabb.max == aabb2.max


def test_from_center_size_errors():
    # Test ValueError for negative size
    with pytest.raises(ValueError):
        Aabb.from_center_size((0, 0, 0), (2, -1, 6))
        
    with pytest.raises(ValueError):
        Aabb.from_center_size((0, 0, 0), (0, 4, 6))


def test_from_bounds():
    # Test basic functionality
    aabb = Aabb.from_bounds((-1, -2, -3), (1, 2, 3))
    assert aabb.min == (-1, -2, -3)
    assert aabb.max == (1, 2, 3)


def test_from_bounds_errors():
    # Test ValueError for low > high
    with pytest.raises(ValueError):
        Aabb.from_bounds((1, 0, 0), (0, 0, 0))
        
    with pytest.raises(ValueError):
        Aabb.from_bounds((0, 1, 0), (0, 0, 0))


def test_from_points():
    # Test with scattered points
    points = [(0, 0, 0), (1, 2, 3), (-1, -2, -3)]
    aabb = Aabb.from_points(points)
    assert aabb.min == (-1, -2, -3)
    assert aabb.max == (1, 2, 3)
    
    # Test with from_bounds equivalence
    points = [(0, 0, 0), (1, 2, 3)]
    aabb1 = Aabb.from_points(points)
    aabb2 = Aabb.from_bounds((0, 0, 0), (1, 2, 3))
    assert aabb1.min == aabb2.min
    assert aabb1.max == aabb2.max


def test_from_points_errors():
    # Test ValueError for empty points
    with pytest.raises(ValueError):
        Aabb.from_points([])


def test_from_box():
    # Create a mock box object with center and size attributes
    class MockBox:
        def __init__(self, center, size):
            self.center = center
            self.size = size
    
    box = MockBox((0, 0, 0), (2, 4, 6))
    aabb = Aabb.from_box(box)
    assert aabb.min == (-1, -2, -3)
    assert aabb.max == (1, 2, 3)


def test_properties():
    # Test center and size properties
    aabb = Aabb.from_center_size((0, 0, 0), (2, 4, 6))
    assert aabb.center == (0, 0, 0)
    assert aabb.size == (2, 4, 6)


def test_expanded():
    # Test uniform expansion
    aabb = Aabb.from_center_size((0, 0, 0), (2, 4, 6))
    expanded = aabb.expanded(1)
    assert expanded.min == (-2, -3, -4)
    assert expanded.max == (2, 3, 4)
    
    # Test per-axis expansion
    expanded = aabb.expanded((1, 2, 3))
    assert expanded.min == (-2, -4, -6)
    assert expanded.max == (2, 4, 6)


def test_translated():
    aabb = Aabb.from_center_size((0, 0, 0), (2, 4, 6))
    translated = aabb.translated((1, 2, 3))
    assert translated.min == (0, 0, 0)
    assert translated.max == (2, 4, 6)


def test_union():
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((1, 1, 1), (2, 2, 2))
    union_aabb = aabb1.union(aabb2)
    assert union_aabb.min == (-1, -1, -1)
    assert union_aabb.max == (2, 2, 2)


def test_contains_point():
    aabb = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    
    # Test point inside
    assert aabb.contains_point((0, 0, 0))
    
    # Test point on corner
    assert aabb.contains_point((1, 1, 1))
    
    # Test point just outside
    assert not aabb.contains_point((1.1, 0, 0))
    
    # Test point far outside
    assert not aabb.contains_point((5, 5, 5))


def test_contains():
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((0, 0, 0), (1, 1, 1))
    
    # Test smaller inside
    assert aabb1.contains(aabb2)
    
    # Test larger outside
    assert not aabb2.contains(aabb1)


def test_overlap():
    # Identical boxes should overlap
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    assert overlap(aabb1, aabb2)
    
    # Touching on X axis should not overlap
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((2, 0, 0), (2, 2, 2))
    assert not overlap(aabb1, aabb2)
    
    # Touching with small epsilon should not overlap
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((2 - 1e-7, 0, 0), (2, 2, 2))
    assert not overlap(aabb1, aabb2)
    
    # Overlapping on X axis
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((1.9, 0, 0), (2, 2, 2))
    assert overlap(aabb1, aabb2)
    
    # Separated on Z axis
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((0, 0, 3), (2, 2, 2))
    assert not overlap(aabb1, aabb2)


def test_overlap_eps():
    # Penetration below the default eps (1e-6) is not an overlap, above it is
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((0, 0, 2 - 5e-7), (2, 2, 2))  # penetrates by 5e-7 on Z
    assert not overlap(aabb1, aabb2)
    aabb2 = Aabb.from_center_size((0, 0, 2 - 5e-5), (2, 2, 2))  # penetrates by 5e-5 on Z
    assert overlap(aabb1, aabb2)


def test_overlap_mask():
    # Separated on Z only
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((0, 0, 3), (2, 2, 2))
    mask = overlap_mask(aabb1, aabb2)
    assert mask == (True, True, False)


def test_separation():
    # Test with no overlap
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((3, 0, 0), (2, 2, 2))
    sep = separation(aabb1, aabb2)
    assert sep[0] == 1.0  # gap of 1
    assert sep[1] == -2.0  # identical Y ranges: full penetration
    assert sep[2] == -2.0  # identical Z ranges: full penetration
    
    # Test with overlap
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((1, 0, 0), (2, 2, 2))
    sep = separation(aabb1, aabb2)
    assert sep[0] == -1.0  # penetration of 1
    assert sep[1] == -2.0  # identical Y ranges: full penetration
    assert sep[2] == -2.0  # identical Z ranges: full penetration
    
    # Test with touching
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((2, 0, 0), (2, 2, 2))
    sep = separation(aabb1, aabb2)
    assert sep[0] == 0.0   # touching


def test_clearance():
    # Test with corner gaps (3, 4, 0) -> 3-4-5 triangle
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((5, 6, 0), (2, 2, 2))
    clear = clearance(aabb1, aabb2)
    assert clear == pytest.approx(5.0, abs=1e-9)  # sqrt(3^2 + 4^2)
    
    # Test with face gap of 2
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((0, 4, 0), (2, 2, 2))
    clear = clearance(aabb1, aabb2)
    assert clear == pytest.approx(2.0, abs=1e-9)
    
    # Test with overlap
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((1, 0, 0), (2, 2, 2))
    clear = clearance(aabb1, aabb2)
    assert clear == 0.0
    
    # Test with touching
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((2, 0, 0), (2, 2, 2))
    clear = clearance(aabb1, aabb2)
    assert clear == 0.0


def test_intersection():
    # Test overlapping boxes
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((1, 0, 0), (2, 2, 2))
    inter = intersection(aabb1, aabb2)
    assert inter.min == (0, -1, -1)
    assert inter.max == (1, 1, 1)
    
    # Test non-overlapping boxes
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((3, 0, 0), (2, 2, 2))
    inter = intersection(aabb1, aabb2)
    assert inter is None


def test_overlaps_any():
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((1, 0, 0), (2, 2, 2))
    aabb3 = Aabb.from_center_size((5, 0, 0), (2, 2, 2))
    
    # Should overlap with aabb2
    assert overlaps_any(aabb1, [aabb2, aabb3])
    
    # Should not overlap with aabb3 only
    assert not overlaps_any(aabb1, [aabb3])
    
    # Test ignore functionality
    assert not overlaps_any(aabb1, [aabb2, aabb3], ignore=[0])  # Ignore first (aabb2)
    assert overlaps_any(aabb1, [aabb2, aabb3], ignore=[1])  # Ignore second (aabb3)


def test_min_clearance():
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((1, 0, 0), (2, 2, 2))
    aabb3 = Aabb.from_center_size((5, 0, 0), (2, 2, 2))
    
    # aabb2 overlaps aabb1 -> 0.0 wins over the distance to aabb3
    clear = min_clearance(aabb1, [aabb2, aabb3])
    assert clear == pytest.approx(0.0, abs=1e-9)
    
    # Test with ignore: only aabb3 is left (x 4..6 vs x -1..1 -> gap of 3)
    clear = min_clearance(aabb1, [aabb2, aabb3], ignore=[0])
    assert clear == pytest.approx(3.0, abs=1e-9)
    
    # Test error when nothing left to test
    with pytest.raises(ValueError):
        min_clearance(aabb1, [aabb2, aabb3], ignore=[0, 1])


def test_nearest_index():
    aabb1 = Aabb.from_center_size((0, 0, 0), (2, 2, 2))
    aabb2 = Aabb.from_center_size((1, 0, 0), (2, 2, 2))
    aabb3 = Aabb.from_center_size((5, 0, 0), (2, 2, 2))
    
    # Should return index of nearest (aabb2)
    idx = nearest_index(aabb1, [aabb2, aabb3])
    assert idx == 0
    
    # Test with ignore
    idx = nearest_index(aabb1, [aabb2, aabb3], ignore=[0])
    assert idx == 1  # Should return index of aabb3
    
    # Test error when nothing left to test
    with pytest.raises(ValueError):
        nearest_index(aabb1, [aabb2, aabb3], ignore=[0, 1])


def test_property_loop():
    # Test with random data (own generator: the global random state stays untouched)
    import random
    rng = random.Random(1234)
    
    # Generate 300 boxes in [-50, 50]^3 with sizes [1, 20]
    boxes = []
    for _ in range(300):
        center = (rng.uniform(-50, 50), rng.uniform(-50, 50), rng.uniform(-50, 50))
        size = (rng.uniform(1, 20), rng.uniform(1, 20), rng.uniform(1, 20))
        boxes.append(Aabb.from_center_size(center, size))
    
    # Test properties
    for i, aabb in enumerate(boxes):
        # Test that center/size round-trip works (within float rounding)
        center = aabb.center
        size = aabb.size
        aabb2 = Aabb.from_center_size(center, size)
        assert aabb.min == pytest.approx(aabb2.min)
        assert aabb.max == pytest.approx(aabb2.max)
        
        # Test that union contains both operands
        if i > 0:
            union = boxes[i-1].union(aabb)
            assert union.contains(boxes[i-1])
            assert union.contains(aabb)
            
        # Test overlap relationships
        for j in range(i):
            aabb1 = boxes[j]
            # Test that clearance is 0 iff overlap
            clear = clearance(aabb1, aabb)
            overlaps = overlap(aabb1, aabb)
            if overlaps:
                assert clear == 0.0
            else:
                assert clear > 0.0
                
            # Test that intersection is None iff not overlap
            inter = intersection(aabb1, aabb)
            if overlaps:
                assert inter is not None
            else:
                assert inter is None