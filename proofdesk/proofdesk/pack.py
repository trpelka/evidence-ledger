"""Deterministic client-pack generator: 15-col XLSX, 1-page HTML/PDF, provenance, lint.

Client-safe by construction: no repository names, scripts, working files or handover notes.
"""
from __future__ import annotations

import html
import json
import re
import subprocess
from pathlib import Path
from typing import Any

from .model import AuditResult, PACK_COLUMNS, PACK_KEYS, lead_id_of

EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
BANNED = [
    "proofdesk", "CHECK.md", "SOURCES.md", "verified.json",
    "manual_notices", "run1.csv", "run2.csv", ".audit-cache", "supersede",
    "handover", "github.com/trpelka", "C:\\Users\\", ".py", "scripts/",
    "run-20", "ledger", "evidence_packet",
]


def esc(s: Any) -> str:
    """Escape HTML but keep **bold** markup safe."""
    t = html.escape(str(s or ""), quote=True)
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)


def safe_url(u: Any) -> str:
    s = str(u or "").strip()
    return s if re.match(r"^https?://[^\s<>\"']+$", s) else ""


def verification_line(result: AuditResult | None, rows: list[dict[str, Any]]) -> str:
    if result is None:
        return ""
    leads = {lead_id_of(r.get("id", "")) for r in rows}
    grades = [result.grades.get(lid, "") for lid in leads]
    a1 = sum(g.startswith("A1") for g in grades)
    holds = sum("HOLD" in g for g in grades)
    not_stated = sum("not stated" in str(r.get("value", "")).lower() for r in rows)
    highs = sum(f.severity == "HIGH" and f.status == "open" and f.lead_id in leads for f in result.flags)
    disclosed = sum(f.status == "disclosed" and f.lead_id in leads for f in result.flags)
    return (f"Verification: {len(rows)} entries · {a1} A1 · {holds} on hold · "
            f"{highs} unresolved high-severity flag(s) · {disclosed} source note(s) disclosed · "
            f"{not_stated} value(s) not stated")


