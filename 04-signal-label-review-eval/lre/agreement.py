"""Chance-corrected agreement between two raters (Cohen's kappa) with a bootstrap interval. Standard library only.

kappa = (p_observed - p_expected) / (1 - p_expected), where p_expected comes from each rater's own code frequencies.
"""
from __future__ import annotations

import random
from collections import Counter


def cohen_kappa(a: list[str], b: list[str]) -> float:
    n = len(a)
    if n == 0:
        return float("nan")
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def kappa_ci(a, b, resamples=1000, seed=11):
    rng = random.Random(seed)
    n = len(a)
    vals = []
    for _ in range(resamples):
        idx = [rng.randrange(n) for _ in range(n)]
        vals.append(cohen_kappa([a[i] for i in idx], [b[i] for i in idx]))
    vals.sort()
    return vals[int(0.025 * resamples)], vals[int(0.975 * resamples) - 1]


def confusion(a, b) -> dict:
    c = Counter(zip(a, b))
    return {f"{x}|{y}": n for (x, y), n in sorted(c.items()) if x != y}
