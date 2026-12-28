"""How far to trust a rate that comes from a small sample."""

import math

# For a 95% interval.
Z = 1.96


def wilson_interval(passed: float, total: int) -> tuple[float, float]:
    """The range the true rate likely falls in, given this sample."""
    rate = passed / total
    middle = (rate + Z**2 / (2 * total)) / (1 + Z**2 / total)
    spread = Z * math.sqrt(rate * (1 - rate) / total + Z**2 / (4 * total**2))
    spread /= 1 + Z**2 / total
    return max(middle - spread, 0.0), min(middle + spread, 1.0)
