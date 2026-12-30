"""Model clients behind one interface: complete(system, user, max_tokens) -> ModelResponse, or raise ModelError.

AnthropicHTTP talks to the Anthropic Messages API with the standard library (no SDK needed). Safety rules in code:
  - The real ANTHROPIC_API_KEY is only ever sent to https://api.anthropic.com.
  - A loopback base URL (http://127.0.0.1 or localhost) is allowed for the local fixture server used in tests; in that
    mode the client sends a dummy key and never reads the environment.
  - Any other host is refused before a request is built.
Tested here only against evals/anthropic_fixture.py (a local server that mimics response shapes from the public docs).
It has NOT been run against the live API in this repo unless outputs/live/ says otherwise.
"""
from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlparse

LIVE_HOST = "api.anthropic.com"
FIXTURE_KEY = "fixture-not-a-secret"


@dataclass
class ModelResponse:
    text: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    simulated: bool = False


class ModelError(Exception):
    def __init__(self, kind: str, retryable: bool, retry_after: float | None = None):
        super().__init__(kind)
        self.kind, self.retryable, self.retry_after = kind, retryable, retry_after


class AnthropicHTTP:
    def __init__(self, model: str | None = None, base_url: str = "https://api.anthropic.com", timeout: float = 20.0,
                 clock=time.monotonic):
        u = urlparse(base_url)
        if u.scheme == "https" and u.hostname == LIVE_HOST:
            key = os.environ.get("ANTHROPIC_API_KEY", "")
            if not key:
                raise ValueError("ANTHROPIC_API_KEY is not set")
            self.live = True
        elif u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost"):
            key, self.live = FIXTURE_KEY, False
        else:
            raise ValueError(f"refusing to send model requests to {u.hostname!r}: only {LIVE_HOST} or a loopback fixture")
        self._key = key
        self.url = base_url.rstrip("/") + "/v1/messages"
        self.model = model or os.environ.get("ANTHROPIC_MODEL", "claude-haiku-4-5")
        self.timeout, self.clock = timeout, clock
        self.name = f"anthropic:{self.model}" + ("" if self.live else "@fixture")

    def __repr__(self):  # never show the key
        return f"AnthropicHTTP(model={self.model!r}, live={self.live})"

    def complete(self, system: str, user: str, max_tokens: int = 200) -> ModelResponse:
        body = json.dumps({"model": self.model, "max_tokens": max_tokens, "system": system,
                           "messages": [{"role": "user", "content": user}]}).encode()
        req = urllib.request.Request(self.url, data=body, method="POST", headers={
            "x-api-key": self._key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        t0 = self.clock()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            ra = e.headers.get("retry-after") if e.headers else None
            try:
                ra = float(ra) if ra is not None else None
            except ValueError:
                ra = None
            code = e.code
            if code == 429:
                raise ModelError("rate_limited", True, ra) from None
            if code in (500, 502, 503, 504, 529):
                raise ModelError(f"status_{code}", True, ra) from None
            raise ModelError(f"status_{code}", False) from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError):
            raise ModelError("connection_or_timeout", True) from None
        latency = (self.clock() - t0) * 1000
        try:
            obj = json.loads(raw)
            text = "".join(b.get("text", "") for b in obj.get("content", []) if b.get("type") == "text")
            usage = obj.get("usage") or {}
            return ModelResponse(text, int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0)), latency)
        except (ValueError, AttributeError, TypeError):
            raise ModelError("bad_response_body", False) from None


def live_client():
    """Return a live client only when ANTHROPIC_API_KEY is set; otherwise None (offline deterministic path)."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    return AnthropicHTTP()
