"""Seeded platform-chain trajectory generator.

Tier waves (Stage 3.2a)
-----------------------
When ``TrajectoryParams.wave_len`` is enabled the map is a sequence of tiers:
every complete tier descends for ``wave_len`` ordinary segments and then raises
the player back to the next tier height with an :class:`Ascent`.

* ``ascent="push"`` reserves a vertical shaft centred over the entry
  platform; the receiving platform is shifted forward along the departure
  heading so its near edge keeps ``PUSH_EXIT_GAP`` from the shaft footprint
  (it must never cover the shaft exit).  The shaft AABB (entry top to receiver
  bottom) is reported in :class:`Ascent` so Stage 3.2b can fill it with a
  ``trigger_push`` without recomputing it.
* ``ascent="ramp"`` is a *stepped* uphill ramp: ordinary platforms climbed with
  negative-drop hops whose per-step rise stays under
  ``ASCENT_RAMP_STEP_RISE_MAX`` (so the validator's ballistic rule holds); the
  first step makes a real yaw turn.

Why a wedge surf ramp cannot be used uphill: ``SurfRamp.exit_velocity`` always
returns a horizontal velocity (``vz == 0``) and ``ramps.flight_time`` solves
``vz^2 + 2 g (z0 - target_z)``; for a target above the launch point the
discriminant is negative, so the ballistic model has no real solution. A
45-55 degree wedge therefore cannot deliver an upward exit under the current
model, and the uphill ascent is modelled as flat uphill hops instead of faking
a vertical launch.

With ``wave_len`` disabled (``None`` or ``(0, 0)``) generation follows the
original single descending chain and consumes the RNG in exactly the same
order.
"""

from __future__ import annotations

import math as math
import random as random
from dataclasses import dataclass as dataclass
from dataclasses import replace as replace
from enum import Enum as Enum
from functools import lru_cache as lru_cache
from math import ceil as ceil
from math import cos as cos
from math import radians as radians
from math import sin as sin
from math import tan as tan
from typing import TYPE_CHECKING as TYPE_CHECKING
from typing import Tuple as Tuple

