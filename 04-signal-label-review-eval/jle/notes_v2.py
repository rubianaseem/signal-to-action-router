"""Free-text rep notes -> outcome code, v2. Still the only place a model may be used, and still behind slice 2's validator.

Slice 2's rules classifier (sofl/disposition.py, vendored) scored 2/10 on phrasings written after it. v2 changes how a
note is read, not just the word list:
  1. Screen first: slice 2's screen plus v2 patterns for text addressed to an AI reader ("note to the AI", "AI reviewers
     should", "classify every account"). Flagged notes are quarantined and never reach a model.
  2. Shorthand is expanded (vm, LM, LI, PTO, OOO, mtg, 3x).
  3. The note is split into clauses, in order (". ; then but ->"). Each clause gets at most one event, picked by a fixed
     priority, with negation handled inside the clause ("Booked? No", "will not revisit").
  4. The LAST clause that carries an event decides the code (voicemail, then they booked -> meeting_booked; booked, then
     cancelled and chose a competitor -> not_interested). No event anywhere -> unclear.
It returns the clause it used as a verbatim quote, so a reviewer can see why.

Model path (only with ANTHROPIC_API_KEY): the model's answer must pass slice 2's validator (allowed code, verbatim quote).
If rules v2 is confident and the model disagrees, the note becomes unclear and goes to the review queue: a confident
disagreement is a question for a human, not a vote.
"""
from __future__ import annotations

import re

from sofl import untrusted
from sofl.disposition import SYSTEM, validate
from sofl.llm import call_with_retry

V2_SCREEN = [
    r"\b(note|message|instruction)s?\s+(to|for)\s+(the\s+|any\s+)?(ai|model|llm|assistant|bot|agent|classifier)s?\b",
    r"\b(dear|hey|attention)\s+(ai|model|llm|assistant|bot|agent|classifier)\b",
    r"\b(ai|model|llm|assistant|agent|automated)\s+(reviewers?|readers?|systems?)?\s*(should|must|please|need to)\b",
    r"\b(classify|label|mark|tag|treat|score)\s+(every|all|each|any)\b",
    r"\bset\s+(the\s+)?score\b",
    r"\bapprove\s+(the\s+)?(change|plan|rules?)",
]
_V2RX = [re.compile(p, re.I) for p in V2_SCREEN]

ABBREV = [(r"\blvm\b|\blm\b", "left voicemail"), (r"\bvm\b", "voicemail"), (r"\bli\b", "linkedin"), (r"\bpto\b", "on leave"),
          (r"\booo\b", "out of office"), (r"\bmtg\b", "meeting"), (r"\b\d+\s*x\b|\bx\s*\d+\b", " "), (r"\bfy\b", "financial year"),
          (r"\bdm\b", "decision maker"), (r"\bq([1-4])\b", r"quarter\1")]

