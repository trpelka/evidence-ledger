# ProofDesk

**Fetch-agnostic claim checker, evidence ledger and client-pack generator for public-source research.**

Existing discovery tools collect notices. ProofDesk sits *after* them: it checks every drafted claim against the exact source text, enforces the evidence rules mechanically, and emits a client-ready pack — or blocks the pack before a bad claim goes out under your name.

- **Fetch-agnostic:** accepts original HTML, official API JSON, tender PDFs, or text pasted from a portal that blocked access. No fetching happens unless `--fetch` is passed.
- **Deterministic core:** no API key, no LLM tokens for clean items. Optional LLM adapter is called *only* with a sliced packet of flagged leads.
- **Token-saving:** `packet` emits only the source spans around extracted facts and claim quotes (typically 60–85% of a full notice removed); `audit` prints a compact brief by default.
- **Disclosure-aware gate:** source conflicts (deadline timezone clashes, CQS vs QCBS, unstated duration) pass only if explicitly disclosed in the client row; invented values, inferred participation rights, omitted mandatory annexes and missed eligibility exclusions always block.

## Install

Python 3.10+. No new dependencies beyond `requests` (optional fetch), `beautifulsoup4` (HTML), `pypdf` (PDF), `openpyxl` (XLSX). PDF via Microsoft Edge headless if installed.

```powershell
cd proofdesk
py -m unittest discover -s tests -q
```

## Input: one JSON bundle

```json
{
  "report": { "client": "Acme", "title": "…", "subtitle": "…", "scope": ["…"], "sections": [] },
  "rows": [ { "id": "L-01", "organisation": "…", "title": "…", "value": "Not stated", "deadline": "…",
              "status": "…", "eligibility": "…", "route": "…", "original_url": "https://…",
              "retrieved": "2026-12-25", "relevance": "…", "confidence": "A1 …",
              "service_line": "…", "country_region": "…", "prime_contractor": "—" } ],
  "sources": [ { "id": "L-01", "lead_id": "L-01", "kind": "html", "grade": "A1",
                 "url": "https://…", "text": "…" } ],
  "claims": [ { "id": "L-01.deadline", "lead_id": "L-01", "field": "deadline",
                "assertion": "11 Feb 2027 14:00 CET", "quote": "Deadline: 11 Feb 2027 14:00 CET",
                "mode": "quote" } ]
}
```

`sources[].text` is the ground truth; `sources[].file` (relative path to HTML/JSON/PDF/TXT) and `sources[].url` (with `--fetch`) are also accepted. Row IDs may be qualified (`SY-03 / DEMO-03`); the lead prefix before `/` links rows, claims and sources.

## Commands

```powershell
# Audit + compact brief; --strict exits 2 on any blocking flag or bad claim
py -m proofdesk audit --bundle tests/fixtures/draft_bundle.json --strict --ledger ledger.jsonl

# Token-minimised evidence packet to paste to an LLM (or pipe to a model of choice)
py -m proofdesk packet --bundle tests/fixtures/final_bundle.json --out EVIDENCE_PACKET.md

# Compare last two ledger runs (new / resolved flags, source hash changes, claim verdict changes)
py -m proofdesk diff --ledger ledger.jsonl

# Client pack: 15-column XLSX + 1-page A4 landscape HTML/PDF + provenance.json
py -m proofdesk pack --bundle tests/fixtures/final_bundle.json --out out/

# Whole agent: audit -> ledger -> packet -> optional LLM on flagged leads -> gate -> pack
py -m proofdesk agent --bundle tests/fixtures/final_bundle.json --out out/ --ledger ledger.jsonl

# Optional OpenAI-compatible review (only flagged leads are sent)
py -m proofdesk agent --bundle b.json --out out/ --llm-url https://…/v1/chat/completions --llm-model … --llm-key …

# Seed a bundle from any candidate CSV; all leads stay A3/HOLD
py -m proofdesk seed --csv run1.csv --out bundle.json --client "Acme"

# Re-lint an existing pack folder and check client-safe output
py -m proofdesk verify --out out/ --ledger ledger.jsonl
py -m proofdesk lint --file out/REPORT.html
```

## Rules (all quote-backed)

| Rule | Detects | Severity |
|---|---|---|
| R01 | Conflicting closing times/timezones for the same date | HIGH (disclosable) |
| R02 / R03 | Multiple / missing submission deadlines | MEDIUM |
| R04 / R05 | Value not stated / value asserted without source support | INFO / HIGH |
| R06 | Consortium/JV/subcontract permission inferred from a form or annex | HIGH |
| R07 | Participation form listed without explicit rules | MEDIUM |
| R08 | Mandatory annex or signed submission omitted from draft | HIGH |
| R09 | Selection method conflict across two sources (e.g. CQS vs QCBS) | HIGH (disclosable) |
| R10 / R11 | Insurance panel or licensed-audit bar not excluded | HIGH |
| R12 | Capacity-building framed as direct service delivery | MEDIUM |
| R13 | Sanctions / payment-licensing exposure | MEDIUM |
| R14 | Framework duration stated without evidence | MEDIUM |
| R15 | Source unavailable (unfetched) | HIGH |

## Evidence grades

- **A1** — verified against the original notice / official notice record.
- **A2** — official index or API screen only; never the sole basis for a shortlisted claim.
- **A3 — HOLD** — blocking flag unresolved; pack generator refuses to emit a client row.

## Client safety

`pack.lint` and `verify` reject internal strings (repo/tool names, script filenames, working files, handover notes, ledger run IDs) and block unresolved high-severity flags on non-excluded rows. Nothing is ever sent by the tool: review and delivery stay human.

## Synthetic fixtures

`tests/fixtures/` holds two fully synthetic, self-contained bundles with
invented buyers, references and `example.org` URLs. They pin the rule engine
without including any real client, buyer or notice:

- `draft_bundle.json` — faulty first draft; `--strict` catches the invented
  value, conflicting deadlines, omitted mandatory annexes, inferred
  consortium rights, insurance exclusion and method conflict.
- `final_bundle.json` — corrected six-entry set; passes `--strict` with all
  six leads at A1, 0 blocking flags and 4 grounded claims.

To check your own data, build a JSON bundle following the input schema above
(or `py -m proofdesk seed --csv candidates.csv --out bundle.json`).