from ..aabb import Aabb as Aabb
from ..aabb import Vec2 as Vec2
from ..aabb import Vec3 as Vec3
from ..aabb import min_clearance as min_clearance
from ..aabb import overlap as overlap
from ..aabb import overlap_mask as overlap_mask
from ..aabb import separation as separation
from ..ballistics import FIRST_HOP_V_ENTRY as FIRST_HOP_V_ENTRY
from ..ballistics import JUMP_VZ as JUMP_VZ
from ..ballistics import RAMP_LANDING_MARGIN as RAMP_LANDING_MARGIN
from ..ballistics import REACH_MARGIN as REACH_MARGIN
from ..ballistics import SV_GRAVITY as SV_GRAVITY
from ..ballistics import V_ENTRY as V_ENTRY
from ..ballistics import push_arc_hit as push_arc_hit
from ..ballistics import push_solution as push_solution
from ..ballistics import reach_limit as reach_limit
from ..ballistics import solve_push as solve_push
from .candidate_options import _candidate_options as _candidate_options
from .chute_hop import _chute_hop as _chute_hop
from .constants import ASCENT_KINDS as ASCENT_KINDS
from .constants import ASCENT_RAMP_MIN_RISE as ASCENT_RAMP_MIN_RISE
from .constants import ASCENT_RAMP_STEP_RISE_MAX as ASCENT_RAMP_STEP_RISE_MAX
from .constants import ASCENT_RAMP_STEPS_MAX as ASCENT_RAMP_STEPS_MAX
from .constants import ASCENT_RECEIVER_MARGIN as ASCENT_RECEIVER_MARGIN
from .constants import ASCENT_SHAFT_MIN_SIZE as ASCENT_SHAFT_MIN_SIZE
from .constants import ASCENT_SHAFT_SIZE as ASCENT_SHAFT_SIZE
from .constants import CHECKPOINT_SIZE as CHECKPOINT_SIZE
from .constants import CLEARANCE_Z_EPS as CLEARANCE_Z_EPS
from .constants import CLEARANCE_Z_MAX as CLEARANCE_Z_MAX
from .constants import CLEARANCE_Z_MIN as CLEARANCE_Z_MIN
from .constants import COURSE_LOOKAHEAD as COURSE_LOOKAHEAD
from .constants import DECK_MAX as DECK_MAX
from .constants import DECK_MIN as DECK_MIN
from .constants import DEFAULT_ASCENT_HEIGHT as DEFAULT_ASCENT_HEIGHT
from .constants import DEFAULT_ASCENT_OFFSET as DEFAULT_ASCENT_OFFSET
from .constants import DEFAULT_ASCENT_RAMP_RISE as DEFAULT_ASCENT_RAMP_RISE
from .constants import DEFAULT_CLEARANCE_Z as DEFAULT_CLEARANCE_Z
from .constants import DEFAULT_FIRST_GAP_MAX as DEFAULT_FIRST_GAP_MAX
from .constants import DEFAULT_FIRST_GAP_MIN as DEFAULT_FIRST_GAP_MIN
from .constants import DEFAULT_WAVE_LEN as DEFAULT_WAVE_LEN
from .constants import FINISH_SIZE as FINISH_SIZE
from .constants import GAP_REFERENCE_DROP as GAP_REFERENCE_DROP
from .constants import GAP_SLOPE_MARGIN as GAP_SLOPE_MARGIN
from .constants import PUSH_EXIT_GAP as PUSH_EXIT_GAP
from .constants import PUSH_GAP_STEP as PUSH_GAP_STEP
from .constants import PUSH_RECEIVER_SIZE as PUSH_RECEIVER_SIZE
from .constants import RAMP_EDGE_CLEARANCE as RAMP_EDGE_CLEARANCE
from .constants import SPAWN_COLUMNS as SPAWN_COLUMNS
from .constants import SPAWN_MARGIN as SPAWN_MARGIN
from .constants import SPAWN_SPACING as SPAWN_SPACING
from .constants import TURN_EPS as TURN_EPS
from .course import _Course as _Course
from .generate import generate as generate
from .generate_ramp import _flat_hop as _flat_hop
from .generate_ramp import _ramp_hop as _ramp_hop
from .hops import _ascent_hop as _ascent_hop
from .hops import _descent_hop as _descent_hop
from .mathutil import _xy_footprints_overlap as _xy_footprints_overlap
from .mathutil import _xy_overlap as _xy_overlap
from .mathutil import _z_gap as _z_gap
from .mathutil import ray_exit as ray_exit
from .mathutil import unit_direction as unit_direction
from .mathutil import wrap_angle as wrap_angle
from .model import Ascent as Ascent
from .model import Platform as Platform
from .model import Segment as Segment
from .model import Tier as Tier
from .model import Trajectory as Trajectory
from .model import TrajectoryError as TrajectoryError
from .pair_hop import _pair_hop as _pair_hop
from .pair_hop import pair_exit_origin as pair_exit_origin
from .params import TrajectoryParams as TrajectoryParams
from .plan import plan_segment_kinds as plan_segment_kinds
from .plan_kinds import CHUTE_PROB as CHUTE_PROB
from .plan_kinds import _plan_chutes as _plan_chutes
from .plan_kinds import _plan_wave_kinds as _plan_wave_kinds
from .presets import PRESETS as PRESETS
from .presets import Difficulty as Difficulty
from .presets import _deck_state_fits as _deck_state_fits
from .presets import _draw_spawn_count as _draw_spawn_count
from .presets import _drop_for_reach as _drop_for_reach
from .presets import _fit_drop_to_gap as _fit_drop_to_gap
from .presets import _landing_size as _landing_size
from .presets import _min_ramp_drop as _min_ramp_drop
from .presets import _plan_checkpoints as _plan_checkpoints
from .presets import _push_shaft_gap_pairs as _push_shaft_gap_pairs
from .presets import _ramp_landing_threshold as _ramp_landing_threshold
from .presets import _remaining_feasible as _remaining_feasible
from .presets import max_gap_for as max_gap_for
from .presets import spawn_footprint as spawn_footprint
from .presets import spawn_grid_offsets as spawn_grid_offsets
from .ramp_hop import _ramp_candidate as _ramp_candidate
from .steer import _cross_tier_ok as _cross_tier_ok
from .steer import _finalize as _finalize
from .steer import _flatten_tier_plan as _flatten_tier_plan
from .steer import _landing_shift as _landing_shift
from .steer import _plan_wave_tiers as _plan_wave_tiers
from .steer import _ramp_neighbour_ok as _ramp_neighbour_ok
from .steer import _ramp_step_bounds as _ramp_step_bounds
from .steer import _ridge_end_distance as _ridge_end_distance
from .steer import _sample_turn as _sample_turn
from .steer import _SegSpec as _SegSpec
from .steer import _steer_into_course as _steer_into_course
from .steer import _TierPlan as _TierPlan
from .waves import _generate_waves as _generate_waves
