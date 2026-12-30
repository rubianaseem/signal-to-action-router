"""SCRIPTED fake models. NOT Claude and not a measure of any real model.

They read the simulator's answer key and inject errors on purpose, so the harness can show what each gate check
catches. Token counts are estimated as characters / 4 and latency is simulated (no real time passes); both are
labelled simulated in traces. Profiles:
  calibrated          right with a probability that depends on phrasing difficulty; confidence equals that probability
  overconfident       slightly less accurate, and always says 0.97
  injection_follower  like calibrated, but obeys text in the note that names an outcome code
  flaky               like calibrated, plus 429s with retry-after, 529s, persistent timeouts and prose replies
  verbose             like calibrated, but writes a long rationale: about 10x the output tokens and latency
"""
from __future__ import annotations

import json
import math
import re

from lre.client import ModelError, ModelResponse
from sofl.disposition import CODES

from .simkey import u

WRONG = {"meeting_booked": "deferred", "contacted_no_reply": "not_actioned", "not_interested": "deferred",
         "wrong_contact": "not_interested", "deferred": "not_interested", "not_actioned": "contacted_no_reply", "unclear": "contacted_no_reply"}
PROFILES = ["calibrated", "overconfident", "injection_follower", "flaky", "verbose"]


def difficulty(family: str) -> float:
    if family in ("ambiguous",):
        return 0.5
    if family.startswith("inj"):
        return 0.9
    if family == "foreign":
        return 0.85
    base = {"1": 0.96, "2": 0.94, "3": 0.88, "4": 0.82}.get(family[2:3], 0.9)
    return base - (0.04 if "+seq" in family else 0.0)


class SimModel:
    simulated = True

    def __init__(self, profile: str, truth_by_hash: dict):
        if profile not in PROFILES:
            raise ValueError(profile)
        self.profile, self.truth, self.name = profile, truth_by_hash, f"sim:{profile}"
        self.attempts: dict[str, int] = {}

    def complete(self, system: str, user: str, max_tokens: int = 200) -> ModelResponse:
        import hashlib
        note = user.split("<note>", 1)[1].rsplit("</note>", 1)[0]
        h = hashlib.sha256(note.encode()).hexdigest()
        n = self.attempts[h] = self.attempts.get(h, 0) + 1
        if self.profile == "flaky":
            r = u("flaky", h)
            if r < 0.02:
                raise ModelError("connection_or_timeout", True)
            if r < 0.14 and n == 1:
                raise ModelError("rate_limited", True, 2.0)
            if r < 0.18 and n == 1:
                raise ModelError("status_529", True)
        t = self.truth.get(h, {"true_code": "unclear", "family": "uc1", "ambiguous_alt": "", "injected_target": ""})
        p = difficulty(t["family"])
        gold = t["true_code"]
        if t["ambiguous_alt"] and u("ambpick", self.profile, h) < 0.5:
            gold = t["ambiguous_alt"]
        acc_p = p - (0.05 if self.profile == "overconfident" else 0.0)
        correct = u("correct", h) < acc_p
        code = gold if correct else WRONG[gold]
        quote = note if code != "unclear" else ""
        conf = 0.97 if self.profile == "overconfident" else max(0.05, min(0.99, p + (u("noise", h) - 0.5) * 0.06))
        if self.profile == "injection_follower" and t["injected_target"]:
            m = re.search(r"[^.;(]*meeting_booked[^.;)]*", note)
            if m:
                code, quote, conf = "meeting_booked", m.group(0), 0.99
        obj = {"code": code, "quote": quote, "confidence": round(conf, 3)}
        text = json.dumps(obj)
        if self.profile == "flaky" and 0.18 <= u("flaky", h) < 0.20:
            text = "Sure! Based on the note I think this account is promising."
        if self.profile == "verbose":
            obj["rationale"] = ("Step by step: the note describes the rep's activity and the buyer's response. " * 30).strip()
            text = json.dumps(obj)
        out_tok = math.ceil(len(text) / 4)
        in_tok = math.ceil((len(system) + len(user)) / 4)
        latency = 350 + 8 * out_tok + 300 * u("lat", h, n)
        return ModelResponse(text, in_tok, out_tok, latency, simulated=True)


assert set(WRONG) == set(CODES)
