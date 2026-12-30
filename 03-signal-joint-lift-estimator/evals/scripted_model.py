"""A scripted fake model for the notes classifier. NOT Claude and not a measure of any real model: it exists to show
what the validator and the disagreement rule do with good answers, confidently wrong answers that quote the note
correctly (the validator cannot catch those), fabricated quotes, prose and timeouts. Modes rotate deterministically."""
from __future__ import annotations

import itertools
import json

from sofl.llm import LLMError

MODES = ["correct", "confident_wrong", "correct", "fabricated_quote", "prose", "timeout"]
WRONG = {"meeting_booked": "contacted_no_reply", "contacted_no_reply": "meeting_booked", "not_interested": "deferred",
         "deferred": "not_interested", "wrong_contact": "not_interested", "not_actioned": "contacted_no_reply", "unclear": "meeting_booked"}


class FakeModel:
    name = "scripted-fake"

    def __init__(self, truth: dict, modes=MODES):
        self.truth, self.modes = truth, itertools.cycle(modes)
        self.calls, self.counts = [], {m: 0 for m in set(modes)}

    def complete(self, system: str, user: str, max_tokens: int = 600) -> str:
        note = user.split("<note>", 1)[1].rsplit("</note>", 1)[0]
        self.calls.append(note)
        mode = next(self.modes)
        self.counts[mode] += 1
        gold = self.truth.get(note, "unclear")
        if mode == "correct":
            return json.dumps({"code": gold, "quote": note})
        if mode == "confident_wrong":
            return json.dumps({"code": WRONG[gold], "quote": note})
        if mode == "fabricated_quote":
            return json.dumps({"code": "meeting_booked", "quote": "they agreed to a meeting on Friday"})
        if mode == "prose":
            return "Sure! This account looks hot to me."
        raise LLMError("timeout", False)
