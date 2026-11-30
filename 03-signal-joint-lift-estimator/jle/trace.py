"""Structured JSON-lines trace: one record per pipeline step with duration and counts. No PII, no note text."""
from __future__ import annotations

import json
import time
from contextlib import contextmanager
from pathlib import Path


class Tracer:
    def __init__(self, path, run_id="pending"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("")
        self.run_id = run_id

    def event(self, step, **fields):
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"run_id": self.run_id, "step": step, **fields}, sort_keys=True, default=str) + "\n")

    @contextmanager
    def step(self, name, **fields):
        t = time.perf_counter()
        info = dict(fields)
        try:
            yield info
            info["status"] = "ok"
        except Exception as exc:
            info["status"] = "error"
            info["error"] = type(exc).__name__
            raise
        finally:
            self.event(name, duration_ms=round((time.perf_counter() - t) * 1000, 1), **info)
