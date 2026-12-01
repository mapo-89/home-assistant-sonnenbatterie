"""Accumulate energy from signed AC power in watt-hours."""

from dataclasses import dataclass
from math import isfinite


def number(value: object) -> float | None:
    """Parse a finite measurement while preserving missing values."""
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if isfinite(result) else None


@dataclass
class EnergyTotals:
    """Keep monotonic totals and skip periods with missing telemetry."""

    charged_wh: float = 0.0
    discharged_wh: float = 0.0
    previous: tuple[float, float] | None = None

    def sample(self, watts: float | None, at: float, max_gap: float) -> None:
        """Integrate the last known power up to the next valid measurement."""
        if watts is None:
            self.previous = None
            return
        if self.previous is not None:
            previous_at, previous_watts = self.previous
            elapsed = at - previous_at
            if 0 < elapsed <= max_gap:
                energy = previous_watts * elapsed / 3600
                self.charged_wh += max(0, -energy)
                self.discharged_wh += max(0, energy)
        self.previous = (at, watts)

    def as_dict(self) -> dict[str, float]:
        """Serialize cumulative values. A previous sample is never restored."""
        return {"charged_wh": self.charged_wh, "discharged_wh": self.discharged_wh}
