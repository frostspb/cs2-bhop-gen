"""Automatic reachability validator for generated trajectories (Stage 3.3b).

Pure diagnostics: :func:`check_trajectory` reads a generated
:class:`~bhop_gen.geometry.trajectory.Trajectory` and never changes geometry.
It models the player as a point mass launched with ``sv_gravity`` 800 u/s^2 and
a 302 u/s vertical jump speed, sweeps the 32x32x72 player AABB along each hop's
parabola and walks the route graph built from hops, surf ramps, push ascents and
teleports.

Severity
--------
``"error"`` findings break the route: an unreachable finish, a teleport whose
destination is missing, a softlock, a hop above the jump apex and a flight
corridor blocked by a solid.  ``"warning"`` findings are reachability margins
(the 0.72 ballistic gap margin, the 24 u ramp landing margin and the 15% push
margin).  The generator now respects every margin, so a clean trajectory has no
finding at all; the CLI blocks on any violation (warnings included) and
:attr:`ReachabilityReport.ok` is ``False`` as soon as one exists.

Data the validator reads: ``trajectory.platforms`` (top ``center`` and AABB),
``segments`` (``gap`` / ``drop`` / ``is_ramp``), ``ramps``, ``ascents``,
``tiers``, ``checkpoints``, ``secrets``, ``finish_platform`` plus the
``layouts`` helpers ``teleport_volumes`` / ``finish_zone`` / ``secret_zones`` /
``architecture_boxes`` / ``push_trigger_spec`` for the emitted teleports, rooms
and support structures.
"""

from __future__ import annotations

from dataclasses import dataclass as dataclass
from dataclasses import field as field
from math import hypot as hypot
from math import sqrt as sqrt
from typing import Dict as Dict
from typing import List as List
from typing import Mapping as Mapping
from typing import Sequence as Sequence
from typing import Set as Set
from typing import Tuple as Tuple

from ..aabb import Aabb as Aabb
from ..aabb import Vec2 as Vec2
from ..aabb import Vec3 as Vec3
from ..aabb import overlap as overlap
from ..ballistics import CORRIDOR_SAMPLES as CORRIDOR_SAMPLES
from ..ballistics import FIRST_HOP_V_ENTRY as FIRST_HOP_V_ENTRY
from ..ballistics import JUMP_VZ as JUMP_VZ
from ..ballistics import PLAYER_SIZE as PLAYER_SIZE
from ..ballistics import PUSH_LANDING_EDGE_MARGIN as PUSH_LANDING_EDGE_MARGIN
from ..ballistics import PUSH_OVERSHOOT_MAX as PUSH_OVERSHOOT_MAX
from ..ballistics import PUSH_REACH_MARGIN as PUSH_REACH_MARGIN
from ..ballistics import RAMP_LANDING_MARGIN as RAMP_LANDING_MARGIN
from ..ballistics import REACH_MARGIN as REACH_MARGIN
from ..ballistics import SV_GRAVITY as SV_GRAVITY
from ..ballistics import V_ENTRY as V_ENTRY
from ..ballistics import apex_height as apex_height
from ..ballistics import edge_gap_2d as edge_gap_2d
from ..ballistics import flight_time as flight_time
from ..ballistics import push_arc_hit as push_arc_hit
from ..ballistics import reach_limit as reach_limit
from ..ballistics import v_entry_for as v_entry_for
from ..ramps import landing_point as landing_point
from ..trajectory import Difficulty as Difficulty
from ..trajectory import Trajectory as Trajectory
from ..trajectory import ray_exit as ray_exit
from ..trajectory import unit_direction as unit_direction

__all__ = [
    "CATCHER_SAMPLES",
    "FIRST_HOP_V_ENTRY",
    "JUMP_VZ",
    "PUSH_LANDING_EDGE_MARGIN",
    "PUSH_OVERSHOOT_MAX",
    "PUSH_REACH_MARGIN",
    "RAMP_LANDING_MARGIN",
    "REACH_MARGIN",
    "SV_GRAVITY",
    "V_ENTRY",
    "WORLD_SAFE_LIMIT",
    "apex_height",
    "flight_time",
    "reach_limit",
    "v_entry_for",
]


from .catcher import _base_top as _base_top
from .catcher import _check_catcher as _check_catcher
from .catcher import _finish_zone as _finish_zone
from .catcher import _safety_trigger as _safety_trigger
from .catcher import _secret_zones as _secret_zones
from .catcher import _teleport_volumes as _teleport_volumes
from .check import check_trajectory as check_trajectory
from .check_pairs import _check_ramp_pairs as _check_ramp_pairs
from .check_ramps import _check_ramp_landings as _check_ramp_landings
from .check_ramps import _edge_margin as _edge_margin
from .constants import _EPS as _EPS
from .constants import CATCHER_SAMPLES as CATCHER_SAMPLES
from .constants import DESTINATION_HEIGHT_MAX as DESTINATION_HEIGHT_MAX
from .constants import DESTINATION_HEIGHT_MIN as DESTINATION_HEIGHT_MIN
from .constants import PUSH_EXIT_CLEARANCE_Z as PUSH_EXIT_CLEARANCE_Z
from .constants import PUSH_EXIT_GAP_MAX as PUSH_EXIT_GAP_MAX
from .constants import TELEPORT_TOP_CLEARANCE_MIN as TELEPORT_TOP_CLEARANCE_MIN
from .constants import WORLD_SAFE_LIMIT as WORLD_SAFE_LIMIT
from .destinations import _check_destinations as _check_destinations
from .geom import _box_aabb as _box_aabb
from .geom import _box_top as _box_top
from .geom import _corridor_hit as _corridor_hit
from .geom import _corridor_points as _corridor_points
from .geom import _extra_obstacles as _extra_obstacles
from .geom import _owned_platforms as _owned_platforms
from .geom import _player_box as _player_box
from .geom import _push_segments as _push_segments
from .geom import _reachable as _reachable
from .geom import _support as _support
from .geom import _takeoff as _takeoff
from .geom import _volume_boxes as _volume_boxes
from .geom import _xy_overlap as _xy_overlap
from .model import ReachabilityReport as ReachabilityReport
from .model import Violation as Violation
from .rules import _check_push_exit as _check_push_exit
from .rules import _check_room_perimeter as _check_room_perimeter
from .rules_teleport import _check_teleport_layout as _check_teleport_layout
from .rules_teleport import _check_teleport_slab_heights as _check_teleport_slab_heights
from .rules_teleport import _check_teleport_tier_isolation as _check_teleport_tier_isolation
from .rules_teleport import _check_teleport_under_platforms as _check_teleport_under_platforms
from .rules_teleport import _teleport_boxes_intersect as _teleport_boxes_intersect
from .rules_teleport import _teleport_slab_violation as _teleport_slab_violation
from .rules_teleport import _teleport_under_platform_violation as _teleport_under_platform_violation
from .rules_teleport import _teleport_valid_platforms as _teleport_valid_platforms
from .rules_teleport import _tier_volume_overlap_violation as _tier_volume_overlap_violation
