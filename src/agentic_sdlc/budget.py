"""Per-run cost controller.

Tracks cumulative USD spend across LLM calls. Warns once when crossing the
soft threshold and hard-stops the pipeline at the configured cap.
"""
from __future__ import annotations

from dataclasses import dataclass


class BudgetExceeded(RuntimeError):
    """Raised when cumulative spend reaches the hard cap."""


@dataclass
class BudgetController:
    max_usd: float
    warn_usd: float = 0.0
    spent_usd: float = 0.0
    _warned: bool = False

    def add(self, amount_usd: float) -> None:
        """Record spend already incurred. Does not raise (the money is gone)."""
        self.spent_usd += max(0.0, amount_usd)

    @property
    def remaining(self) -> float:
        return self.max_usd - self.spent_usd

    def should_warn(self) -> bool:
        """True exactly once, the first time spend crosses the warn threshold."""
        if self.warn_usd and not self._warned and self.spent_usd >= self.warn_usd:
            self._warned = True
            return True
        return False

    def is_exhausted(self) -> bool:
        return self.spent_usd >= self.max_usd

    def check(self) -> None:
        """Call before incurring new spend. Raises if the cap is already reached."""
        if self.is_exhausted():
            raise BudgetExceeded(
                f"Budget exhausted: ${self.spent_usd:.2f} >= ${self.max_usd:.2f}"
            )
