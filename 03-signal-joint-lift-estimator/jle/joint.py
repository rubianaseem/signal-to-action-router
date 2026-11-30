"""Joint (multivariable) lift: one inverse-propensity-weighted, ridge-penalised logistic regression over all signal types,
with ICP tier and segment as controls. Pure Python, deterministic, no numpy.

Why: slice 2 measured each signal on its own (rate with it minus rate without it). When signals travel together, a
signal that does nothing borrows credit from the strong signal it usually arrives with. A joint model estimates each
signal's effect holding the others fixed.

Feature for signal s: min(units, cap_s / weight_s) from rules.v2, i.e. the same saturation the scoring formula applies.
Rows: eligible (no exclusion) and worked (arms routed and explore), weight 1 / p_worked normalised to mean 1.
Intervals: robust (sandwich) standard errors around the penalised fit. They are approximate; with collinear signals
they widen, which is the point: a weight only moves when its interval says the old weight is wrong.
Diagnostics: variance inflation factor per signal (weighted), reported next to every estimate.
"""
from __future__ import annotations

import math


def _solve(a, b):
    """Gaussian elimination with partial pivoting. a: n x n list, b: n list. Returns x."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-12:
            raise ValueError("singular matrix")
        m[c], m[p] = m[p], m[c]
        piv = m[c][c]
        for r in range(c + 1, n):
            f = m[r][c] / piv
            if f:
                mr, mc = m[r], m[c]
                for k in range(c, n + 1):
                    mr[k] -= f * mc[k]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][k] * x[k] for k in range(r + 1, n))) / m[r][r]
    return x


def _inverse(a):
    n = len(a)
    cols = [_solve(a, [1.0 if i == j else 0.0 for i in range(n)]) for j in range(n)]
    return [[cols[j][i] for j in range(n)] for i in range(n)]


def design(rows, rules, segments=("MID", "ENT", "UNKNOWN"), icps=("B", "C")):
    sig_names = list(rules["signals"])
    caps = {t: (s["cap"] / s["weight"]) if s["weight"] else 1.0 for t, s in rules["signals"].items()}
    names = ["intercept"] + sig_names + [f"icp_{i}" for i in icps] + [f"seg_{s}" for s in segments]
    X = []
    for r in rows:
        x = [1.0] + [min(r["signals"].get(t, 0.0), caps[t]) if r["signals"].get(t, 0.0) > 0 else 0.0 for t in sig_names]
        x += [1.0 if r.get("icp") == i else 0.0 for i in icps]
        x += [1.0 if r.get("segment") == s else 0.0 for s in segments]
        X.append(x)
    return names, X


def fit(rows, rules, lam=1.0, max_iter=25, tol=1e-8, z=1.96, change_z=1.28):
    """Return dict with per-signal beta, se, intervals, vif, n_rows_with, plus fit metadata."""
    use = [r for r in rows if not r["excluded_reason"] and r["arm"] in ("routed", "explore")]
    names, X = design(use, rules)
    keep = [j for j in range(len(names)) if j == 0 or any(x[j] for x in X)]   # drop all-zero columns (e.g. no UNKNOWN rows)
    names = [names[j] for j in keep]
    X = [[x[j] for j in keep] for x in X]
    y = [r["y"] for r in use]
    w_raw = [1.0 / r["p_worked"] for r in use]
    mw = sum(w_raw) / len(w_raw)
    w = [v / mw for v in w_raw]
    p = len(names)
    pen = [0.0] + [lam] * (p - 1)
    beta = [0.0] * p
    for it in range(max_iter):
        H = [[pen[i] if i == j else 0.0 for j in range(p)] for i in range(p)]
        g = [-pen[i] * beta[i] for i in range(p)]
        for x, yi, wi in zip(X, y, w):
            eta = sum(b * v for b, v in zip(beta, x))
            mu = 1 / (1 + math.exp(-max(-30, min(30, eta))))
            s = wi * mu * (1 - mu)
            nz = [(i, v) for i, v in enumerate(x) if v]
            for i, vi in nz:
                g[i] += wi * (yi - mu) * vi
                Hi = H[i]
                for j, vj in nz:
                    Hi[j] += s * vi * vj
        step = _solve(H, g)
        beta = [b + d for b, d in zip(beta, step)]
        if max(abs(d) for d in step) < tol:
            break
    Hinv = _inverse(H)
    meat = [[0.0] * p for _ in range(p)]
    for x, yi, wi in zip(X, y, w):
        eta = sum(b * v for b, v in zip(beta, x))
        mu = 1 / (1 + math.exp(-max(-30, min(30, eta))))
        sc = wi * (yi - mu)
        nz = [(i, v) for i, v in enumerate(x) if v]
        for i, vi in nz:
            for j, vj in nz:
                meat[i][j] += sc * sc * vi * vj
    tmp = [[sum(Hinv[i][k] * meat[k][j] for k in range(p)) for j in range(p)] for i in range(p)]
    cov = [[sum(tmp[i][k] * Hinv[k][j] for k in range(p)) for j in range(p)] for i in range(p)]
    vif = _vif(X, w, names)
    est = []
    for t in rules["signals"]:
        if t not in names:
            est.append({"signal": t, "beta": None, "sufficient": False, "n_rows_with": 0})
            continue
        j = names.index(t)
        se = math.sqrt(max(cov[j][j], 0.0))
        n_with = sum(1 for x in X if x[j] > 0)
        est.append({"signal": t, "beta": round(beta[j], 4), "se": round(se, 4), "lo": round(beta[j] - z * se, 4), "hi": round(beta[j] + z * se, 4),
                    "lo_change": round(beta[j] - change_z * se, 4), "hi_change": round(beta[j] + change_z * se, 4),
                    "vif": vif.get(t), "n_rows_with": n_with})
    controls = {n: round(beta[names.index(n)], 4) for n in names if n == "intercept" or n.startswith(("icp_", "seg_"))}
    return {"estimates": est, "controls": controls, "n_rows": len(use), "lambda": lam, "iterations": it + 1}


def _vif(X, w, names):
    """Weighted VIF for signal columns: diagonal of the inverse correlation matrix of the non-intercept columns."""
    cols = [j for j, n in enumerate(names) if n != "intercept"]
    sw = sum(w)
    mean = {j: sum(wi * x[j] for x, wi in zip(X, w)) / sw for j in cols}
    sd = {j: math.sqrt(sum(wi * (x[j] - mean[j]) ** 2 for x, wi in zip(X, w)) / sw) for j in cols}
    cols = [j for j in cols if sd[j] > 0]
    C = [[sum(wi * (x[a] - mean[a]) * (x[b] - mean[b]) for x, wi in zip(X, w)) / sw / (sd[a] * sd[b]) for b in cols] for a in cols]
    try:
        Ci = _inverse(C)
    except ValueError:
        return {}
    return {names[j]: round(Ci[i][i], 2) for i, j in enumerate(cols)}


def predict_logloss(fit_res, rows, rules):
    """Weighted log-loss of a fitted model on rows (used only to choose lambda on a dev cut inside train)."""
    est = {e["signal"]: e["beta"] for e in fit_res["estimates"] if e["beta"] is not None}
    ctrl = fit_res["controls"]
    caps = {t: (s["cap"] / s["weight"]) if s["weight"] else 1.0 for t, s in rules["signals"].items()}
    use = [r for r in rows if not r["excluded_reason"] and r["arm"] in ("routed", "explore")]
    tot, sw = 0.0, 0.0
    for r in use:
        eta = ctrl.get("intercept", 0.0) + ctrl.get(f"icp_{r.get('icp')}", 0.0) + ctrl.get(f"seg_{r.get('segment')}", 0.0)
        eta += sum(est.get(t, 0.0) * min(u, caps[t]) for t, u in r["signals"].items() if u > 0 and t in caps)
        mu = min(1 - 1e-9, max(1e-9, 1 / (1 + math.exp(-eta))))
        wi = 1.0 / r["p_worked"]
        tot += -wi * (r["y"] * math.log(mu) + (1 - r["y"]) * math.log(1 - mu))
        sw += wi
    return tot / sw if sw else float("nan")
