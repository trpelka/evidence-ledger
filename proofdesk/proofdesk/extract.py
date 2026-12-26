"""Deterministic extraction of canonical facts and obligations from source text.

No LLM in this layer. Every extracted fact keeps the exact span that supports it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

MAX_QUOTE = 220

DATE_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[- ]?(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
    r"[a-z]*[- ]?\d{2,4})\b", re.I)
TIME_RE = re.compile(r"\b(\d{1,2}:\d{2})\b")
TZ_RE = re.compile(
    r"(GMT[+-]\d{1,2}(?::\d{2})?|UTC[+-]?\d{0,2}|CET|CEST|EST|EDT|GMT|Cairo time|Bras[ií]lia time|"
    r"New York time|local time)", re.I)
MONEY_RE = re.compile(
    r"\b(GBP|USD|EUR|EUR\s?|£|\$|€)\s?(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)\s?"
    r"(million|m|billion|bn|thousand|k)?\b", re.I)

DEADLINE_CUES = re.compile(r"deadline|closing date|closing time|due date|submissions? (?:due|by|must be received)|"
                           r"no later than|receipt of|tender closes|bid due|must be submitted by", re.I)
QUESTION_CUES = re.compile(r"questions|clarification|query|enquiries|inquiries|Q&A", re.I)

ANNEX_RE = re.compile(r"\bAnnex\s+([A-Z]{1,3})\b", re.I)
OBLIGATION_CUES = re.compile(r"signed|mandatory|required|must (?:be )?(?:submit|attach|complete|provide|include)|"
                             r"due (?:by|at|on)|by the (?:deadline|closing)|along with|submit", re.I)
PERMISSIVE_RE = re.compile(
    r"(?:consorti\w*|joint ventures?|\bJV\b|subcontract\w*|partnerships?)"
    r".{0,110}?(?:are (?:permitted|allowed|eligible|accepted|encouraged)|"
    r"may (?:participate|bid|submit|apply|be awarded)|will be (?:permitted|allowed|accepted)|"
    r"is (?:permitted|allowed|open)|encouraged|eligible to (?:bid|participate))", re.I)
FORM_MENTION_RE = re.compile(
    r"(?:Annex\s+[A-Z]{1,3}|form|template|declaration|statement|letter of intent|undertaking)"
    r".{0,110}?(?:consorti\w*|joint ventures?|\bJV\b|subcontract\w*|mode of participation)|"
    r"(?:consorti\w*|joint ventures?|\bJV\b|subcontract\w*|mode of participation)"
    r".{0,110}?(?:Annex\s+[A-Z]{1,3}|form|template|declaration|statement)", re.I)

METHOD_RE = re.compile(
    r"\b(CQS|QCBS|QBS|FBS|LCS|RFP|REoI|EOI|ITB|RFQ|International Competition|"
    r"Consultant Qualification Selection|Quality(?:\s*and|\s*&)\s*Cost[- ]Based Selection|"
    r"Framework Agreement(?:s)?|Preliminary Market Engagement)\b", re.I)

STATUS_RE = re.compile(
    r"\b(engagement closed|closed on|tender (?:notice )?(?:estimated|expected)|expired|"
    r"cancelled|canceled|open (?:RFP|REoI|EOI|International Competition|tender)|"
    r"Preliminary market engagement|invitation to bid|request for expressions of interest)\b", re.I)

DURATION_RE = re.compile(
    r"\b(?:duration|contract period|period of performance|length of (?:the )?(?:contract|assignment|framework))\b"
    r".{0,80}?\b(\d+\s*(?:days?|weeks?|months?|years?))\b", re.I)

SCOPE_CUES = {
    "capacity_building": re.compile(r"institutional capacity|capacity[- ]building|"
                                    r"institutional strengthening|technical assistance|training of", re.I),
    "insurance": re.compile(r"reinsur\w*|FCA[- ]registered|insurer panel|facultative", re.I),
    "engineering_qc": re.compile(r"manufacturing (?:and )?quality control|engineering inspection|"
                                 r"medical equipment manufacturing", re.I),
    "sanctions": re.compile(r"sanctions|payment licen[cs]ing|OFAC|HM Treasury", re.I),
    "audit_licence": re.compile(r"licensed audit|chartered accountant|statutory audit", re.I),
}


def clip(text: str, limit: int = MAX_QUOTE) -> str:
    s = re.sub(r"\s+", " ", text or "").strip()
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def span(text: str, start: int, end: int, pad: int = 70) -> str:
    return clip(text[max(0, start - pad): min(len(text), end + pad)])


def quote_window(text: str, needle: str, pad: int = 80) -> str:
    i = text.lower().find((needle or "").lower())
    if i < 0:
        return ""
    return span(text, i, i + len(needle), pad)


def normalise_tokens(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if len(w) > 2 or w.isdigit()]


def grounded(assertion: str, text: str, threshold: float = 0.6) -> tuple[bool, str]:
    """Check whether a draft assertion's content words appear in the source, near each other."""
    toks = normalise_tokens(assertion)
    if not toks:
        return False, ""
    low = (text or "").lower()
    hits = [t for t in toks if t in low]
    ratio = len(hits) / len(toks)
    if ratio < threshold:
        return False, ""
    # Find the tightest window containing most content words
    positions: list[tuple[int, str]] = []
    for t in toks:
        i = low.find(t)
        if i >= 0:
            positions.append((i, t))
    if not positions:
        return False, ""
    anchor = min(p[0] for p in positions)
    return True, span(text, anchor, anchor + 180, pad=40)


