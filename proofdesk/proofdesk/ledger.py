"""Append-only evidence ledger, run-to-run diff, and token-minimised brief."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .model import AuditResult, Flag, SEVERITY_ORDER


def append(ledger_path: Path, result: AuditResult) -> None:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(result.to_dict(), ensure_ascii=False) + "\n")


def read_last(path: Path) -> AuditResult:
    lines = [l for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    if not lines:
        raise ValueError(f"Empty ledger: {path}")
    return AuditResult.from_dict(json.loads(lines[-1]))


def read_all(path: Path) -> list[AuditResult]:
    return [AuditResult.from_dict(json.loads(l)) for l in
            path.read_text(encoding="utf-8").splitlines() if l.strip()]


def _flag_key(f: Flag | dict[str, Any]) -> tuple[str, str, str]:
    if isinstance(f, dict):
        return (f.get("lead_id", ""), f.get("rule", ""), f.get("message", ""))
    return (f.lead_id, f.rule, f.message)


def diff(prev: AuditResult, curr: AuditResult) -> dict[str, list[str]]:
    pf = {_flag_key(f): f for f in prev.flags}
    cf = {_flag_key(f): f for f in curr.flags}
    out: dict[str, list[str]] = {"new_flags": [], "resolved_flags": [], "changed_sources": [],
                                 "claim_changes": []}
    for k, f in cf.items():
        if k not in pf:
            sev = f["severity"] if isinstance(f, dict) else f.severity
            lead = k[0]
            out["new_flags"].append(f"[{sev}] {lead} {k[1]}: {(f.get('message') if isinstance(f, dict) else f.message)}")
    for k in pf:
        if k not in cf:
            out["resolved_flags"].append(f"{k[0]} {k[1]}: {k[2][:90]}")
    ph = {s["id"]: s["sha256"] for s in prev.sources}
    for s in curr.sources:
        if s["id"] in ph and ph[s["id"]] != s["sha256"]:
            out["changed_sources"].append(s["id"])
        elif s["id"] not in ph:
            out["changed_sources"].append(f"+{s['id']}")
    pc = {c.id: c.verdict for c in prev.claims}
    for c in curr.claims:
        if c.id in pc and pc[c.id] != c.verdict:
            out["claim_changes"].append(f"{c.id}: {pc[c.id]} -> {c.verdict}")
    return out


def brief(result: AuditResult, max_flags: int = 40) -> str:
    """Compact, ≈token-minimised verification summary for chat or a client note."""
    lines = [f"ProofDesk {result.run_id} · {len(result.sources)} sources · "
             f"{len(result.flags)} flags · {len(result.claims)} claims · "
             f"~{result.token_estimate} raw source tokens"]
    for lead, grade in sorted(result.grades.items()):
        lines.append(f"  {lead}: {grade}")
    for f in sorted(result.flags, key=lambda x: (x.lead_id, SEVERITY_ORDER[x.severity], x.rule))[:max_flags]:
        q = f.quotes[0][:120] if f.quotes else ""
        tag = f"{f.severity}" + ("/DISCLOSED" if f.status == "disclosed" else "")
        lines.append(f"  [{tag}] {f.lead_id} {f.rule}: {f.message}" + (f" | {q}" if q else ""))
    bad = [c for c in result.claims if c.verdict not in ("SUPPORTED",)]
    for c in bad[:max_flags]:
        lines.append(f"  [CLAIM {c.verdict}] {c.id} '{c.assertion[:70]}'")
    if not bad and not any(f.severity == "HIGH" for f in result.flags):
        lines.append("  OK — no blocking flags; all claims grounded.")
    return "\n".join(lines)
