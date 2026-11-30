"""Synthetic CRM records for the connector contract tests, in the documented HubSpot / Salesforce response shapes.
Hand-built from the v3 synthetic world; NOT captured from a live portal. Golden examples of single responses are in
evals/fixtures/*.json and are checked by tests/test_core.py."""
from __future__ import annotations

import random
from datetime import timedelta

from sofl.util import parse_dt

HS_STATUSES = ["COMPLETED"] * 6 + ["NOT_STARTED", "DEFERRED", "IN_PROGRESS", "WAITING"]
SF_STATUSES = ["Completed"] * 6 + ["Not Started", "Deferred", "In Progress", "Waiting on someone else"]
NOTES = ["", "", "", "Left a voicemail, no callback", "Demo booked for Thursday", "Asked to reconnect in Q1", "Wrong person, she handles HR"]


def build(flavour: str, n_tasks=900, n_companies=60, seed=3, start="2026-10-01T00:00:00Z", days=58, odd_status=2, missing_company=2):
    rng = random.Random(seed)
    t0 = parse_dt(start)
    companies = []
    for i in range(1, n_companies + 1):
        cid = str(9000000 + i) if flavour == "hubspot" else f"001Sy{i:010d}AAA"
        emp = rng.choice(["45", "1,250", "5000+", "201-500", "", "18000", "120"])
        companies.append({"id": cid, "domain": f"synco{i}.example" if i % 10 else f"https://www.synco{i}.example/", "employees": emp,
                          "lastmodified": t0 + timedelta(minutes=rng.randint(0, days * 1440))})
    companies.append({"id": "9999999" if flavour == "hubspot" else "001SyUNKNOWN0000AAA", "domain": "not-a-customer.example", "employees": "50",
                      "lastmodified": t0 + timedelta(days=3)})
    tasks = []
    statuses = HS_STATUSES if flavour == "hubspot" else SF_STATUSES
    for i in range(1, n_tasks + 1):
        c = rng.choice(companies[:-1])
        ts = t0 + timedelta(minutes=rng.randint(0, days * 1440))
        st = rng.choice(statuses)
        tasks.append({"id": (str(70000000 + i) if flavour == "hubspot" else f"00TSy{i:010d}AAA"), "status": st, "ts": ts,
                      "lastmodified": ts + timedelta(minutes=rng.randint(1, 600)), "owner_id": f"own-{rng.randint(1, 8)}",
                      "text": rng.choice(NOTES) if st != statuses[0] else "", "action_id": f"a-{rng.randint(1, 5000):06d}", "account_id": c["id"]})
    for k in range(odd_status):
        tasks[k * 7]["status"] = "Done-ish" if k % 2 else "completed"          # not in the documented picklist: must be held
    for k in range(missing_company):
        tasks[k * 11 + 3]["account_id"] = ""
    # identical lastmodified on a slice boundary to exercise de-duplication of inclusive BETWEEN slices
    tasks[5]["lastmodified"] = t0 + timedelta(days=7)
    return tasks, companies
