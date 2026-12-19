"""Spec constants of the reachability validator."""

from __future__ import annotations

_EPS: float = 1e-6


#: Rule 4 layout clearance specs (Stage 3.3b validation).
TELEPORT_TOP_CLEARANCE_MIN: float = 160.0


PUSH_EXIT_CLEARANCE_Z: float = 96.0


PUSH_EXIT_GAP_MAX: float = 256.0


DESTINATION_HEIGHT_MIN: float = 16.0


DESTINATION_HEIGHT_MAX: float = 32.0


WORLD_SAFE_LIMIT: float = 16000.0


#: Samples along a segment's XY line for the catcher (fall trigger) rule.
CATCHER_SAMPLES: int = 16
