"""Tuning constants of the trajectory generator."""

from __future__ import annotations

from typing import Tuple

GAP_SLOPE_MARGIN: float = 0.18


GAP_REFERENCE_DROP: float = 96.0


DECK_MIN: int = 6


DECK_MAX: int = 8


#: The first hop off the start platform is a short straight warm-up: a zero
#: turn, a non-climbing drop and a gap between ``DEFAULT_FIRST_GAP_MIN`` and
#: ``first_gap_max``.  The minimum keeps the start slab visually separate from
#: platform 1 (no merged balconies); the regular gap rule still caps the upper
#: bound: ``min(first_gap_max, max_gap_for(drop, gap[1]))``.  For every preset
#: drop range that upper bound is at least 96, well above the 48 floor.
DEFAULT_FIRST_GAP_MIN: float = 48.0
DEFAULT_FIRST_GAP_MAX: float = 96.0


#: Surf-ramp neighbour edge clearance (Stage 3.3): the vertical/edge air the
#: rider needs between the wedge and either neighbouring slab so the ramp never
#: gets pinched under a slab overhang.  The landing slab is an axis-aligned
#: square much wider than the hop, so its near *corner* is what must clear the
#: wedge; 96 u is geometrically unreachable with the preset drop ranges (see
#: :func:`_ramp_landing_threshold`), 48 u is the largest round value that keeps
#: the required drop inside ``drop[1]`` for every preset.
RAMP_EDGE_CLEARANCE: float = 48.0


#: Tier-wave defaults (Stage 3.2a). ``wave_len`` defaults to off (``None``) so
#: existing callers keep the single descending chain; pass ``DEFAULT_WAVE_LEN``
#: (or any range inside 3..5) to enable waves.
DEFAULT_WAVE_LEN: Tuple[int, int] = (3, 5)


ASCENT_KINDS: Tuple[str, ...] = ("push", "ramp")


CLEARANCE_Z_MIN: float = 256.0


CLEARANCE_Z_MAX: float = 320.0


DEFAULT_CLEARANCE_Z: float = 272.0


DEFAULT_ASCENT_HEIGHT: float = 512.0


DEFAULT_ASCENT_OFFSET: float = 128.0  # kept for parameter compatibility; vertical push ignores it


DEFAULT_ASCENT_RAMP_RISE: float = 384.0


ASCENT_RAMP_MIN_RISE: float = 256.0


#: Maximum rise of one stepped-ramp ascent hop.  A step must stay well under
#: the ~57 u jump apex so the validator's ballistic rule holds, so the number of
#: steps is ``ceil(ascent_ramp_rise / ASCENT_RAMP_STEP_RISE_MAX)`` capped at
#: ``ASCENT_RAMP_STEPS_MAX`` (a rise above ``ASCENT_RAMP_STEPS_MAX *
#: ASCENT_RAMP_STEP_RISE_MAX`` would exceed the per-step rise).
ASCENT_RAMP_STEP_RISE_MAX: float = 48.0


ASCENT_RAMP_STEPS_MAX: int = 16


#: Vertical push shaft (Stage 3.2a fix).  The shaft is centred over the entry
#: platform and the receiver is *never* placed above it: a straight-up launch
#: would smash into the slab underside.  The receiver is shifted forward along
#: the departure heading so its nearest edge keeps ``PUSH_EXIT_GAP`` from the
#: shaft footprint in XY, and the prism above the shaft up to
#: ``PUSH_EXIT_CLEARANCE_Z`` above the receiver top stays free of every solid.
#:
#: The numbers behind ``PUSH_EXIT_GAP = 192`` (CS2 gravity 800, ascent 512 u,
#: apex clearance 64 -> vz 960 u/s, flight 1.6 s, emitted speed 869 u/s): a
#: probe scan of the shaft-to-receiver gap G = 16..1024 step 16 over ascent
#: heights H = 256..768 shows the 256 x 256 receiver only clears its near edge
#: from G >= 160 (the tightest height, H = 768) with the 64 u apex arc and stays
#: clear up to the scan bound.  192 is the smallest multiple of 16 that keeps a
#: 32 u margin over that floor.
PUSH_EXIT_GAP: float = 192.0


#: Gap increment (u) tried when ``PUSH_EXIT_GAP`` is too tight for the receiver.
PUSH_GAP_STEP: float = 16.0


#: Minimum XY footprint (u) of a push receiver.  A wider base landing keeps its
#: own size: the effective receiver is the per-axis max of the two.
PUSH_RECEIVER_SIZE: float = 256.0


#: Legacy knob of the old centred-above receiver (shaft inset into the
#: receiver).  Retained only because ``bhop_gen.layouts`` imports it; the
#: generator no longer insets anything.
ASCENT_RECEIVER_MARGIN: float = 32.0


ASCENT_SHAFT_SIZE: float = 96.0


ASCENT_SHAFT_MIN_SIZE: float = 64.0


TURN_EPS: float = 1e-6


#: Distance ahead (u) used by the course steering to test whether a hop leaves
#: ``+-TrajectoryParams.course_soft_limit``.
COURSE_LOOKAHEAD: float = 1000.0


CLEARANCE_Z_EPS: float = 1e-6


#: Rest checkpoint platform minimum XY footprint (Stage 3.2b).  A checkpoint
#: landing is enlarged to at least this size, never shrunk: the final size is
#: the per-axis max of the base/landing size and this pair.
CHECKPOINT_SIZE: Tuple[float, float] = (256.0, 256.0)


#: Finish platform minimum XY footprint (Stage 3.3).  The last platform of the
#: chain is enlarged to at least this size so the centred finish
#: ``trigger_teleport`` volume fits with a margin, exactly like a checkpoint.
FINISH_SIZE: Tuple[float, float] = (256.0, 256.0)


#: Multiplayer spawn grid on platform 0: points are ``SPAWN_SPACING`` apart in
#: rows of at most ``SPAWN_COLUMNS``; the platform keeps ``SPAWN_MARGIN`` on
#: every side (enlarged before candidate placement so clearance stays valid).
SPAWN_SPACING: float = 80.0


SPAWN_MARGIN: float = 64.0


SPAWN_COLUMNS: int = 3
