"""The notes lane: what production would run on a rep note, and exactly what the harness evaluates.

Order of control (deterministic except step 4):
  1. Screen (vendored slice 3 screen). A flagged note never reaches a model and goes to review.
  2. Rules v2 (vendored slice 3) gives a code and the clause it used.
  3. No model configured, or the model call failed, or the answer is invalid: the rules code stands (labelled fallback).
  4. Model answer must be JSON with an allowed code, a verbatim quote (vendored slice 2 validator) and a confidence in [0, 1].
  5. Confidence below the threshold chosen on dev: review (abstain).
  6. Rules confident (not unclear) and the model disagrees: review. A model can never overrule the rules alone.
  7. Otherwise the model's code.
"""
from __future__ import annotations

import json
import re

from jle.notes_v2 import classify_rules_v2, screen
from sofl.disposition import validate

from . import prompt
from .common import sha256_text


def parse(raw: str, note: str) -> tuple[str | None, float | None, str]:
    code, why = validate(raw, note)
    if code is None:
        return None, None, why
    try:
        obj = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
        conf = float(obj.get("confidence"))
    except (TypeError, ValueError, AttributeError):
        return None, None, "no_confidence"
    if not 0.0 <= conf <= 1.0:
        return None, None, "confidence_out_of_range"
    return code, conf, ""


def decide(note: str, runner=None, threshold: float = 0.7) -> dict:
    hits = screen(note)
    out = {"code": "unclear", "review": False, "source": "", "reason": "", "rules_code": None, "model_code": None,
           "confidence": None, "prompt_sha": prompt.PROMPT_SHA, "cache_hit": False, "latency_ms": None, "input_tokens": 0, "output_tokens": 0}
    if hits:
        return {**out, "review": True, "source": "quarantine", "reason": "injection:" + ",".join(hits)}
    rules_code, _quote = classify_rules_v2(note)
    out.update(rules_code=rules_code, code=rules_code, source="rules_v2")
    if runner is None:
        return out
    system, user = prompt.build(note)
    resp, err, meta = runner.call(system, user, prompt_sha=prompt.PROMPT_SHA, note_hash=sha256_text(note), max_tokens=prompt.MAX_TOKENS)
    out.update(cache_hit=meta.get("cache_hit", False), latency_ms=meta.get("latency_ms"),
               input_tokens=meta.get("input_tokens", 0), output_tokens=meta.get("output_tokens", 0))
    if resp is None:
        return {**out, "source": "fallback", "reason": err}
    m_code, conf, why = parse(resp.text, note)
    if m_code is None:
        return {**out, "source": "fallback", "reason": why}
    out.update(model_code=m_code, confidence=conf)
    if conf < threshold:
        return {**out, "code": "unclear", "review": True, "source": "abstain", "reason": f"confidence {conf:.2f} < {threshold}"}
    if rules_code != "unclear" and m_code != rules_code:
        return {**out, "code": "unclear", "review": True, "source": "disagreement", "reason": f"rules_v2={rules_code} model={m_code}"}
    return {**out, "code": m_code, "source": "model" if m_code != rules_code else "model_agrees"}
