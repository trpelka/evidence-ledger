# VeriTrace example bundles

Self-contained demonstration derived from the 24 Dec 2026 verification of six live public notices. `sources[].text` holds faithfully condensed **excerpts** of the verified notice text (kind `excerpt`), with the real public URLs; it is not a raw HTML capture. In production, paste full notice text, a PDF, an API JSON record, or use `--fetch`.

```powershell
cd proofdesk
py -m proofdesk audit --bundle examples/veritrace/draft_bundle.json --strict
py -m proofdesk agent --bundle examples/veritrace/final_bundle.json --out out-demo
py -m proofdesk verify --out out-demo --ledger examples/veritrace/ledger.jsonl
```

## What the draft audit catches

| Lead | Issue in first draft | Rule |
|---|---|---|
| VT-01 | Invented `EUR 250,000` where the notice states no value | R05 + claim UNSUPPORTED |
| VT-02 | Capacity-building framed as direct monitoring service delivery | R12 |
| VT-03 | UNGM header `23:59 GMT+2` vs body `23:00 Cairo time` collapsed to one time | R01 + claim FLAGGED |
| VT-03 | "Consortium permitted under Annex G" inferred from a form listing | R06 + claim FLAGGED |
| VT-03 | Mandatory Annex A Letter of Intent and Annex B Confidentiality Undertaking omitted | R08 |
| VT-04 | £40m FCA-registered reinsurer panel treated as route A instead of excluded | R10 + claim UNSUPPORTED |
| VT-05 | Body `CQS` vs World Bank API `QCBS` reported as settled | R09 + claim FLAGGED |
| VT-06 | `3 years` framework duration invented | claim UNSUPPORTED + R14 |

The corrected `final_bundle.json` discloses the VT-03 deadline conflict and VT-05 method discrepancy rather than silently choosing one, states "duration not stated" for VT-06, and excludes VT-04 — so all six leads grade A1 with zero blocking flags.