def render_html(meta: dict[str, Any], rows: list[dict[str, Any]],
                result: AuditResult | None = None) -> str:
    rep = meta.get("report", {})
    title = esc(rep.get("title", "Procurement Sample"))
    subtitle = esc(rep.get("subtitle", ""))
    scope = [p for p in rep.get("scope", []) if p] if isinstance(rep.get("scope"), list) else [rep.get("scope", "")]
    vline = verification_line(result, rows)
    css = """
  @page { size: A4 landscape; margin: 5mm; }
  * { box-sizing: border-box; }
  body { font-family: "Segoe UI", Arial, sans-serif; color: #1c2738; font-size: 6.7pt; line-height: 1.12; margin: 0; }
  h1 { font-size: 12.5pt; margin: 0 0 0.5mm; color: #13294b; letter-spacing: .2px; }
  .sub { color: #5a6b80; font-size: 6.8pt; margin-bottom: 0.8mm; }
  .vline { color: #1b5e20; font-size: 6.5pt; margin-bottom: 1mm; }
  h2 { font-size: 7.9pt; color: #13294b; margin: 1.0mm 0 0.4mm; border-bottom: 1px solid #cdd6e2; padding-bottom: .8mm; }
  p { margin: .5mm 0; }
  table { border-collapse: collapse; width: 100%; table-layout: fixed; }
  th { background: #13294b; color: #fff; text-align: left; padding: 0.8mm 1.0mm; font-size: 6.5pt; }
  td { border: 1px solid #d5dce6; padding: 0.8mm 1.0mm; vertical-align: top; }
  tr:nth-child(even) td { background: #f6f8fb; }
  .tag { display: inline-block; background: #e8eef7; color: #13294b; font-weight: 700; border-radius: 2px; padding: 0 3px; }
  .core { background: #e2f0e4; color: #1b5e20; }
  .adj { background: #fff3d6; color: #7a4b00; }
  .ex { background: #fbeaea; color: #8a1c1c; }
  a { color: #1558a6; text-decoration: none; }
  .small { font-size: 6.6pt; color: #43526a; }
  ol { margin: .5mm 0 .5mm 3.5mm; padding: 0; }
  li { margin: .1mm 0; }
"""
    parts = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{title}</title>",
             f"<style>{css}</style></head><body>",
             f"<h1>{title}</h1>", f"<div class='sub'>{subtitle}</div>"]
    if vline:
        parts.append(f"<div class='vline'>{esc(vline)}</div>")
    if any(scope):
        parts.append("<h2>Scope</h2>")
        parts += [f"<p>{esc(p)}</p>" for p in scope if p]
    parts.append("<table><colgroup>" +
                 "".join(f"<col style='width:{w}%'>" for w in (5.2, 7.3, 12.5, 25, 8.5, 11, 20.5, 10)) +
                 "</colgroup><thead><tr>" +
                 "".join(f"<th>{h}</th>" for h in ("ID", "Line / fit", "Organisation · Region",
                                                     "Commissioned service", "Value", "Deadline",
                                                     "Route &amp; eligibility check", "Original notice")) +
                 "</tr></thead><tbody>")
    for r in rows:
        line = str(r.get("service_line", ""))
        cls = "ex" if "EXCLUDED" in line.upper() else ("core" if "CORE" in line.upper() else "adj")
        url = safe_url(r.get("original_url"))
        link = f"<a href='{esc(url)}'>{esc(rep.get('source_label', 'Notice'))}</a>" if url else "—"
        parts.append("<tr>" + "".join([
            f"<td><b>{esc(r.get('id', ''))}</b></td>",
            f"<td><span class='tag {cls}'>{esc(line.split('—')[0].strip())}</span></td>",
            f"<td>{esc(r.get('organisation', ''))} · {esc(r.get('country_region', ''))}</td>",
            f"<td>{esc(r.get('title', ''))}</td>",
            f"<td>{esc(r.get('value', 'Not stated'))}</td>",
            f"<td>{esc(r.get('deadline', ''))}</td>",
            f"<td><b>{esc(r.get('route', ''))}</b> — {esc(r.get('eligibility', ''))}</td>",
            f"<td>{link}</td>",
        ]) + "</tr>")
    parts.append("</tbody></table>")
    for sec in rep.get("sections", []):
        head = sec.get("heading", "")
        body = sec.get("paragraphs", [])
        bullets = sec.get("items", [])
        if head:
            parts.append(f"<h2>{esc(head)}</h2>")
        for p in body:
            parts.append(f"<p>{esc(p)}</p>")
        if bullets:
            tag = "ol" if sec.get("numbered") else "ul"
            parts.append(f"<{tag}>" + "".join(f"<li>{esc(i)}</li>" for i in bullets) + f"</{tag}>")
    if rep.get("footer_note"):
        parts.append(f"<p class='small' style='margin-top:1.5mm'>{esc(rep['footer_note'])}</p>")
    parts.append("</body></html>")
    return "\n".join(parts)


def export_xlsx(rows: list[dict[str, Any]], path: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Opportunities"
    ws.append(PACK_COLUMNS)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3864")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for r in rows:
        ws.append([r.get(k, "") for k in PACK_KEYS])
    widths = [16, 30, 46, 28, 22, 20, 20, 24, 46, 22, 26, 52, 12, 16, 32]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for cells in ws.iter_rows(min_row=2):
        for c in cells:
            c.alignment = Alignment(vertical="top", wrap_text=True)
        longest = max((len(str(c.value or "")) / max(1, widths[i - 1] * 0.95)
                       for i, c in enumerate(cells, 1)), default=1)
        ws.row_dimensions[cells[0].row].height = min(150, max(46, int(longest * 13)))
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(PACK_COLUMNS))}{ws.max_row}"
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def to_pdf(html_path: Path, pdf_path: Path) -> bool:
    if not EDGE.exists():
        return False
    cmd = [str(EDGE), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
           f"--print-to-pdf={pdf_path.resolve()}", html_path.resolve().as_uri()]
    subprocess.run(cmd, check=True, capture_output=True, timeout=90)
    return pdf_path.exists()