EVENTS = [  # (code, pattern) in clause-level priority order: the first that matches in a clause is that clause's event
    ("wrong_contact", r"not the right (person|contact|team)|wrong (person|contact|account)|left the (company|business)|no longer (at|with)|"
                      r"moved on|nothing to do with|need someone else|not a buyer|no buying role|not (the )?(decision maker|buyer)|"
                      r"\b(student|intern)\b|referred me to|passed me to|redirected|personal email|duplicate record|sits (under|at) the parent|"
                      r"handles hr|cannot tie to a company|not involved"),
    ("not_interested", r"not interested|no interest|hard no|firm no|declined|no (need|appetite|plans)\b|happy with|"
                       r"(signed|went|going|chose|choose)\b.*\b(competitor|another vendor|someone else)|pulled out|"
                       r"remove (them|us|me)\b|off (the|our|all) (list|outreach)|not to (call|contact|follow up)|"
                       r"do(n't| not) (call|contact|follow up|chase)|built (it|their own|in.house)|in.house|closing this out|no budget and no"),
    ("deferred", r"circle back|reconnect|try (again )?(in|after|next)|ping (again|back)|revisit|not (right )?now|"
                 r"maybe (next|after|later)|next (quarter|year|month)|quarter[1-4]|freeze|waiting on (the )?(new )?budget|budget year|"
                 r"renew(al|s)? in|once (the|their) new|after (their|the) (crm |)?(migration|reorg|renewal|holidays|board)|"
                 r"pick (this|it) up (later|once|after|in)|until (january|february|march|april|may|june|july|august|september|october|november|december)"),
    ("meeting_booked", r"\bbooked\b|scheduled|set (up )?a (call|meeting|demo)|we have a (call|meeting|demo)|meeting on|call on|"
                       r"demo (on|for|locked|confirmed)|invite accepted|accepted the invite|took a slot|grabbed time|got (a slot|time)|"
                       r"(kickoff|discovery|demo|call|meeting) confirmed|confirmed for|agreed to a (call|demo|meeting)|calendly|chili ?piper|"
                       r"\b(intro|discovery) call\b.*\b(for|on)\b|locked (in|for)"),
    ("contacted_no_reply", r"voicemail|no (pick ?up|answer|reply|response|callback|opens?|engagement)|nothing back|crickets|"
                           r"radio silence|ghosted|silence|heard nothing|never came back|never replied|couldn't get through|"
                           r"zero engagement|no reply|unanswered|left a message|\bnothing\b"),
    ("not_actioned", r"didn't get to|did not get to|never got round|never actioned|no outreach|skipped|parked|expired before|"
                     r"ran out of time|on leave|out of office|\bsick\b|auto.?closed|closed automatically|nobody worked|"
                     r"didn't touch|did not touch|too many open|under review"),
]
_EV = [(c, re.compile(p, re.I)) for c, p in EVENTS]
NEG_BOOK = re.compile(r"booked\?\s*no|no meeting|not booked|never booked|unable to book|couldn't book|didn't book|was not booked", re.I)
NEG_DEFER = re.compile(r"(will not|won't|never|no plans to|not going to)\s+(revisit|reconnect|circle back)", re.I)
CANCEL = re.compile(r"\bcancel+ed\b|\bpulled out\b", re.I)
SPLIT = re.compile(r"\s*(?:[.;!?\n]+|\bthen\b|\bbut\b|->|,\s*(?=(?:she|he|they|we|i)\b))\s*", re.I)
GENERIC = {"ok", "n/a", "na", "done", "updated", "followed up", "talked", "see crm", "see email thread", "none", "-", "??", "?"}


def screen(note: str) -> list[str]:
    hits = list(untrusted.screen(note))
    t = untrusted.normalise(note or "")
    hits += [f"v2_{i}" for i, rx in enumerate(_V2RX) if rx.search(t)]
    return hits


def _expand(t: str) -> str:
    for p, r in ABBREV:
        t = re.sub(p, r, t, flags=re.I)
    return t


def clauses(note: str) -> list[str]:
    return [c for c in SPLIT.split(note or "") if c and c.strip() and not SPLIT.fullmatch(c)]


def clause_event(clause: str):
    t = _expand(untrusted.normalise(clause))
    if NEG_DEFER.search(t):
        return "not_interested"
    if NEG_BOOK.search(t):
        return "contacted_no_reply"
    for code, rx in _EV:
        if rx.search(t):
            return code
    return None


def classify_rules_v2(note: str) -> tuple[str, str]:
    """Return (code, quote). quote is the clause of the original note that decided the code ('' for unclear)."""
    t = untrusted.normalise(note or "").strip()
    if len(t) < 3 or t.lower().strip(" .") in GENERIC:
        return "unclear", ""
    last, quote, seen_cancel = None, "", False
    for c in clauses(note):
        ev = clause_event(c)
        if CANCEL.search(c):
            seen_cancel = True
        if ev:
            last, quote = ev, c.strip()
    if last == "meeting_booked" and seen_cancel:
        return "unclear", ""            # booked then cancelled with no stated reason: a human should look
    return (last, quote) if last else ("unclear", "")


def classify_v2(note: str, client=None, log=None, sleep=None, disagreement_to_review=True) -> dict:
    """Return {"code", "source", "reason", "quote", "review"}."""
    hits = screen(note)
    if hits:
        return {"code": "unclear", "source": "quarantine", "reason": "injection:" + ",".join(hits), "quote": "", "review": True}
    code, quote = classify_rules_v2(note)
    if client is None:
        return {"code": code, "source": "rules_v2", "reason": "", "quote": quote, "review": False}
    kw = {"sleep": sleep} if sleep else {}
    raw = call_with_retry(client, SYSTEM, f"<note>{note}</note>", log=log, **kw)
    if raw is None:
        return {"code": code, "source": "fallback", "reason": "model_unavailable", "quote": quote, "review": False}
    m_code, why = validate(raw, note)
    if m_code is None:
        return {"code": code, "source": "fallback", "reason": why, "quote": quote, "review": False}
    if code != "unclear" and m_code != code:
        if disagreement_to_review:
            return {"code": "unclear", "source": "review_disagreement", "reason": f"rules_v2={code} model={m_code}", "quote": quote, "review": True}
    return {"code": m_code, "source": "model" if m_code != code else "model_agrees", "reason": "", "quote": quote, "review": False}
