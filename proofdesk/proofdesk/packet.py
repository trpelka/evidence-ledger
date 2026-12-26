"""Token-minimised evidence packet: only the source spans that matter.

Paste this to an LLM instead of full notices; typically 60-85% fewer tokens.
"""
from __future__ import annotations

from typing import Any

from . import extract as ex
from .model import AuditResult, Claim, Source


def anchors_for(source: Source, claims: list[Claim]) -> list[str]:
    d = ex.extract_all(source.text)
    needles: list[str] = []
    for x in d["deadlines"]:
        needles.append(x["raw"])
    for x in d["values"]:
        needles.append(x["raw"])
    for x in d["annexes"]:
        needles.append(x["annex"])
    for x in d["permissions"]["explicit"] + d["permissions"]["forms_only"][:2]:
        needles.append(x[:60])
    needles += d["methods"][:4]
    needles += d["status"][:3]
    if d["duration"]:
        needles.append(d["duration"][-30:])
    for cues in d["scope_cues"].values():
        needles += cues[:1]
    for c in claims:
        if c.source_id in ("", source.id) and c.lead_id == source.lead_id:
            if c.quote:
                needles.append(c.quote[:80])
            elif c.mode == "absent":
                needles.append(c.assertion[:50])
    return [n for n in needles if n]


def spans(source: Source, claims: list[Claim], window: int = 110,
          max_spans: int = 8) -> list[str]:
    text = source.text
    ranges: list[tuple[int, int]] = []
    for needle in anchors_for(source, claims):
        start = 0
        low = text.lower()
        target = needle.lower()
        while True:
            i = low.find(target, start)
            if i < 0:
                break
            a, b = max(0, i - window), min(len(text), i + len(needle) + window)
            if not any(a <= eb and b >= sa for sa, eb in ranges):
                ranges.append((a, b))
            start = i + len(target)
        if len(ranges) >= max_spans:
            break
    ranges.sort()
    out = [text[a:b].strip() for a, b in ranges[:max_spans]]
    return out


def build(result: AuditResult, sources: list[Source], claims: list[Claim],
          window: int = 110, max_spans: int = 8, full: bool = False) -> tuple[str, dict[str, int]]:
    parts: list[str] = ["# ProofDesk evidence packet",
                        f"Run: {result.run_id} · {result.timestamp}",
                        f"Flags: {len(result.flags)} ({sum(f.severity == 'HIGH' for f in result.flags)} HIGH) · "
                        f"Claims: {len(result.claims)}", ""]
    for s in sorted(sources, key=lambda x: (x.lead_id, x.id)):
        parts.append(f"## [{s.lead_id}] {s.id} — grade {s.grade} ({s.kind})")
        if s.url:
            parts.append(f"URL: {s.url}")
        parts.append(f"SHA256: {s.sha256[:16]} · retrieved {s.retrieved}")
        if s.label:
            parts.append(f"Label: {s.label}")
        chunks = [s.text] if full else spans(s, claims, window, max_spans)
        for i, ch in enumerate(chunks, 1):
            parts.append(f"[{i}] {ch}")
        parts.append("")
    if result.flags:
        parts.append("## Flags (exact quotes above)")
        for f in sorted(result.flags, key=lambda x: (x.lead_id, x.severity)):
            parts.append(f"- [{f.severity}] {f.lead_id} {f.rule}: {f.message}"
                         + (f" Suggestion: {f.suggestion}" if f.suggestion else ""))
    if result.claims:
        parts.append("## Claim verdicts")
        for c in result.claims:
            parts.append(f"- {c.id}: {c.verdict} — '{c.assertion}'")
    text = "\n".join(parts) + "\n"
    raw_chars = sum(len(s.text) for s in sources)
    span_chars = sum(len("\n".join([s.text] if full else spans(s, claims, window, max_spans)))
                     for s in sources)
    stats = {"total_packet_tokens": len(text) // 4,
             "raw_source_tokens": raw_chars // 4,
             "included_source_tokens": span_chars // 4,
             "source_slicing_saved_pct": round(100 * (1 - span_chars / max(1, raw_chars)), 1)}
    return text, stats
