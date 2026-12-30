"""Read-only connector CONTRACT for HubSpot tasks/companies and Salesforce Task/Account, tested against a local fixture
server. No network, no credentials, no real portal. Everything here runs against evals/fixtures and a simulated clock.

Why a contract and not just "GET only": HubSpot's CRM search is a POST (/crm/v3/objects/{object}/search), so a verb
check alone would either block search or allow writes. The connector holds an allowlist of (method, path) pairs and
refuses anything else before a request is built.

Implemented and tested locally (failure suite + unit tests):
  - allowlist: HubSpot search POST and batch association read POST; Salesforce GET /query and /query/<locator>. Anything
    else (PATCH, DELETE, POST to an object, composite) raises ReadOnlyViolation; the fixture server counts writes (must stay 0).
  - documented limits, cited in docs/DATA_CONTRACTS.md: HubSpot search pages of up to 200, about 5 requests per second
    per account, and a 10,000-result cap per query (paging beyond it returns 400). The connector slices the time range on
    hs_lastmodifieddate and halves a slice whose total exceeds the cap; BETWEEN is inclusive, so records on a boundary
    are de-duplicated by id. Salesforce pages follow nextRecordsUrl until done is true.
  - client-side throttle (token bucket), 429 with Retry-After honoured and capped, 5xx with exponential backoff, a retry budget.
  - checkpoint after every page (atomic), resume after a crash with no duplicate and no missing records.
  - freshness: a source whose newest lastmodified is older than max_staleness_hours fails closed; records modified after
    the run's high-water mark are deferred to the next run, so a page read twice cannot hold two versions.
  - mapping to slice 2's activity contract with fail-closed status mapping: an unknown task status is dead-lettered, never
    guessed. Missing required fields are dead-lettered with a reason.
NOT implemented: OAuth, real endpoints, field-level security, webhooks, HubSpot export jobs, Salesforce Bulk API.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sofl.identity import norm_host
from sofl.util import iso, parse_dt, write_json

ALLOW = [
    ("POST", re.compile(r"^/crm/v3/objects/(tasks|companies)/search$")),
    ("POST", re.compile(r"^/crm/v4/associations/tasks/companies/batch/read$")),
    ("GET", re.compile(r"^/services/data/v\d+\.\d+/query$")),
    ("GET", re.compile(r"^/services/data/v\d+\.\d+/query/[A-Za-z0-9-]+$")),
]
HUBSPOT_STATUS = {"COMPLETED": "completed", "NOT_STARTED": "not started", "IN_PROGRESS": "", "WAITING": "", "DEFERRED": "skipped"}
SALESFORCE_STATUS = {"Completed": "completed", "Not Started": "not started", "In Progress": "", "Waiting on someone else": "", "Deferred": "skipped"}
SEARCH_CAP = 10000


class ReadOnlyViolation(Exception):
    pass


class RateLimited(Exception):
    def __init__(self, retry_after):
        super().__init__("429")
        self.retry_after = retry_after


class ServerError(Exception):
    pass


class BadRequest(Exception):
    pass


class SyncFailed(Exception):
    pass


class StaleSource(Exception):
    pass


def check_allowed(method: str, path: str) -> None:
    if not any(m == method and rx.match(path) for m, rx in ALLOW):
        raise ReadOnlyViolation(f"{method} {path} is not on the read-only allowlist")


class SimClock:
    def __init__(self, start: datetime):
        self.now = start
        self.slept = 0.0

    def sleep(self, s: float):
        self.slept += s
        self.now += timedelta(seconds=s)


class FixtureServer:
    """Serves synthetic records in the documented HubSpot / Salesforce response shapes. Faults injected by call number."""

    def __init__(self, tasks: list[dict], flavour: str, companies: list[dict] | None = None, cap: int = SEARCH_CAP, page_size: int = 200, rate_limit_calls=(), error_calls=(),
                 retry_after: str = "2", rps: float = 5.0, clock: SimClock | None = None, modify_at_call: int | None = None):
        self.tasks = sorted(tasks, key=lambda t: (t["lastmodified"], t["id"]))
        self.companies = sorted(companies or [], key=lambda c: (c["lastmodified"], c["id"]))
        self.flavour, self.cap, self.page_size = flavour, cap, page_size
        self.rate_limit_calls, self.error_calls, self.retry_after = set(rate_limit_calls), set(error_calls), retry_after
        self.rps, self.clock, self.modify_at_call = rps, clock, modify_at_call
        self.calls, self.writes_received, self.over_rate = 0, 0, 0
        self._last_call_at = []
        self.locators = {}

    def handle(self, method: str, path: str, body: dict | None = None, query: dict | None = None):
        if method not in ("GET", "POST") or ("/sobjects/" in path) or path.endswith("/batch/update") or path.endswith("/batch/create"):
            self.writes_received += 1
        self.calls += 1
        if self.clock:
            t = self.clock.now
            self._last_call_at = [x for x in self._last_call_at if (t - x).total_seconds() < 1.0] + [t]
            if len(self._last_call_at) > self.rps:
                self.over_rate += 1
        if self.modify_at_call and self.calls == self.modify_at_call and self.tasks:
            self.tasks[0] = dict(self.tasks[0], lastmodified=self.clock.now)      # a rep edits a task mid-sync: it leaves the
            self.tasks.sort(key=lambda t: (t["lastmodified"], t["id"]))            # sorted range, so later offsets shift by one
        if self.calls in self.rate_limit_calls:
            raise RateLimited(self.retry_after)
        if self.calls in self.error_calls:
            raise ServerError("503")
        if self.flavour == "hubspot":
            if path.endswith("/batch/read"):
                by_id = {t["id"]: t for t in self.tasks}
                return {"status": "COMPLETE", "results": [{"from": {"id": i["id"]}, "to": [{"toObjectId": by_id[i["id"]]["account_id"],
                        "associationTypes": [{"category": "HUBSPOT_DEFINED", "typeId": 192}]}]} for i in body["inputs"] if i["id"] in by_id and by_id[i["id"]]["account_id"]]}
            return self._hubspot(body or {}, "companies" if "/companies/" in path else "tasks")
        return self._salesforce(path, query or {})

    def _hubspot(self, body, obj):
        f = body["filterGroups"][0]["filters"][0]
        lo, hi = int(f["value"]), int(f["highValue"])
        hits = [t for t in (self.tasks if obj == "tasks" else self.companies) if lo <= _ms(t["lastmodified"]) <= hi]
        after = int(body.get("after") or 0)
        if after >= self.cap:
            raise BadRequest("paging beyond the search result cap")
        limit = min(int(body.get("limit", 10)), 200)
        chunk = hits[after:after + limit]
        out = {"total": len(hits), "results": [(_hs_obj if obj == "tasks" else _hs_company)(t) for t in chunk]}
        if after + limit < len(hits):
            out["paging"] = {"next": {"after": str(after + limit)}}
        return out

    def _salesforce(self, path, query):
        if path.endswith("/query"):
            since = parse_dt(re.search(r"LastModifiedDate >= (\S+)", query["q"]).group(1))
            until = parse_dt(re.search(r"LastModifiedDate <= (\S+)", query["q"]).group(1))
            pool = self.companies if " FROM Account " in query["q"] else self.tasks
            hits = [t for t in pool if since <= t["lastmodified"] <= until]
            loc = f"01g{len(self.locators):04d}"
            self.locators[loc] = hits
            start = 0
        else:
            loc, start = path.rsplit("/", 1)[1].rsplit("-", 1)
            hits, start = self.locators[loc], int(start)
        chunk = hits[start:start + self.page_size]
        done = start + self.page_size >= len(hits)
        out = {"totalSize": len(hits), "done": done, "records": [(_sf_obj if "account_id" in t else _sf_account)(t) for t in chunk]}
        if not done:
            out["nextRecordsUrl"] = f"/services/data/v62.0/query/{loc}-{start + self.page_size}"
        return out


def _ms(d: datetime) -> int:
    return int(d.timestamp() * 1000)


def _hs_obj(t):
    props = {"hs_object_id": t["id"], "hs_task_status": t["status"], "hs_timestamp": iso(t["ts"]), "hs_task_body": t["text"],
             "hs_lastmodifieddate": iso(t["lastmodified"]), "hubspot_owner_id": t["owner_id"], "signal_action_id": t["action_id"]}
    return {"id": t["id"], "properties": props, "createdAt": iso(t["ts"]), "updatedAt": iso(t["lastmodified"]), "archived": False}


def _hs_company(c):
    return {"id": c["id"], "properties": {"hs_object_id": c["id"], "domain": c["domain"], "numberofemployees": c["employees"],
            "hs_lastmodifieddate": iso(c["lastmodified"])}, "updatedAt": iso(c["lastmodified"]), "archived": False}


def _sf_account(c):
    return {"attributes": {"type": "Account", "url": f"/services/data/v62.0/sobjects/Account/{c['id']}"}, "Id": c["id"], "Website": c["domain"],
            "NumberOfEmployees": c["employees"], "LastModifiedDate": c["lastmodified"].strftime("%Y-%m-%dT%H:%M:%S.000+0000")}


def _sf_obj(t):
    return {"attributes": {"type": "Task", "url": f"/services/data/v62.0/sobjects/Task/{t['id']}"}, "Id": t["id"], "Status": t["status"],
            "ActivityDate": t["ts"].strftime("%Y-%m-%d"), "Description": t["text"], "AccountId": t["account_id"], "OwnerId": t["owner_id"],
            "LastModifiedDate": t["lastmodified"].strftime("%Y-%m-%dT%H:%M:%S.000+0000"), "Signal_Action_Id__c": t["action_id"]}


class Transport:
    """The only object that talks to the server. Enforces the allowlist, the throttle, retries and backoff."""

    def __init__(self, server: FixtureServer, clock: SimClock, rps=4.0, attempts=5, base_delay=1.0, max_retry_after=30.0, log=None):
        self.server, self.clock, self.rps, self.attempts = server, clock, rps, attempts
        self.base_delay, self.max_retry_after, self.log = base_delay, max_retry_after, log or (lambda r: None)
        self.sent = []

    def call(self, method, path, body=None, query=None):
        check_allowed(method, path)
        for attempt in range(1, self.attempts + 1):
            self._throttle()
            try:
                self.sent.append(self.clock.now)
                return self.server.handle(method, path, body=body, query=query)
            except RateLimited as exc:
                try:
                    wait = min(float(exc.retry_after), self.max_retry_after)
                except (TypeError, ValueError):
                    wait = self.base_delay * 2 ** (attempt - 1)
                self.log({"event": "rate_limited", "attempt": attempt, "wait_s": wait})
                self.clock.sleep(wait)
            except ServerError:
                wait = self.base_delay * 2 ** (attempt - 1)
                self.log({"event": "server_error", "attempt": attempt, "wait_s": wait})
                self.clock.sleep(wait)
        raise SyncFailed(f"retry budget exhausted for {method} {path}")

    def _throttle(self):
        recent = [t for t in self.sent if (self.clock.now - t).total_seconds() < 1.0]
        if len(recent) >= self.rps:
            self.clock.sleep(1.0 - (self.clock.now - recent[0]).total_seconds() + 0.001)


def _slices(start: datetime, end: datetime, days: int):
    cur = start
    while cur <= end:
        nxt = min(end, cur + timedelta(days=days) - timedelta(milliseconds=1))
        yield cur, nxt
        cur = nxt + timedelta(milliseconds=1)


def sync(transport: Transport, flavour: str, since: datetime, until: datetime, out_dir, slice_days=7, cap=SEARCH_CAP,
         crash_after_pages=0, max_staleness_hours=48, log=None, obj="tasks") -> dict:
    """Pull tasks (or companies) modified in [since, until] into out_dir/records.jsonl, one line per id. Resumable."""
    log = log or (lambda r: None)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ck_path, data_path = out_dir / "checkpoint.json", out_dir / "records.jsonl"
    ck = json.loads(ck_path.read_text()) if ck_path.exists() else {"queue": [[iso(a), iso(b)] for a, b in _slices(since, until, slice_days)],
                                                                   "cursor": None, "pages": 0, "deferred": 0, "high_water": iso(until)}
    seen = {}
    if data_path.exists():
        for line in data_path.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                seen[r["id"]] = r
    pages_this_run = 0
    hw = parse_dt(ck["high_water"])
    while ck["queue"]:
        a, b = (parse_dt(x) for x in ck["queue"][0])
        if flavour == "hubspot":
            props = (["hs_task_status", "hs_timestamp", "hs_task_body", "hs_lastmodifieddate", "hubspot_owner_id", "signal_action_id"]
                     if obj == "tasks" else ["domain", "numberofemployees", "hs_lastmodifieddate"])
            body = {"filterGroups": [{"filters": [{"propertyName": "hs_lastmodifieddate", "operator": "BETWEEN", "value": str(_ms(a)), "highValue": str(_ms(b))}]}],
                    "properties": props, "sorts": ["hs_lastmodifieddate"], "limit": 200, "after": ck["cursor"] or "0"}
            path = f"/crm/v3/objects/{obj}/search"
            if ck["cursor"] is None:
                head = transport.call("POST", path, body=dict(body, limit=1))
                if head["total"] > cap and (b - a) > timedelta(minutes=1):
                    mid = a + (b - a) / 2
                    ck["queue"][0:1] = [[iso(a), iso(mid)], [iso(mid + timedelta(milliseconds=1)), iso(b)]]
                    log({"event": "slice_split", "total": head["total"]})
                    write_json(ck_path, ck)
                    continue
                if head["total"] > cap:
                    raise SyncFailed("a one-minute slice still exceeds the search cap; use an export job")
                ck["slice_total"], ck["slice_restarts"] = head["total"], 0
            resp = transport.call("POST", path, body=body)
            items, nxt = resp["results"], (resp.get("paging") or {}).get("next", {}).get("after")
            if resp["total"] != ck.get("slice_total", resp["total"]):
                # offset paging over a set that changed: a record may have been skipped. Re-read the slice from the start.
                ck["slice_restarts"] = ck.get("slice_restarts", 0) + 1
                log({"event": "slice_changed_during_paging", "was": ck["slice_total"], "now": resp["total"]})
                if ck["slice_restarts"] > 2:
                    raise SyncFailed("slice kept changing while paging; retry later or use an export job")
                ck["cursor"], ck["slice_total"] = None, resp["total"]
                write_json(ck_path, ck)
                continue
            if obj == "tasks" and items:
                assoc = transport.call("POST", "/crm/v4/associations/tasks/companies/batch/read", body={"inputs": [{"id": i["id"]} for i in items]})
                amap = {x["from"]["id"]: str(x["to"][0]["toObjectId"]) for x in assoc.get("results", []) if x.get("to")}
                items = [dict(i, _company_id=amap.get(i["id"], "")) for i in items]
        else:
            if ck["cursor"] is None:
                fields = ("Id, Status, ActivityDate, Description, AccountId, OwnerId, LastModifiedDate, Signal_Action_Id__c FROM Task "
                          if obj == "tasks" else "Id, Website, NumberOfEmployees, LastModifiedDate FROM Account ")
                q = f"SELECT {fields}WHERE LastModifiedDate >= {iso(a)} AND LastModifiedDate <= {iso(b)} ORDER BY LastModifiedDate"
                resp = transport.call("GET", "/services/data/v62.0/query", query={"q": q})
            else:
                resp = transport.call("GET", ck["cursor"])
            items, nxt = resp["records"], (None if resp["done"] else resp["nextRecordsUrl"])
        for it in items:
            r = normalise_task(it, flavour) if obj == "tasks" else normalise_company(it, flavour)
            if r["lastmodified"] and parse_dt(r["lastmodified"]) > hw:
                ck["deferred"] += 1
                continue
            prev = seen.get(r["id"])
            if prev is None or (r["lastmodified"] or "") >= (prev["lastmodified"] or ""):
                seen[r["id"]] = r
        tmp = data_path.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(seen[k], sort_keys=True) + "\n" for k in sorted(seen)))
        tmp.replace(data_path)
        ck["cursor"] = nxt
        if nxt is None:
            ck["queue"].pop(0)
        ck["pages"] += 1
        write_json(ck_path, ck)
        pages_this_run += 1
        if crash_after_pages and pages_this_run >= crash_after_pages and ck["queue"]:
            raise KeyboardInterrupt("injected crash")
    newest = max((parse_dt(r["lastmodified"]) for r in seen.values() if r["lastmodified"]), default=None)
    if newest is None or (until - newest) > timedelta(hours=max_staleness_hours):
        raise StaleSource(f"newest record modified {iso(newest) if newest else 'never'}, more than {max_staleness_hours}h before {iso(until)}")
    result = {"records": len(seen), "pages": ck["pages"], "deferred_after_high_water": ck["deferred"]}
    write_json(out_dir / "DONE.json", result)
    return result


def normalise_task(it: dict, flavour: str) -> dict:
    if flavour == "hubspot":
        p = it.get("properties") or {}
        return {"id": str(it.get("id", "")), "status_raw": p.get("hs_task_status"), "ts": p.get("hs_timestamp"), "text": p.get("hs_task_body") or "",
                "lastmodified": p.get("hs_lastmodifieddate"), "owner_id": p.get("hubspot_owner_id") or "", "action_id": p.get("signal_action_id") or "",
                "company_id": it.get("_company_id", "")}
    lm = it.get("LastModifiedDate")
    if lm and re.fullmatch(r".*[+-]\d{4}", lm):
        lm = lm[:-2] + ":" + lm[-2:]
    return {"id": str(it.get("Id", "")), "status_raw": it.get("Status"), "ts": it.get("ActivityDate"), "text": it.get("Description") or "",
            "lastmodified": lm, "owner_id": it.get("OwnerId") or "", "action_id": it.get("Signal_Action_Id__c") or "", "company_id": it.get("AccountId") or ""}


def normalise_company(it: dict, flavour: str) -> dict:
    if flavour == "hubspot":
        p = it.get("properties") or {}
        return {"id": str(it.get("id", "")), "domain": p.get("domain") or "", "employees": p.get("numberofemployees") or "",
                "lastmodified": p.get("hs_lastmodifieddate")}
    lm = it.get("LastModifiedDate")
    if lm and re.fullmatch(r".*[+-]\d{4}", lm):
        lm = lm[:-2] + ":" + lm[-2:]
    emp = it.get("NumberOfEmployees")
    return {"id": str(it.get("Id", "")), "domain": it.get("Website") or "", "employees": "" if emp is None else str(emp), "lastmodified": lm}


def company_to_account(companies: list[dict], resolver) -> tuple[dict, list[dict]]:
    """CRM company id -> account_id via slice 2's resolver on the company domain. Unresolved companies are dead-lettered."""
    out, dead = {}, []
    for c in companies:
        acc, _ = resolver.lookup_host(norm_host(c["domain"])) if c["domain"] else (None, None)
        if acc:
            out[c["id"]] = acc
        else:
            dead.append({"id": c["id"], "reason": "company_domain_unresolved"})
    return out, dead


def to_activity_rows(records: list[dict], flavour: str, company_map: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Map synced tasks to slice 2's crm_activities contract. Unknown status -> dead letter (fail closed)."""
    table = HUBSPOT_STATUS if flavour == "hubspot" else SALESFORCE_STATUS
    rows, dead = [], []
    for r in records:
        if company_map is not None:
            r = dict(r, company_id=company_map.get(r["company_id"], ""))
        if not r["id"] or not r["ts"] or not r["company_id"]:
            dead.append({"id": r["id"], "reason": "missing_required_field"})
            continue
        if r["status_raw"] not in table:
            dead.append({"id": r["id"], "reason": f"unknown_status:{r['status_raw']}"})
            continue
        st = table[r["status_raw"]]
        typ = "TASK_COMPLETED" if st == "completed" else ("TASK_CLOSED" if st in ("skipped", "not started") else "TASK_UPDATED")
        rows.append({"activity_id": r["id"], "action_id": r["action_id"], "account_id": r["company_id"], "contact_email": "", "type": typ,
                     "ts": r["ts"], "owner_id": r["owner_id"], "status": st, "text": r["text"] if not st else ""})
    return rows, dead
