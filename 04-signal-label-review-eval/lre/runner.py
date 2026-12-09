"""Calling a model safely in a batch: budget, rate limit, retry with backoff, cache for resume and replay, traces.

- Budget: a preflight estimate must fit under max_usd before the first call; during the run, a call is not started if
  the spend so far plus one more estimated call would exceed max_usd. Spend uses the token counts the API returns.
- Rate limit: at most `rpm` calls per rolling minute (clock and sleep are injectable, so tests never wait).
- Retry: retryable errors (429, 5xx, 529, timeouts) back off exponentially, honouring retry-after; others stop at once.
- Cache: keyed by sha256(model, prompt hash, note hash). A resumed run re-uses finished calls and pays nothing for
  them; --replay refuses to call the model at all. The cache stores the model text and token counts, never the note.
- Traces: one JSON line per attempt, with hashes only (no note text, no key).
"""
from __future__ import annotations

import json
import time
from collections import deque
from pathlib import Path

from .client import ModelError, ModelResponse
from .common import sha256_text


class BudgetError(RuntimeError):
    pass


class Budget:
    def __init__(self, max_usd: float, price_in: float, price_out: float):
        self.max_usd, self.price_in, self.price_out = max_usd, price_in, price_out
        self.spent, self.calls, self.in_tok, self.out_tok = 0.0, 0, 0, 0

    def cost(self, in_tok: int, out_tok: int) -> float:
        return in_tok / 1e6 * self.price_in + out_tok / 1e6 * self.price_out

    def preflight(self, n_notes: int, est_in: int, est_out: int, attempts: int) -> dict:
        typical = n_notes * self.cost(est_in, est_out)
        worst = typical * attempts
        rep = {"notes": n_notes, "est_input_tokens_per_call": est_in, "est_output_tokens_per_call": est_out,
               "typical_usd": round(typical, 5), "worst_case_usd": round(worst, 5), "max_usd": self.max_usd}
        if typical > self.max_usd:
            raise BudgetError(f"REFUSED: estimated ${typical:.4f} for {n_notes} notes exceeds the ${self.max_usd} cap")
        return rep

    def can_afford(self, est_in: int, est_out: int) -> bool:
        return self.spent + self.cost(est_in, est_out) <= self.max_usd

    def charge(self, r: ModelResponse) -> float:
        c = self.cost(r.input_tokens, r.output_tokens)
        self.spent += c
        self.calls += 1
        self.in_tok += r.input_tokens
        self.out_tok += r.output_tokens
        return c


class RateLimiter:
    def __init__(self, rpm: int, clock=time.monotonic, sleep=time.sleep):
        self.rpm, self.clock, self.sleep, self.times = rpm, clock, sleep, deque()

    def acquire(self) -> float:
        waited = 0.0
        while True:
            now = self.clock()
            while self.times and now - self.times[0] >= 60:
                self.times.popleft()
            if len(self.times) < self.rpm:
                self.times.append(now)
                return waited
            wait = 60 - (now - self.times[0])
            self.sleep(wait)
            waited += wait


class Cache:
    def __init__(self, path: Path | None):
        self.path, self.data = path, {}
        if path and path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    self.data[rec["key"]] = rec

    @staticmethod
    def key(model: str, prompt_sha: str, note_hash: str) -> str:
        return sha256_text(f"{model}|{prompt_sha}|{note_hash}")

    def get(self, k):
        return self.data.get(k)

    def put(self, k, r: ModelResponse):
        rec = {"key": k, "text": r.text, "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
               "latency_ms": round(r.latency_ms, 1), "simulated": r.simulated}
        self.data[k] = rec
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, sort_keys=True) + "\n")


class Runner:
    def __init__(self, client, budget: Budget, limiter: RateLimiter, cache: Cache, *, attempts=3, base_delay=1.0,
                 max_delay=30.0, sleep=time.sleep, trace=None, replay=False, est_in=300, est_out=60):
        self.client, self.budget, self.limiter, self.cache = client, budget, limiter, cache
        self.attempts, self.base_delay, self.max_delay, self.sleep = attempts, base_delay, max_delay, sleep
        self.trace, self.replay, self.est_in, self.est_out = trace or (lambda r: None), replay, est_in, est_out
        self.backoff_s = 0.0

    def call(self, system, user, *, prompt_sha, note_hash, max_tokens) -> tuple[ModelResponse | None, str, dict]:
        k = Cache.key(self.client.name, prompt_sha, note_hash)
        hit = self.cache.get(k)
        base = {"model": self.client.name, "prompt_sha": prompt_sha[:16], "note_hash": note_hash[:16]}
        if hit:
            self.trace({**base, "attempt": 0, "status": "cache_hit", "cost_usd": 0.0})
            r = ModelResponse(hit["text"], hit["input_tokens"], hit["output_tokens"], hit["latency_ms"], hit["simulated"])
            return r, "", {"cache_hit": True, "latency_ms": r.latency_ms, "input_tokens": r.input_tokens, "output_tokens": r.output_tokens}
        if self.replay:
            return None, "replay_cache_miss", {}
        if not self.budget.can_afford(self.est_in, self.est_out):
            self.trace({**base, "attempt": 0, "status": "budget_exhausted"})
            return None, "budget_exhausted", {}
        total_latency = 0.0
        for attempt in range(1, self.attempts + 1):
            self.limiter.acquire()
            try:
                r = self.client.complete(system, user, max_tokens)
            except ModelError as e:
                self.trace({**base, "attempt": attempt, "status": "error", "error": e.kind, "retryable": e.retryable})
                if not e.retryable or attempt == self.attempts:
                    return None, e.kind, {"attempts": attempt}
                delay = e.retry_after if e.retry_after is not None else min(self.max_delay, self.base_delay * 2 ** (attempt - 1))
                self.backoff_s += delay
                self.sleep(delay)
                continue
            cost = self.budget.charge(r)
            total_latency += r.latency_ms
            self.cache.put(k, r)
            self.trace({**base, "attempt": attempt, "status": "ok", "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
                        "latency_ms": round(r.latency_ms, 1), "cost_usd": round(cost, 7), "simulated_latency": r.simulated})
            return r, "", {"attempts": attempt, "latency_ms": r.latency_ms, "input_tokens": r.input_tokens, "output_tokens": r.output_tokens}
        return None, "exhausted", {}
