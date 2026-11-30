"""Synthetic world v3 for slice 3. EVERYTHING HERE IS SYNTHETIC AND AUTHOR-WRITTEN.

What is new compared with slice 2's world (signal-outcome-feedback-loop/evals/world.py):
  1. Signals co-occur. Each bundle is drawn mostly from one "journey" cluster (evaluation, product, content, crm), so a
     useless signal that rides along with a strong one looks good when you measure it on its own (marginal lift).
  2. Accounts have a segment (SMB, MID, ENT) that sets both the signal mix and the time from routing to opportunity.
     Enterprise opportunities often land after a 14-day window closes, so a single global window labels them as misses.
  3. Account employee counts are exported messily ("1,250", "5000+", "201-500", blank), so segment itself must be parsed.
The generator knows the truth (TRUE_BETA, true lag, eventual outcome) and writes it to a gold file. Results show whether
the machinery recovers a known structure. They are regression checks, not field evidence.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

from sofl.rules import qualifies, score

TRUE_BETA = {"pricing_page_visit": 0.2, "demo_page_visit": 1.2, "docs_visit": 0.0, "blog_visit": -0.1,
             "product_signup": 0.6, "product_usage_spike": 1.4, "seat_limit_reached": 1.6, "intent_topic_surge": 1.0,
             "webinar_attended": 0.1, "crm_meeting_booked": 1.4, "crm_email_reply": 0.2, "hiring_gtm_ops": 0.8,
             "evaluating_alternatives": 1.4, "budget_confirmed": 1.6}
FREQ = {"pricing_page_visit": 14, "demo_page_visit": 6, "docs_visit": 16, "blog_visit": 18, "product_signup": 8,
        "product_usage_spike": 7, "seat_limit_reached": 3, "intent_topic_surge": 10, "webinar_attended": 10,
        "crm_meeting_booked": 4, "crm_email_reply": 9, "hiring_gtm_ops": 5, "evaluating_alternatives": 4, "budget_confirmed": 3}
CLUSTERS = {
    "evaluation": ["pricing_page_visit", "demo_page_visit", "evaluating_alternatives", "intent_topic_surge", "budget_confirmed"],
    "product": ["product_signup", "product_usage_spike", "seat_limit_reached", "docs_visit", "pricing_page_visit"],
    "content": ["blog_visit", "webinar_attended", "docs_visit", "hiring_gtm_ops"],
    "crm": ["crm_email_reply", "crm_meeting_booked", "budget_confirmed", "pricing_page_visit"],
}
CLUSTER_MIX = {"SMB": {"product": 45, "content": 25, "evaluation": 15, "crm": 15},
               "MID": {"product": 25, "content": 25, "evaluation": 30, "crm": 20},
               "ENT": {"product": 10, "content": 20, "evaluation": 45, "crm": 25}}
P_IN_CLUSTER = 0.8
SEG_SHARE = {"SMB": 50, "MID": 33, "ENT": 17}
SEG_EFFECT = {"SMB": 0.0, "MID": -0.1, "ENT": 0.3}
LAG = {"SMB": (1, 5.0), "MID": (2, 12.0), "ENT": (5, 24.0)}   # (minimum days, mean of the exponential tail)
EVENTUAL_DAYS = 120          # gold horizon: an opportunity within 120 days of routing is the action's eventual outcome
B0, WORK_BOOST, ICP_EFFECT = -4.5, 0.6, {"A": 0.3, "B": 0.0, "C": -0.3}
START = datetime(2026, 3, 2, tzinfo=timezone.utc)
WEEKS = 30
AS_OF = datetime(2026, 11, 30, 23, 59, tzinfo=timezone.utc)
SPLIT_DATE = START + timedelta(weeks=20)                         # 2026-07-20
HOLIDAYS = [("2026-04-03", "2026-04-06"), ("2026-05-25", "2026-05-29"), ("2026-08-31", "2026-09-01")]
HOL_EXT = 7
REPS = [f"rep_{n}" for n in "amara farid dev lena omar sana tomas yuki".split()]


def sig(x):
    return 1 / (1 + math.exp(-x))


def in_holiday(ts: datetime) -> bool:
    d = ts.strftime("%Y-%m-%d")
    return any(a <= d <= b for a, b in HOLIDAYS)


def true_logit(signals: dict, icp: str, seg: str) -> float:
    return B0 + sum(TRUE_BETA[t] * min(u, 1.5) for t, u in signals.items()) + ICP_EFFECT[icp] + SEG_EFFECT[seg]


def messy_employees(rng, n: int) -> str:
    r = rng.random()
    if r < 0.04:
        return rng.choice(["", "n/a", "unknown"])
    if r < 0.12:
        return f"{n:,}"
    if r < 0.18:
        lo = [1, 11, 51, 201, 501, 1001, 5001, 10001]
        hi = [10, 50, 200, 500, 1000, 5000, 10000, None]
        for a, b in zip(lo, hi):
            if b is None or n <= b:
                return f"{a}-{b}" if b else f"{a}+"
    if r < 0.21 and n >= 5000:
        return "5000+"
    if r < 0.24:
        return f"approx {round(n, -1)}"
    return str(n)


def make_accounts(n=6000, seed=11):
    rng = random.Random(seed)
    out = {}
    for i in range(1, n + 1):
        aid = f"acc-{i:04d}"
        seg = rng.choices(list(SEG_SHARE), list(SEG_SHARE.values()))[0]
        emp = {"SMB": rng.randint(5, 199), "MID": rng.randint(200, 1999), "ENT": rng.randint(2000, 40000)}[seg]
        out[aid] = {"account_id": aid, "name": f"Synthetic Co {i}", "domain": f"synco{i}.example",
                    "aliases": [f"synco{i}-group.example"] if i % 9 == 0 else [],
                    "icp": rng.choices("ABC", [30, 45, 25])[0], "owner_id": rng.choice(REPS),
                    "segment": seg, "employees_true": emp, "employees": messy_employees(rng, emp)}
    return out


def bundle(rng, seg):
    k = rng.choices([1, 2, 3, 4], [20, 35, 28, 17])[0]
    cl = rng.choices(list(CLUSTER_MIX[seg]), list(CLUSTER_MIX[seg].values()))[0]
    out = {}
    for _ in range(k):
        pool = [t for t in (CLUSTERS[cl] if rng.random() < P_IN_CLUSTER else list(FREQ)) if t not in out]
        if not pool:
            pool = [t for t in FREQ if t not in out]
        t = rng.choices(pool, [FREQ[p] for p in pool])[0]
        out[t] = round(rng.uniform(0.4, 2.4), 2)
    return out


def generate(rules: dict, seed: int, weeks: int = WEEKS, per_week: int = 500, p_holdout: float = 0.08,
             p_explore: float = 0.06, accounts=None, id_prefix: str = "a", start=START, as_of=AS_OF):
    rng = random.Random(seed)
    accounts = accounts or make_accounts()
    ids = list(accounts)
    actions, acts, gold, unobserved, n = [], [], [], 0, 0
    last_opp: dict[str, datetime] = {}
    for w in range(weeks):
        wk0 = start + timedelta(days=7 * w)
        for aid in rng.sample(ids, per_week):
            acc = accounts[aid]
            seg = acc["segment"]
            sigs = bundle(rng, seg)
            t0 = wk0 + timedelta(days=rng.choices(range(7), [20, 20, 20, 20, 20, 2, 1])[0], hours=rng.randint(8, 17), minutes=rng.randint(0, 59))
            if qualifies(sigs, rules, acc["icp"]):
                arm, p_w = ("holdout" if rng.random() < p_holdout else "routed"), 1 - p_holdout
            elif rng.random() < p_explore:
                arm, p_w = "explore", p_explore
            else:
                unobserved += 1
                continue
            n += 1
            action_id = f"{id_prefix}-{n:06d}"
            crm_sig = "crm_meeting_booked" in sigs or "crm_email_reply" in sigs
            in_pipe = rng.random() < (0.30 if crm_sig else 0.03)
            if aid in last_opp and t0 - timedelta(days=60) <= last_opp[aid] < t0:
                in_pipe = True
            owner_changed = arm != "holdout" and rng.random() < 0.06
            hol = in_holiday(t0)
            z = true_logit(sigs, acc["icp"], seg)
            acted = arm in ("routed", "explore") and rng.random() < (0.55 if hol else 0.82)
            if acted:
                z += WORK_BOOST
            if owner_changed:
                z -= 0.7
            opp = rng.random() < (0.5 if in_pipe else sig(z))
            m, mean = LAG[seg]
            lag = m + int(rng.expovariate(1 / mean)) + (HOL_EXT if hol else 0)
            opp_ts = t0 + timedelta(days=lag, hours=rng.randint(0, 8)) if opp else None
            y_eventual = int(bool(opp and lag <= EVENTUAL_DAYS))   # simulator truth, known even if it lands after the export
            if opp_ts and opp_ts > as_of:
                opp_ts = None                          # not yet in the CRM export
            if opp_ts:
                last_opp[aid] = max(opp_ts, last_opp.get(aid, opp_ts))
            reason = "already_in_pipeline" if in_pipe else ("owner_changed" if owner_changed else "")
            gold.append({"action_id": action_id, "arm": arm, "segment": seg, "excluded_reason": reason,
                         "y_eventual": y_eventual, "lag_days": lag if opp else "",
                         "eventual_observable_in_export": int(as_of >= t0 + timedelta(days=EVENTUAL_DAYS)),
                         "acted": int(acted), "holiday": int(hol), "true_p": round(sig(true_logit(sigs, acc["icp"], seg)), 4)})
            actions.append({"action_id": action_id, "account_id": aid, "routed_at": t0, "rules_version": rules["version"],
                            "signals": sigs, "icp": acc["icp"], "owner_id": acc["owner_id"] if arm != "holdout" else "",
                            "arm": arm, "p_worked": p_w, "open_opp_at_route": in_pipe, "score": score(sigs, rules, acc["icp"])})
            owner = acc["owner_id"]

            def add(typ, ts, **kw):
                acts.append({"action_id": action_id, "account_id": aid, "type": typ, "ts": ts, "owner_id": owner, "status": "", "text": "", **kw})
            if in_pipe and rng.random() < 0.6:
                add("OPP_CREATED", t0 - timedelta(days=rng.randint(5, 50)), owner_id="", pre=True)
            if arm != "holdout":
                if acted:
                    add("TASK_COMPLETED", t0 + timedelta(hours=rng.randint(1, 100)), status=rng.choice(["done", "Done", "COMPLETED", "completed"]))
                elif rng.random() < 0.75:
                    add("TASK_CLOSED", t0 + timedelta(days=rng.randint(7, 14)), status=rng.choice(["ignored", "Expired", "skipped", "no action"]))
                if owner_changed:
                    add("OWNER_CHANGED", t0 + timedelta(days=rng.randint(1, 6)), text="owner reassigned")
            if opp_ts:
                add("OPP_CREATED", opp_ts)
    return {"actions": actions, "activities": acts, "gold": gold, "unobserved": unobserved, "accounts": accounts}
