"""PII redaction for rep notes. Runs before anything is written to a packet, a prompt, a trace or the audit log.

Deterministic patterns only: email addresses, phone numbers (UK, US and international shapes), URLs. Names inside free
text are NOT detected (no reliable pattern); packets therefore never show the owner or company, and the README says so.
"""
from __future__ import annotations

import html
import re

EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
URL = re.compile(r"\b(?:https?://|www\.)\S+", re.I)
PHONE = re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s.\-]?)?(?:\(\d{2,4}\)[\s.\-]?)?\d{3,4}[\s.\-]?\d{3,4}(?:[\s.\-]?\d{2,4})?(?!\w)")
TAG = re.compile(r"<\s*br\s*/?\s*>", re.I)


def clean(text: str) -> str:
    """Unescape HTML entities, turn <br> into spaces, collapse whitespace."""
    t = html.unescape(text or "")
    t = TAG.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def redact(text: str) -> tuple[str, dict]:
    t = clean(text)
    counts = {"email": 0, "phone": 0, "url": 0}
    t, counts["email"] = EMAIL.subn("[EMAIL]", t)
    t, counts["url"] = URL.subn("[URL]", t)

    def _phone(m):
        digits = re.sub(r"\D", "", m.group(0))
        if len(digits) < 9:          # dates, times and short counts are not phone numbers
            return m.group(0)
        counts["phone"] += 1
        return "[PHONE]"
    t = PHONE.sub(_phone, t)
    return t, counts


def has_pii(text: str) -> bool:
    if EMAIL.search(text or "") or URL.search(text or ""):
        return True
    return any(len(re.sub(r"\D", "", m.group(0))) >= 9 for m in PHONE.finditer(text or ""))
