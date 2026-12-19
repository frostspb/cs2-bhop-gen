"""``TrajectoryParams.validate()`` messages are pinned to the pre-table implementation.

The expected texts were recorded from the branch-based ``validate()`` of commit 9a43962,
before the rules became the ``_RULES`` table: same check order, same first failure, same wording.
"""

from __future__ import annotations

import pytest

from bhop_gen.geometry.trajectory import TrajectoryParams

#: ``(overrides for for_preset, expected message)``: the first broken rule raises.
CASES = [
    ({'count': 0}, 'count must be >= 1'),
    ({'platform_size': (0.0, 1.0, 1.0)}, 'platform_size components must be > 0'),
    ({'gap': (5.0, 1.0)}, 'gap low value must not exceed high value'),
    ({'drop': (5.0, 1.0)}, 'drop low value must not exceed high value'),
    ({'drop': (-1.0, 5.0)}, 'drop must be >= 0 unless allow_uphill is enabled'),
    ({'turn': (5.0, 1.0)}, 'turn low value must not exceed high value'),
    ({'clearance': -1.0}, 'clearance must be >= 0'),
    ({'max_attempts': 0}, 'max_attempts must be >= 1'),
    ({'max_restarts': -1}, 'max_restarts must be >= 0'),
    ({'ramp_every': -1}, 'ramp_every must be >= 0'),
    ({'ramp_every': 1}, 'ramp_every must be >= 2: a ramp needs a flat segment to land on and drop from'),
    ({'ramp_entry_offset': -1.0}, 'ramp_entry_offset must be >= 0'),
    ({'first_gap_max': 0.0}, 'first_gap_max must be > 0'),
    ({'v_entry': 0.0}, 'v_entry must be > 0'),
    ({'landing_scale': 0.5}, 'landing_scale must be >= 1'),
    ({'max_flat_streak': 0}, 'max_flat_streak must be >= 1'),
    ({'wave_len': 2}, 'wave_len must be None, 0, or a (low, high) pair within 3..5'),
    ({'wave_len': (1, 2)}, 'wave_len values must be within 3..5'),
    ({'wave_len': (1, 2, 3)}, 'wave_len must be a (low, high) pair or None'),
    ({'wave_len': (0, 1)}, 'wave_len values must be within 3..5'),
    ({'wave_len': (6, 6)}, 'wave_len values must be within 3..5'),
    ({'clearance_z': 10.0}, 'clearance_z must be within 256.0..320.0'),
    ({'clearance_z': 10000.0}, 'clearance_z must be within 256.0..320.0'),
    ({'ascent': 'x'}, "ascent must be one of ('push', 'ramp'), got 'x'"),
    ({'ascent_height': 0.0}, 'ascent_height must be > 0'),
    ({'ascent_offset': 0.0}, 'ascent_offset must be > 0'),
    ({'ascent_ramp_rise': 0.0}, 'ascent_ramp_rise must be >= 256.0'),
    ({'checkpoint_every': (0, 2)}, 'checkpoint_every must be None or a positive (low, high) pair'),
    ({'checkpoint_every': (2, 1)}, 'checkpoint_every must be None or a positive (low, high) pair'),
    ({'checkpoint_every': (1, 2, 3)}, 'checkpoint_every must be None or a positive (low, high) pair'),
    ({'spawn_count': True}, 'spawn_count must be None, an int >= 1 or a (low, high) pair'),
    ({'spawn_count': 0}, 'spawn_count must be >= 1'),
    ({'spawn_count': (0, 2)}, 'spawn_count must be a positive (low, high) pair'),
    ({'spawn_count': (2, 1)}, 'spawn_count must be a positive (low, high) pair'),
    ({'spawn_count': (1, 2, 3)}, 'spawn_count must be a positive (low, high) pair'),
    ({'finish': 1}, 'finish must be a bool'),
    ({'secrets_count': True}, 'secrets_count must be None, an int >= 0 or a (low, high) pair'),
    ({'secrets_count': -1}, 'secrets_count must be >= 0'),
    ({'secrets_count': (2, 1)}, 'secrets_count must be a non-negative (low, high) pair'),
    ({'ascent': 'ramp', 'turn': (0.0, 0.0)}, 'ramp ascent needs a nonzero turn range'),
    ({'ramp_every': 2, 'ramp_length': 0.0}, 'ramp_length must be > 0'),
    ({'ramp_every': 2, 'ramp_base_width': 0.0}, 'ramp_base_width must be > 0'),
    ({'ramp_every': 2, 'ramp_entry_speed': 0.0}, 'ramp_entry_speed must be > 0'),
    ({'ramp_every': 2, 'ramp_slope': 10.0}, 'ramp_slope must be within 45.0..55.0, got 10.0'),
    ({'ramp_every': 2, 'drop': (0.0, 0.0)}, 'ramps need a positive drop'),
]


@pytest.mark.parametrize(
    ("overrides, message"),
    CASES,
)
def test_validate_reports_the_pinned_message(overrides, message) -> None:
    with pytest.raises(ValueError) as info:
        TrajectoryParams.for_preset("medium", **overrides)

    assert str(info.value) == message

