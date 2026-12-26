"""What changed between two collections.

A single report sells once. A monthly re-check sells every month, but only if it
says what is new: an award, an officer resignation, an overdue filing, a VAT
status that flipped. Facts are deduplicated in the ledger, so re-collecting the
same company cannot show a difference. `Ledger.save_snapshot` keeps each run and
this module compares two of them.

The comparison is deliberately textual. A quote that changed is reported as a
change, never interpreted: "the officers list no longer contains X" is for the
reader to conclude from the two strings, not for a heuristic to guess.
"""
from __future__ import annotations

from dataclasses import dataclass

ADDED, GONE, CHANGED = "added", "no longer returned", "changed"


@dataclass(frozen=True)
class Change:
    kind: str
    claim: str
    source: str
    detail: str


def _key(fact: dict) -> tuple[str, str, str]:
    return (fact.get("claim", ""), fact.get("source_name", ""),
            fact.get("source_url", ""))


def _describe(fact: dict) -> str:
    quote = fact.get("quote", "")
    if len(quote) > 220:
        quote = quote[:217] + "..."
    return f"{fact.get('grade', '')} · {quote}".strip(" ·")


def compare(before: list[dict], after: list[dict]) -> list[Change]:
    old = {_key(f): f for f in before}
    new = {_key(f): f for f in after}

    changes = [Change(ADDED, key[0], key[1], _describe(fact))
               for key, fact in sorted(new.items())
               if key not in old]
    changes += [Change(GONE, key[0], key[1], _describe(fact))
                for key, fact in sorted(old.items())
                if key not in new]
    changes += [Change(CHANGED, key[0], key[1],
                       f"was: {_describe(old[key])}\n  now: {_describe(fact)}")
                for key, fact in sorted(new.items())
                if key in old and old[key].get("quote") != fact.get("quote")]
    return changes


def render_changes(subject: str, since: str, until: str,
                   changes: list[Change]) -> str:
    out = [
        f"# Monitoring report: {subject}",
        "",
        f"Compared the collection of **{since}** with the collection of "
        f"**{until}**.",
        "",
        f"**{len(changes)} change(s):** "
        f"{sum(c.kind == ADDED for c in changes)} added, "
        f"{sum(c.kind == CHANGED for c in changes)} changed, "
        f"{sum(c.kind == GONE for c in changes)} no longer returned.",
        "",
        "A change is a difference between two dated collections, not a judgement "
        "about the company. A fact that is no longer returned may have been "
        "edited, expired or moved; open the source to see which.",
        "",
    ]
    for kind in (ADDED, CHANGED, GONE):
        group = [c for c in changes if c.kind == kind]
        if not group:
            continue
        out += [f"## {kind}", ""]
        for change in group:
            out += [f"- **{change.claim}** — {change.source}",
                    f"  {change.detail}", ""]
    if not changes:
        out += ["## No changes", "",
                "Every fact in the newer collection was already present, with "
                "the same quote, in the earlier one."]
    return "\n".join(out) + "\n"
