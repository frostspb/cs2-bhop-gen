import pytest
from bhop_gen.geometry.trajectory import (
    TrajectoryParams, 
    TrajectoryError, 
    generate, 
    ray_exit, 
    wrap_angle,
    unit_direction
)
from bhop_gen.geometry.aabb import min_clearance

def test_same_params_equal_trajectory():
    """1 same params -> equal Trajectory for seeds 0, 1, 42, 2024 (dataclass equality)."""
    P = TrajectoryParams(count=8)
    for s in (0, 1, 42, 2024):
        assert generate(P, seed=s) == generate(P, seed=s)

def test_different_seeds():
    """2 seeds 1..5: not all platforms' centre tuples are equal."""
    P = TrajectoryParams()
    traj1 = generate(P, seed=1)
    traj2 = generate(P, seed=2)
    traj3 = generate(P, seed=3)
    traj4 = generate(P, seed=4)
    traj5 = generate(P, seed=5)
    
    # At least one platform should have different centers
    assert not all(p1.center == p2.center for p1, p2 in zip(traj1.platforms, traj2.platforms))
    assert not all(p1.center == p2.center for p1, p2 in zip(traj2.platforms, traj3.platforms))
    assert not all(p1.center == p2.center for p1, p2 in zip(traj3.platforms, traj4.platforms))
    assert not all(p1.center == p2.center for p1, p2 in zip(traj4.platforms, traj5.platforms))

def test_count_6():
    """3 count=6 -> 6 platforms with indices 0..5 and 5 segments (start=i, end=i+1)."""
    P = TrajectoryParams(count=6)
    traj = generate(P)
    
    assert len(traj.platforms) == 6
    assert len(traj.segments) == 5
    
    # Check platform indices
    for i, platform in enumerate(traj.platforms):
        assert platform.index == i
    
    # Check segments
    for i, segment in enumerate(traj.segments):
        assert segment.start == i
        assert segment.end == i + 1

def test_first_platform():
    """4 platforms[0].center == (0, 0, 0) and heading == 0."""
    P = TrajectoryParams(count=1)  # Only generate first platform to test it
    traj = generate(P)
    
    assert traj.platforms[0].center == (0, 0, 0)
    assert traj.platforms[0].heading == 0

def test_segment_properties():
    """5-8: every segment properties within bounds and geometric relationships."""
    P = TrajectoryParams()
    traj = generate(P)
    
    # Check all segments have gaps within bounds
    for segment in traj.segments:
        assert P.gap[0] <= segment.gap <= P.gap[1]
        
    # Check all drops within bounds
    for segment in traj.segments:
        assert P.drop[0] <= segment.drop <= P.drop[1]
    
    # Check all turns within bounds
    for segment in traj.segments:
        assert P.turn[0] <= segment.turn <= P.turn[1]
    
    # Check that tops are non-increasing and z-differences match drops
    prev_z = None
    for i, platform in enumerate(traj.platforms):
        if prev_z is not None:
            expected_drop = prev_z - platform.center[2]
            assert abs(expected_drop - traj.segments[i-1].drop) < 1e-6
        prev_z = platform.center[2]
    
    # Check heading constraints
    for platform in traj.platforms:
        assert -180 < platform.heading <= 180
    
    # Check geometric relationships between platforms
    for i in range(len(traj.platforms) - 1):
        segment = traj.segments[i]
        start_platform = traj.platforms[i]
        end_platform = traj.platforms[i + 1]
        
        d = unit_direction(start_platform.heading)
        dx = end_platform.center[0] - start_platform.center[0]
        dy = end_platform.center[1] - start_platform.center[1]
        
        # Distance should match expected based on ray exit
        gap = segment.gap
        half_extents = (start_platform.size[0] / 2, start_platform.size[1] / 2)
        direction = d
        expected_dist = 2 * ray_exit(half_extents, direction) + gap
        
        # Check that the actual distance matches expected within tolerance
        actual_dist = (dx**2 + dy**2)**0.5
        assert abs(actual_dist - expected_dist) < 1e-6

def test_clearance():
    """9 all pairs with |i - j| >= 2: min_clearance >= P.clearance."""
    P = TrajectoryParams()
    traj = generate(P)
    
    for i in range(len(traj.platforms)):
        for j in range(i + 2, len(traj.platforms)):
            clearance = min_clearance(traj.platforms[i].aabb, [traj.platforms[j].aabb])
            assert clearance >= P.clearance

def test_bounds():
    """10 bounds contains every platform aabb and equals their union."""
    P = TrajectoryParams()
    traj = generate(P)
    
    # Check that bounds contain all platforms
    for platform in traj.platforms:
        assert traj.bounds.contains(platform.aabb)
    
    # Check that bounds is the union of all AABBs
    expected_bounds = traj.platforms[0].aabb
    for platform in traj.platforms[1:]:
        expected_bounds = expected_bounds.union(platform.aabb)
    
    assert traj.bounds == expected_bounds

def test_validation_errors():
    """11 pytest.raises(ValueError) for invalid parameters."""
    with pytest.raises(ValueError):
        generate(count=0)
    with pytest.raises(ValueError):
        generate(platform_size=(0, 1, 1))
    with pytest.raises(ValueError):
        generate(gap=(200, 100))
    with pytest.raises(ValueError):
        generate(drop=(-1, 5))
    with pytest.raises(ValueError):
        generate(turn=(10, -10))
    with pytest.raises(ValueError):
        generate(clearance=-1)
    with pytest.raises(ValueError):
        generate(max_attempts=0)

def test_trajectory_error():
    """12 pytest.raises(TrajectoryError) for impossible trajectory."""
    with pytest.raises(TrajectoryError):
        generate(count=5, turn=(90, 90), gap=(8, 8), drop=(0, 0), max_attempts=4, max_restarts=2)

def test_wrap_angle():
    """13 wrap_angle tests."""
    assert wrap_angle(190) == -170
    assert wrap_angle(-180) == 180
    assert wrap_angle(180) == 180
    assert wrap_angle(270) == -90
    assert wrap_angle(0) == 0

def test_ray_exit():
    """14 ray_exit tests."""
    # Test with half (256, 256)
    assert ray_exit((256, 256), (1, 0)) == pytest.approx(256, abs=1e-9)
    # For the unit diagonal the boundary is the corner: 256 * sqrt(2)
    assert ray_exit((256, 256), (2 ** -0.5, 2 ** -0.5)) == pytest.approx(256 * 2 ** 0.5, abs=1e-9)
    assert ray_exit((256, 256), (0.6, 0.8)) == pytest.approx(320, abs=1e-9)
    
    # Test zero vector raises ValueError
    with pytest.raises(ValueError):
        ray_exit((256, 256), (0, 0))

def test_seed_consistency():
    """15 generate(count=3, seed=7) == generate(TrajectoryParams(count=3, seed=7))."""
    traj1 = generate(count=3, seed=7)
    traj2 = generate(TrajectoryParams(count=3, seed=7))
    
    assert traj1 == traj2