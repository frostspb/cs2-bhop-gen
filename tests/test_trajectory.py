import pytest

from bhop_gen.geometry.aabb import min_clearance, overlap
from bhop_gen.geometry.ramps import SurfRamp, landing_point
from bhop_gen.geometry.trajectory import (
    DEFAULT_FIRST_GAP_MIN,
    RAMP_EDGE_CLEARANCE,
    RAMP_LANDING_MARGIN,
    TrajectoryError,
    TrajectoryParams,
    generate,
    max_gap_for,
    ray_exit,
    unit_direction,
    wrap_angle,
)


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
    
    # Check all segments have gaps within bounds (the upper bound scales with
    # drop); the straight warm-up hop off platform 0 is capped by first_gap_max.
    for index, segment in enumerate(traj.segments):
        if index == 0:
            assert DEFAULT_FIRST_GAP_MIN <= segment.gap <= P.first_gap_max
            continue
        assert P.gap[0] <= segment.gap <= max_gap_for(segment.drop, P.gap[1])
        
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


# --- ramp segments (Stage 2.4b) ---------------------------------------------


def _half(P: TrajectoryParams) -> tuple[float, float]:
    return (P.platform_size[0] / 2, P.platform_size[1] / 2)


def _assert_ramp_invariants(traj, P: TrajectoryParams) -> None:
    """Geometry, landing, non-overlap and bounds invariants of the ramp brief."""
    assert len(traj.ramps) == len({index for index, _ in traj.ramps})
    for segment_index, ramp in traj.ramps:
        segment = traj.segments[segment_index]
        assert segment.start == segment_index and segment.end == segment_index + 1
        prev = traj.platforms[segment_index]
        nxt = traj.platforms[segment_index + 1]
        d = unit_direction(prev.heading)  # the leaving heading == this segment's heading
        exit_dist = ray_exit((prev.size[0] / 2, prev.size[1] / 2), d)

        # The ridge top starts set back from the predecessor's edge by ramp_entry_offset
        ridge_start, ridge_end = ramp.vertices()[:2]
        assert ridge_start[2] == pytest.approx(prev.center[2], abs=1e-9)
        assert ridge_end[2] == pytest.approx(prev.center[2], abs=1e-9)
        ridge_offset = exit_dist + P.ramp_entry_offset
        assert ridge_start[0] == pytest.approx(prev.center[0] + d[0] * ridge_offset, abs=1e-9)
        assert ridge_start[1] == pytest.approx(prev.center[1] + d[1] * ridge_offset, abs=1e-9)
        # the ridge itself spans L along d, so its midpoint is half a ramp further on
        assert (ridge_start[0] + ridge_end[0]) / 2 == pytest.approx(
            prev.center[0] + d[0] * (ridge_offset + P.ramp_length / 2), abs=1e-9
        )
        assert (ridge_start[1] + ridge_end[1]) / 2 == pytest.approx(
            prev.center[1] + d[1] * (ridge_offset + P.ramp_length / 2), abs=1e-9
        )
        # ``exit_point`` z is the wedge mid-height (center.z); the ride leaves at the ridge top
        assert ramp.exit_point()[2] == pytest.approx(prev.center[2] - ramp.height / 2, abs=1e-9)

        # The landing platform's leading corner clears the wedge far end by
        # RAMP_EDGE_CLEARANCE along the travel direction; the ballistic landing
        # point already clears it or the slab is pushed forward along d.
        assert prev.center[2] - nxt.center[2] == pytest.approx(segment.drop, abs=1e-9)
        exit_x, exit_y, _ = ramp.exit_point()
        landed = landing_point(
            (exit_x, exit_y, prev.center[2]),
            ramp.exit_velocity(P.ramp_entry_speed),
            prev.center[2] - segment.drop,
        )
        assert nxt.size[0] == pytest.approx(P.platform_size[0] * P.landing_scale, abs=1e-9)
        assert nxt.size[1] == pytest.approx(P.platform_size[1] * P.landing_scale, abs=1e-9)
        assert nxt.size[2] == pytest.approx(P.platform_size[2], abs=1e-9)
        landing_exit = ray_exit((nxt.size[0] / 2, nxt.size[1] / 2), d)
        wedge_end = exit_dist + P.ramp_entry_offset + P.ramp_length
        along_landed = (landed[0] - prev.center[0]) * d[0] + (landed[1] - prev.center[1]) * d[1]
        support = abs(d[0]) * nxt.size[0] / 2 + abs(d[1]) * nxt.size[1] / 2
        expected_shift = (
            wedge_end + RAMP_EDGE_CLEARANCE - along_landed - landing_exit + support
        )
        assert nxt.center[0] == pytest.approx(
            landed[0] + d[0] * (landing_exit + expected_shift), abs=1e-9
        )
        assert nxt.center[1] == pytest.approx(
            landed[1] + d[1] * (landing_exit + expected_shift), abs=1e-9
        )
        assert nxt.center[2] == pytest.approx(landed[2], abs=1e-9)
        assert segment.gap == 0.0
        # The ballistic landing point keeps the 24 u edge margin the validator wants.
        margin = min(
            landed[0] - nxt.aabb.min[0],
            nxt.aabb.max[0] - landed[0],
            landed[1] - nxt.aabb.min[1],
            nxt.aabb.max[1] - landed[1],
        )
        assert margin >= RAMP_LANDING_MARGIN - 1e-6

        # Horizontal geometry of the wedge against its entry and landing slabs.
        low_x, high_x = nxt.aabb.min[0], nxt.aabb.max[0]
        low_y, high_y = nxt.aabb.min[1], nxt.aabb.max[1]
        corners = [(x, y) for x in (low_x, high_x) for y in (low_y, high_y)]
        leading = min(
            (c[0] - prev.center[0]) * d[0] + (c[1] - prev.center[1]) * d[1]
            for c in corners
        )
        assert leading - wedge_end >= RAMP_EDGE_CLEARANCE - 1e-6
        # Entry gap: the wedge ridge starts ramp_entry_offset past the platform
        # edge along the travel direction and the AABBs are disjoint in XY.
        assert not (ramp.aabb.min[0] < prev.aabb.max[0] - 1e-6 and prev.aabb.min[0] < ramp.aabb.max[0] - 1e-6
                    and ramp.aabb.min[1] < prev.aabb.max[1] - 1e-6 and prev.aabb.min[1] < ramp.aabb.max[1] - 1e-6)
        # When XY footprints of the wedge and either neighbour overlap, the
        # vertical air between them keeps RAMP_EDGE_CLEARANCE.
        for slab in (prev.aabb, nxt.aabb):
            xy_overlap = (
                ramp.aabb.min[0] < slab.max[0] - 1e-6
                and slab.min[0] < ramp.aabb.max[0] - 1e-6
                and ramp.aabb.min[1] < slab.max[1] - 1e-6
                and slab.min[1] < ramp.aabb.max[1] - 1e-6
            )
            if not xy_overlap:
                continue
            if ramp.aabb.min[2] >= slab.max[2]:
                z_gap = ramp.aabb.min[2] - slab.max[2]
            elif slab.min[2] >= ramp.aabb.max[2]:
                z_gap = slab.min[2] - ramp.aabb.max[2]
            else:
                z_gap = 0.0
            assert z_gap >= RAMP_EDGE_CLEARANCE - 1e-6

    # No ramp overlaps any platform; neighbours only need non-overlap, the rest need clearance
    for segment_index, ramp in traj.ramps:
        for index, platform in enumerate(traj.platforms):
            assert not overlap(ramp.aabb, platform.aabb)
            if index not in (segment_index, segment_index + 1):
                assert min_clearance(ramp.aabb, [platform.aabb]) >= P.clearance

    # Ramps never overlap each other and keep the clearance between them
    for i in range(len(traj.ramps)):
        for j in range(i + 1, len(traj.ramps)):
            assert not overlap(traj.ramps[i][1].aabb, traj.ramps[j][1].aabb)
            assert min_clearance(traj.ramps[i][1].aabb, [traj.ramps[j][1].aabb]) >= P.clearance

    # Non-adjacent platforms keep the clearance
    for i in range(len(traj.platforms)):
        for j in range(i + 2, len(traj.platforms)):
            assert min_clearance(traj.platforms[i].aabb, [traj.platforms[j].aabb]) >= P.clearance

    # Bounds cover everything
    for platform in traj.platforms:
        assert traj.bounds.contains(platform.aabb)
    for _, ramp in traj.ramps:
        assert traj.bounds.contains(ramp.aabb)