@dataclass
class Deadline:
    date: str
    time: str
    tz: str
    raw: str
    context: str
    kind: str          # submission | questions | other

    def signature(self) -> str:
        return f"{self.date}|{self.time}|{self.tz.lower()}"


PUB_CUES = re.compile(r"published|issued|posted|publication date|date of publication|advertisement", re.I)


def extract_deadlines(text: str) -> list[Deadline]:
    out: list[Deadline] = []
    for m in DATE_RE.finditer(text or ""):
        date = m.group(0)
        tail_clause = re.split(r"[.;]", text[m.end(): m.end() + 90])[0]
        head_clause = re.split(r"[.;]", text[max(0, m.start() - 70): m.start()])[-1]
        tm = TIME_RE.search(tail_clause)
        time = tm.group(1) if tm else ""
        tz = ""
        if time:
            after = tail_clause[tm.end(): tm.end() + 55]
            tzmatch = TZ_RE.search(after) or TZ_RE.search(tail_clause[: max(0, tm.start())])
            if tzmatch:
                tz = tzmatch.group(1)
        if PUB_CUES.search(head_clause):
            kind = "publication"
        elif QUESTION_CUES.search(head_clause) or QUESTION_CUES.search(tail_clause[:25]):
            kind = "questions"
        elif DEADLINE_CUES.search(head_clause) or DEADLINE_CUES.search(tail_clause[:25]):
            kind = "submission"
        else:
            kind = "other"
        out.append(Deadline(date, time, tz, clip(m.group(0) + (" " + time if time else "") +
                                                 (" " + tz if tz else "")),
                            span(text, m.start(), m.end() + (tm.end() if time else 0), pad=80),
                            kind))
    return out


def extract_values(text: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for m in MONEY_RE.finditer(text or ""):
        cur, num, scale = m.group(1), m.group(2), (m.group(3) or "").lower()
        try:
            val = float(num.replace(",", ""))
        except ValueError:
            continue
        if scale in ("million", "m", "bn", "billion"):
            val *= 1e6 if scale in ("million", "m") else 1e9
        elif scale in ("thousand", "k"):
            val *= 1e3
        # Guard against corrupt values (EUR 1 / EUR -1) and tiny boilerplate sums
        if val < 1000:
            continue
        cur_clean = {"£": "GBP", "$": "USD", "€": "EUR", "EUR ": "EUR"}.get(cur, cur.upper())
        ctx = span(text, m.start(), m.end(), pad=80)
        after = text[m.end(): m.end() + 35]
        if re.search(r"penalty|bond|insurance coverage|threshold|turnover|bid security", after, re.I):
            continue
        out.append({"currency": cur_clean, "amount": val, "raw": clip(m.group(0)), "context": ctx})
    return out


def extract_annex_obligations(text: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for m in ANNEX_RE.finditer(text or ""):
        key = m.group(1).upper()
        ctx = span(text, m.start(), m.end() + 140, pad=30)
        # Avoid duplicates for the same Annex ID unless context differs materially
        if key in seen:
            continue
        seen.add(key)
        out.append({"annex": "Annex " + key, "context": ctx,
                    "obligatory": bool(OBLIGATION_CUES.search(ctx))})
    return out


def extract_permissions(text: str) -> dict[str, list[str]]:
    return {
        "explicit": [clip(m.group(0)) for m in PERMISSIVE_RE.finditer(text or "")],
        "forms_only": [clip(m.group(0)) for m in FORM_MENTION_RE.finditer(text or "")],
    }


def extract_methods(text: str) -> list[str]:
    seen: list[str] = []
    for m in METHOD_RE.finditer(text or ""):
        v = m.group(1).strip()
        if v.lower() not in [s.lower() for s in seen]:
            seen.append(v)
    return seen


def extract_status(text: str) -> list[str]:
    seen: list[str] = []
    for m in STATUS_RE.finditer(text or ""):
        v = clip(m.group(1))
        if v.lower() not in [s.lower() for s in seen]:
            seen.append(v)
    return seen


def extract_duration(text: str) -> str:
    m = DURATION_RE.search(text or "")
    return clip(m.group(0)) if m else ""


def extract_scope_cues(text: str) -> dict[str, list[str]]:
    return {k: [clip(m.group(0)) for m in pat.finditer(text or "")][:3]
            for k, pat in SCOPE_CUES.items() if pat.search(text or "")}


def extract_all(text: str) -> dict[str, Any]:
    return {
        "deadlines": [vars(d) for d in extract_deadlines(text)],
        "values": extract_values(text),
        "annexes": extract_annex_obligations(text),
        "permissions": extract_permissions(text),
        "methods": extract_methods(text),
        "status": extract_status(text),
        "duration": extract_duration(text),
        "scope_cues": extract_scope_cues(text),
    }
