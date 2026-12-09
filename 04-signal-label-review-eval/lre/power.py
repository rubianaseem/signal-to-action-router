"""How many labelled notes does a real sample need? Paired comparison (McNemar), normal approximation.

n = (z_a * sqrt(p_disc) + z_b * sqrt(p_disc - d^2))^2 / d^2
where p_disc is the share of notes on which the two candidates differ in being wrong, and d is the difference in
wrong rates you want to detect. Inputs come from the dev split; the result is a planning estimate, not a guarantee.
"""
from __future__ import annotations

import math

Z = {0.05: 1.959964, 0.8: 0.841621, 0.9: 1.281552}


def mcnemar_n(p_disc: float, d: float, alpha: float = 0.05, power: float = 0.8) -> int | None:
    if d <= 0 or p_disc <= d * d:
        return None
    za, zb = Z[alpha], Z[power]
    return math.ceil((za * math.sqrt(p_disc) + zb * math.sqrt(p_disc - d * d)) ** 2 / (d * d))