def test_ramps_disabled():
    """16 ramp_every=0 -> no ramps at all."""
    traj = generate(count=6, seed=3)
    assert traj.params.ramp_every == 0
    assert traj.ramps == ()


def test_ramp_indices_and_params():
    """17 ramp_every=4 -> segments 3, 7, 11 ride ramps with the segment heading and the params."""
    P = TrajectoryParams(count=13, seed=1, ramp_every=4)
    traj = generate(P)

    assert [index for index, _ in traj.ramps] == [3, 7, 11]
    for segment_index, ramp in traj.ramps:
        assert isinstance(ramp, SurfRamp)
        # the platform's heading is the LEAVING segment's heading == this ramp's segment
        assert ramp.heading == pytest.approx(traj.platforms[segment_index].heading, abs=1e-9)
        assert ramp.side == 1
        assert ramp.length == pytest.approx(P.ramp_length, abs=1e-9)
        assert ramp.base_width == pytest.approx(P.ramp_base_width, abs=1e-9)
        assert ramp.slope_deg == pytest.approx(P.ramp_slope, abs=1e-9)


def test_ramp_geometry_and_landing():
    """18-19 ridge placement, landing point, gap 0 on ramps / in range on flats."""
    P = TrajectoryParams(count=13, seed=1, ramp_every=4)
    traj = generate(P)
    _assert_ramp_invariants(traj, P)

    ramp_indices = {index for index, _ in traj.ramps}
    for index, segment in enumerate(traj.segments):
        if index in ramp_indices:
            continue
        if index == 0:
            assert DEFAULT_FIRST_GAP_MIN <= segment.gap <= P.first_gap_max
            continue
        assert P.gap[0] <= segment.gap <= max_gap_for(segment.drop, P.gap[1])