def provenance(result: AuditResult | None, meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "report": meta.get("report", {}).get("title", ""),
        "run_id": result.run_id if result else "",
        "timestamp": result.timestamp if result else "",
        "grades": result.grades if result else {},
        "sources": result.sources if result else [],
        "flag_counts": {"HIGH_open": sum(f.severity == "HIGH" and f.status == "open" for f in result.flags),
                        "HIGH_disclosed": sum(f.severity == "HIGH" and f.status == "disclosed" for f in result.flags),
                        "MEDIUM": sum(f.severity == "MEDIUM" for f in result.flags),
                        "LOW": sum(f.severity == "LOW" for f in result.flags),
                        "INFO": sum(f.severity == "INFO" for f in result.flags)} if result else {},
        "claim_verdicts": [{"id": c.id, "verdict": c.verdict} for c in result.claims] if result else [],
    }


def lint(text: str) -> list[str]:
    low = text.lower()
    return [b for b in BANNED if b.lower() in low]


def check_pack(meta: dict[str, Any], rows: list[dict[str, Any]],
               result: AuditResult | None = None) -> list[str]:
    """Client-safety and evidence consistency gate; returns list of problems."""
    problems: list[str] = []
    rendered = render_html(meta, rows, result)
    hits = lint(rendered)
    if hits:
        problems.append("Client-unsafe strings in output: " + ", ".join(hits))
    required = ("id", "organisation", "title", "country_region", "value",
                "deadline", "status", "eligibility", "route", "original_url", "confidence")
    urls = {s["id"]: s["url"] for s in (result.sources if result else [])}
    facts = {(f.lead_id, f.field): f.value for f in (result.facts if result else [])}
    highs = {f.lead_id for f in result.flags if f.severity == "HIGH" and f.status == "open"} if result else set()
    for r in rows:
        rid = lead_id_of(r.get("id", ""))
        for k in required:
            if not str(r.get(k, "")).strip():
                problems.append(f"{rid}: missing {k}")
        if not safe_url(r.get("original_url")):
            problems.append(f"{rid}: invalid original_url")
        elif result and rid in urls and urls[rid] and safe_url(r.get("original_url")) != urls[rid]:
            problems.append(f"{rid}: URL differs from verified source")
        val = str(r.get("value", ""))
        if (rid, "value") in facts and facts[(rid, "value")] == "Not stated" and re.search(r"\d{3,}", val):
            problems.append(f"{rid}: value '{val}' has no support in source")
        if rid in highs and not re.search(r"\bD\b|EXCLUDED|exclude|inaccessible", str(r.get("route", "")) + str(r.get("service_line", "")), re.I):
            problems.append(f"{rid}: HIGH-severity flag unresolved on a non-excluded client row")
    return problems


def write_pack(meta: dict[str, Any], rows: list[dict[str, Any]], out_dir: Path,
               result: AuditResult | None = None, pdf: bool = True,
               strict: bool = True) -> dict[str, Any]:
    problems = check_pack(meta, rows, result)
    if strict and problems:
        raise ValueError("Pack blocked:\n  - " + "\n  - ".join(problems))
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / "REPORT.html"
    xlsx_path = out_dir / "opportunities.xlsx"
    html_path.write_text(render_html(meta, rows, result), encoding="utf-8")
    export_xlsx(rows, xlsx_path)
    pdf_path = out_dir / "REPORT.pdf"
    made_pdf = to_pdf(html_path, pdf_path) if pdf else False
    prov = provenance(result, meta)
    (out_dir / "provenance.json").write_text(json.dumps(prov, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"html": str(html_path), "xlsx": str(xlsx_path),
            "pdf": str(pdf_path) if made_pdf else "", "lint": problems}
