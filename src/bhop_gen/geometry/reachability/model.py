"""Validator output: ``Violation`` and ``ReachabilityReport``."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Tuple

# --- report -----------------------------------------------------------------


@dataclass(frozen=True)
class Violation:
    """One reachability finding.

    ``segment_index`` is the offending segment (or source platform for a secret)
    and ``None`` for route-level findings; ``data`` carries the numbers behind
    the message for the diagnostic table.
    """

    code: str
    segment_index: int | None
    message: str
    data: Dict[str, object] = field(default_factory=dict)
    severity: str = "error"


@dataclass(frozen=True)
class ReachabilityReport:
    """All findings of one :func:`check_trajectory` run."""

    violations: Tuple[Violation, ...] = ()

    @property
    def ok(self) -> bool:
        """True when the trajectory has no violation at all."""
        return not self.violations

    @property
    def errors(self) -> Tuple[Violation, ...]:
        """Findings that break the route and must block a compile."""
        return tuple(violation for violation in self.violations if violation.severity == "error")

    @property
    def warnings(self) -> Tuple[Violation, ...]:
        """Advisory reachability-margin findings."""
        return tuple(violation for violation in self.violations if violation.severity != "error")

    @property
    def blocks_compile(self) -> bool:
        """True when at least one error was found."""
        return bool(self.errors)

    def lines(self) -> Tuple[str, ...]:
        """Compact one-line-per-violation summary (``reachability: OK`` when clean)."""
        if self.ok:
            return ("reachability: OK",)
        return tuple(
            f"reachability: {violation.severity} [{violation.code}] {violation.message}"
            for violation in self.violations
        )
