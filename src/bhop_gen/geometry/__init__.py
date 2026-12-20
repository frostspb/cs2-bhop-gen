"""Geometry primitives, surf ramps, and mirrored ramp-pair helpers.

The submodules own the pieces; the package re-exports their top-level names
so ``bhop_gen.geometry.<name>`` stays a single import path.
"""

from __future__ import annotations

from .chute import CHUTE_CURB_HEIGHT as CHUTE_CURB_HEIGHT
from .chute import CHUTE_CURB_WIDTH as CHUTE_CURB_WIDTH
from .chute import CHUTE_ENTRY_GAP as CHUTE_ENTRY_GAP
from .chute import CHUTE_ENTRY_LIP as CHUTE_ENTRY_LIP
from .chute import CHUTE_WIDTH as CHUTE_WIDTH
from .chute import Chute as Chute
from .chute import build_chute as build_chute
from .ramp_pair import BOOST as BOOST
from .ramp_pair import PAIR_CROSS_DROP as PAIR_CROSS_DROP
from .ramp_pair import PAIR_CROSS_GAP as PAIR_CROSS_GAP
from .ramp_pair import PAIR_EXIT_BOOST as PAIR_EXIT_BOOST
from .ramp_pair import PAIR_EXIT_CLEARANCE as PAIR_EXIT_CLEARANCE
from .ramp_pair import PAIR_LATERAL_SHIFT as PAIR_LATERAL_SHIFT
from .ramp_pair import PAIR_LATERAL_SPEED_MAX as PAIR_LATERAL_SPEED_MAX
from .ramp_pair import PAIR_MIN_MAP_COUNT as PAIR_MIN_MAP_COUNT
from .ramp_pair import PAIR_PROB as PAIR_PROB
from .ramp_pair import PAIR_RIDGE_GAP as PAIR_RIDGE_GAP
from .ramp_pair import Aabb as Aabb
from .ramp_pair import Crossover as Crossover
from .ramp_pair import RampPair as RampPair
from .ramp_pair import SurfRamp as SurfRamp
from .ramp_pair import Vec2 as Vec2
from .ramp_pair import Vec3 as Vec3
from .ramp_pair import _ridge_top_end as _ridge_top_end
from .ramp_pair import _right_of as _right_of
from .ramp_pair import _unit_travel as _unit_travel
from .ramp_pair import build_ramp_pair as build_ramp_pair
from .ramp_pair import dataclass as dataclass
from .ramp_pair import flight_time as flight_time
from .ramp_pair import hypot as hypot
from .ramp_pair import pair_wedge_length as pair_wedge_length
from .ramp_pair import radians as radians
from .ramp_pair import tan as tan
