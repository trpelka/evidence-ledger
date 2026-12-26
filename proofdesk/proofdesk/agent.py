"""Orchestrator: ingest -> audit -> ledger -> packet -> [optional LLM on flags] -> gate -> pack.

The deterministic core needs no API key and spends zero LLM tokens on clean items.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol

from . import ledger, pack, rules
from .ingest import load_bundle
from .model import AuditResult, Claim, Source, lead_id_of


class LLMProvider(Protocol):
    def review(self, packet_text: str, instruction: str) -> str: ...


class OpenAICompat:
    """Optional HTTP adapter; call only with a compact packet for flagged leads."""

    def __init__(self, url: str, model: str, api_key: str = ""):
        self.url, self.model, self.api_key = url, model, api_key

    def review(self, packet_text: str, instruction: str) -> str:
        import requests
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = {"model": self.model, "temperature": 0,
                "messages": [{"role": "system", "content": instruction},
                             {"role": "user", "content": packet_text}]}
        r = requests.post(self.url, headers=headers, json=body, timeout=90)
        r.raise_for_status()
        d = r.json()
        return d["choices"][0]["message"]["content"]


def flagged_packet(result: AuditResult, packet_text: str, sources: list[Source]) -> str:
    """Strip unflagged sources from the packet before any LLM call."""
    flagged = {f.lead_id for f in result.flags if f.severity in ("HIGH", "MEDIUM")}
    flagged |= {c.lead_id for c in result.claims if c.verdict not in ("SUPPORTED",)}
    if not flagged:
        return ""
    keep = {s.id for s in sources if s.lead_id in flagged}
    sections, capture = [], False
    for line in packet_text.splitlines():
        if line.startswith("## ["):
            capture = any(f"[{s.id}]" in line for s in sources if s.id in keep)
        if capture or not line.startswith("## ["):
            sections.append(line)
    return "\n".join(sections).strip()


def run_bundle(bundle: Path, out_dir: Path, ledger_path: Path | None = None,
               llm: LLMProvider | None = None, pdf: bool = True,
               strict: bool = True, fetch: bool = False) -> dict[str, Any]:
    sources, claims, meta = load_bundle(bundle, fetch=fetch)
    result = rules.audit(sources, claims, meta.get("rows"))
    if ledger_path:
        ledger.append(ledger_path, result)
    from .packet import build
    packet_text, stats = build(result, sources, claims)
    packet_path = out_dir / "EVIDENCE_PACKET.md"
    out_dir.mkdir(parents=True, exist_ok=True)
    packet_path.write_text(packet_text, encoding="utf-8")

    review = ""
    if llm is not None:
        subset = flagged_packet(result, packet_text, sources)
        if subset:
            instruction = ("You are auditing client-facing procurement claims against quoted source spans. "
                           "Return only a JSON list of objects {lead_id, flag_id, verdict, correction}. "
                           "Never infer permissions, values, durations or deadlines not in the quotes.")
            review = llm.review(subset, instruction)
            (out_dir / "LLM_REVIEW.txt").write_text(review, encoding="utf-8")

    rows = meta.get("rows", [])
    written = pack.write_pack(meta, rows, out_dir, result, pdf=pdf, strict=strict)
    return {"audit": result, "packet_stats": stats, "packet": str(packet_path),
            "written": written, "review": review, "brief": ledger.brief(result)}


def verify_pack(out_dir: Path, ledger_path: Path) -> list[str]:
    """Re-lint an existing pack folder against the last ledger record."""
    result = ledger.read_last(ledger_path)
    problems = pack.lint((out_dir / "REPORT.html").read_text(encoding="utf-8"))
    from openpyxl import load_workbook
    wb = load_workbook(out_dir / "opportunities.xlsx" if (out_dir / "opportunities.xlsx").exists()
                       else out_dir / "veritrace_opportunities.xlsx", read_only=True)
    ws = wb.active
    cells = "\n".join(str(c.value or "") for row in ws.iter_rows() for c in row)
    problems += pack.lint(cells)
    highs = {f.lead_id for f in result.flags if f.severity == "HIGH" and f.status == "open"}
    ids = [lead_id_of(row[0].value) for row in ws.iter_rows(min_row=2)]
    problems += [f"{lid}: unresolved HIGH flag" for lid in ids if lid in highs]
    return problems
