"""Candidate ramp, receiver options and effective gap for one hop."""

from __future__ import annotations

from ..aabb import Aabb
from .chute_hop import _chute_hop
from .course import _Course
from .mathutil import ray_exit
from .model import Platform
from .pair_hop import _pair_hop
from .presets import _landing_size
from .ramp_hop import _ramp_candidate
from .wave_candidates import _push_receiver_options


def _candidate_options(course: _Course, seg_index: int, spec, rides_ramp,
                       heading: float, d, exit_dist: float, drop: float, gap: float,
                       is_pair: bool = False, is_chute: bool = False):
    """Candidate ramp, receiver options and effective gap for one hop, or None."""
    params = course.params
    prev = course.chain[-1]
    candidate_ramp = None
    if rides_ramp:
        builder = _pair_hop if is_pair else _chute_hop if is_chute else _ramp_candidate
        built = builder(course, spec, seg_index, prev, heading, d, exit_dist, drop)
        if built is None:
            return None
        candidate_ramp, candidate_size, center = built
        gap = 0.0
    else:
        candidate_size = _landing_size(params, seg_index + 1, course.checkpoints,
                                       base_size=course.size)
        # Bug 6: the centre distance is the predecessor's exit ray plus the gap
        # plus the *landing's* entry ray (platform sizes differ for checkpoints
        # and finish), so the nearest-edge 2D distance matches the drawn gap.
        dist = exit_dist + gap + ray_exit((candidate_size[0] / 2, candidate_size[1] / 2), d)
        center = (
            prev.center[0] + d[0] * dist,
            prev.center[1] + d[1] * dist,
            prev.center[2] - drop,
        )
    if spec.ascent_kind == "push":
        # Vertical ascent: the trigger_push launches the player straight up out
        # of a shaft centred over the entry platform, so the receiver must NOT
        # cover the shaft exit. Prefer a 96 u shaft and fall back to 64 u.
        base_receiver_size = _landing_size(params, seg_index + 1, course.checkpoints,
                                           base_size=course.size)
        options = _push_receiver_options(prev, d, drop, heading, seg_index,
                                         course.chain, base_receiver_size)
    else:
        candidate = Platform(
            index=seg_index + 1, center=center, size=candidate_size, heading=heading,
            aabb=Aabb.from_center_size(
                (center[0], center[1], center[2] - candidate_size[2] / 2), candidate_size
            ),
        )
        options = [(candidate, None)]
    return candidate_ramp, options, gap