def test_ramp_no_overlap():
    """20-21 every ramp clears platforms/ramps, non-adjacent pairs keep the clearance."""
    P = TrajectoryParams(count=13, seed=1, ramp_every=4)
    traj = generate(P)
    _assert_ramp_invariants(traj, P)


def test_ramp_bounds():
    """22 bounds contains every platform and ramp AABB."""
    P = TrajectoryParams(count=12, seed=1, ramp_every=4)
    traj = generate(P)

    expected = traj.platforms[0].aabb
    for platform in traj.platforms[1:]:
        expected = expected.union(platform.aabb)
    for _, ramp in traj.ramps:
        expected = expected.union(ramp.aabb)

    assert traj.bounds == expected
    for _, ramp in traj.ramps:
        assert traj.bounds.contains(ramp.aabb)


def test_ramp_validation_errors():
    """23 invalid ramp params -> ValueError."""
    with pytest.raises(ValueError):
        generate(ramp_every=-1)
    with pytest.raises(ValueError):
        generate(ramp_every=1)
    with pytest.raises(ValueError):
        generate(ramp_every=2, ramp_length=0)
    with pytest.raises(ValueError):
        generate(ramp_every=2, ramp_base_width=0)
    with pytest.raises(ValueError):
        generate(ramp_every=2, ramp_slope=44)
    with pytest.raises(ValueError):
        generate(ramp_every=2, ramp_slope=56)
    with pytest.raises(ValueError):
        generate(ramp_every=2, ramp_entry_speed=0)
    with pytest.raises(ValueError):
        generate(ramp_every=2, drop=(0, 0))

    # A positive drop range is fine
    assert generate(ramp_every=2, drop=(0, 64), count=4).ramps != ()


def test_ramp_determinism():
    """24 same params -> equal Trajectory (ramps included); kwargs form == params form."""
    P = TrajectoryParams(count=12, ramp_every=4)
    for seed in (1, 7, 42):
        assert generate(P, seed=seed) == generate(P, seed=seed)
        assert generate(P, seed=seed).ramps == tuple(generate(P, seed=seed).ramps)

    kwargs = generate(count=12, seed=5, ramp_every=3, ramp_length=320.0)
    explicit = generate(TrajectoryParams(count=12, seed=5, ramp_every=3, ramp_length=320.0))
    assert kwargs == explicit


def test_ramp_every_and_seeds():
    """25 ramp_every 2..5 x seeds 0..9: generation succeeds and the invariants hold."""
    for ramp_every in (2, 3, 4, 5):
        for seed in range(10):
            P = TrajectoryParams(count=8, seed=seed, ramp_every=ramp_every)
            traj = generate(P)
            assert traj.ramps, (ramp_every, seed)
            _assert_ramp_invariants(traj, P)


def test_ramp_indices_survive_restarts():
    """26 ramps are reset on restart: indices strictly increasing and inside segments."""
    P = TrajectoryParams(count=12, seed=3, ramp_every=2, gap=(8, 8), max_attempts=1)
    traj = generate(P)

    assert traj.restarts >= 1
    indices = [index for index, _ in traj.ramps]
    assert indices == sorted(indices)
    assert len(indices) == len(set(indices))
    expected = [i for i, segment in enumerate(traj.segments) if segment.is_ramp]
    assert indices == expected
    assert len(indices) == len(traj.segments) // P.ramp_every
    assert all(b - a >= 2 for a, b in zip(indices, indices[1:]))