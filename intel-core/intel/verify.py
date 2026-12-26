"""Evidence checks that run before anything is rendered.

This is the deterministic half of evaluation. It answers questions a reader would
ask and that a language model cannot be trusted to answer consistently:

    is every claim quoted, dated and reachable?
    does any claim rest on a single source?
    do two sources disagree about the same number?
    was a source retrieved in the future?
    is one passage being cited for several different claims?

It never writes facts and never sets a verdict. It returns issues. `assess` alone
decides whether a document may be published, so a blocker here cannot silently
turn a HOLD into a PASS or the reverse - it can only stop a bad document earlier.

The semantic half - "the website says 35 years, the register says 2021" - is not
here on purpose. That needs judgement, and judgement belongs in a challenge pass
whose output is a flag for a human, not a change to the record.

Why the number check is narrow: a quote contains many numbers (dates, counts,
identifiers) and only some of them are the amount the claim is about. Rather than
guess, the check only compares numbers that sit next to a currency code, and only
when each source yields exactly one such amount in the same currency. A silent
skip is better than a false accusation - a false blocker would make an honest
report look unpublishable.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .ledger import RELIABILITY, Fact

BLOCKER, WARNING, NOTE = "BLOCKER", "WARNING", "NOTE"

# Claims where a single expected value exists. Currency-bearing quotes only, so
# "workforce size" is deliberately absent: France reports an INSEE band ("42")
# and Norway reports a headcount (21182), and comparing those would be a lie.
AMOUNT_CLAIMS = {
    "The registry records share capital",
    "The entity reports annual revenue",
    "The entity reports an annual result",
    "The entity reports total assets",
}

_CURRENCY = re.compile(r"(?<![A-Za-z])([A-Z]{3})(?![A-Za-z])")
_NUMBER = re.compile(r"\d[\d.,\u00a0 ]*\d|\d")


@dataclass
class Issue:
    code: str
    level: str
    message: str
    facts: list[Fact] = field(default_factory=list)


@dataclass
class Verification:
    subject: str
    issues: list[Issue] = field(default_factory=list)
    checked: int = 0

    @property
    def blockers(self) -> list[Issue]:
        return [i for i in self.issues if i.level == BLOCKER]

    @property
    def ok(self) -> bool:
        return not self.blockers

    def codes(self) -> set[str]:
        return {i.code for i in self.issues}

    def by_level(self, level: str) -> list[Issue]:
        return [i for i in self.issues if i.level == level]


def _to_number(text: str) -> float | None:
    """Parse a numeric string that may use either European or English grouping.

    Rules, in order: both separators present -> the last one is the decimal;
    a single separator followed by exactly two digits -> decimal; otherwise the
    separator is a thousands mark. "5000,00" and "5,000.00" therefore agree.
    """
    s = text.replace("\u00a0", "").replace(" ", "").strip(".,")
    if not s:
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = f"{head.replace(',', '')}.{tail}" if len(tail) == 2 else s.replace(",", "")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def _money(quote: str) -> list[tuple[float, str]]:
    """Amounts that sit next to a currency code, with nothing numeric in between."""
    amounts: list[tuple[float, str]] = []
    currencies = [(m.start(), m.group(1)) for m in _CURRENCY.finditer(quote)]
    for match in _NUMBER.finditer(quote):
        value = _to_number(match.group(0))
        if value is None:
            continue
        best: tuple[int, str] | None = None
        for position, code in currencies:
            if position >= match.end():
                gap = quote[match.end():position]
            elif position + 3 <= match.start():
                gap = quote[position + 3:match.start()]
            else:
                continue
            if len(gap) > 25 or re.search(r"\d", gap):
                continue
            if best is None or len(gap) < best[0]:
                best = (len(gap), code)
        if best:
            amounts.append((value, best[1]))
    return amounts


def verify(facts: list[Fact], today: str = "") -> Verification:
    """Return every issue found. `ok` is False only when a blocker is present."""
    result = Verification(subject=facts[0].subject if facts else "", checked=len(facts))
    if not facts:
        result.issues.append(Issue("NO_EVIDENCE", BLOCKER, "no facts recorded"))
        return result

    future: list[Fact] = []
    for fact in facts:
        if len(fact.quote.strip()) < 12:
            result.issues.append(Issue(
                "EMPTY_QUOTE", BLOCKER,
                f"no verbatim quote on {fact.source_name}: {fact.claim[:60]}", [fact]))
        if not fact.source_url:
            result.issues.append(Issue(
                "NO_URL", BLOCKER,
                f"no source URL on {fact.source_name}: {fact.claim[:60]}", [fact]))
        if not fact.retrieved_at:
            result.issues.append(Issue(
                "NO_DATE", BLOCKER,
                f"no retrieval date on {fact.source_name}: {fact.claim[:60]}", [fact]))
        elif today and fact.retrieved_at > today:
            future.append(fact)
        if fact.quote.strip().lower() == fact.claim.strip().lower():
            result.issues.append(Issue(
                "NOT_EVIDENCE", BLOCKER,
                "the quote repeats the claim instead of quoting a source", [fact]))

    # One issue, not one per row: fourteen copies of the same mistake hide the
    # check that found a different mistake.
    if future:
        dates = sorted({f.retrieved_at for f in future})
        result.issues.append(Issue(
            "FUTURE_DATE", BLOCKER,
            f"{len(future)} fact(s) dated {', '.join(dates)}, after {today}; "
            "a source cannot be read tomorrow", future))

    by_claim: dict[str, list[Fact]] = {}
    for fact in facts:
        by_claim.setdefault(fact.claim, []).append(fact)

    for claim, group in by_claim.items():
        sources = {f.source_name for f in group}
        if len(sources) == 1:
            result.issues.append(Issue(
                "SINGLE_SOURCE", NOTE,
                f"only {next(iter(sources))} supports: {claim[:70]}", group))

        best = min(group, key=lambda f: f.rank)
        if RELIABILITY.index(best.reliability) > 2:
            result.issues.append(Issue(
                "WEAK_SOURCE", WARNING,
                f"nothing better than {best.grade} supports: {claim[:70]}", group))

        if claim not in AMOUNT_CLAIMS or len(sources) < 2:
            continue
        measured: dict[str, tuple[float, str]] = {}
        for fact in group:
            pairs = _money(fact.quote)
            if len(pairs) == 1:  # ambiguous quotes are skipped, not guessed at
                measured[fact.source_name] = pairs[0]
        if len(measured) < 2:
            continue
        currencies = {code for _, code in measured.values()}
        if len(currencies) > 1:
            continue  # different currencies are not a contradiction
        values = [value for value, _ in measured.values()]
        low, high = min(values), max(values)
        if high and (high - low) / high > 0.01:
            detail = ", ".join(f"{name}={value:,.2f} {code}"
                               for name, (value, code) in measured.items())
            result.issues.append(Issue(
                "CONTRADICTION", BLOCKER,
                f"sources disagree on the amount in: {claim[:70]} ({detail})",
                group))

    seen: dict[tuple[str, str, str], list[Fact]] = {}
    for fact in facts:
        seen.setdefault((fact.source_name, fact.source_url, fact.quote), []).append(fact)
    for (source, _, _), group in seen.items():
        claims = {f.claim for f in group}
        if len(claims) > 1:
            result.issues.append(Issue(
                "REUSED_EVIDENCE", WARNING,
                f"one {source} passage is cited for {len(claims)} different claims",
                group))

    return result
