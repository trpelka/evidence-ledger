[![tests](https://github.com/trpelka/evidence-ledger/actions/workflows/tests.yml/badge.svg)](https://github.com/trpelka/evidence-ledger/actions/workflows/tests.yml)

# evidence-ledger

Two complementary, evidence-first tools in one place. Both are stdlib-only on
the collection/verification path, deterministic, and refuse to publish a claim
that the source text does not carry.

| Folder | Job | Tests |
|---|---|---|
| `intel-core/` | Collect a named company from public registers (KRS, VAT whitelist, VIES, TED, BODACC, Companies House, Brreg, PRH, ARES, cvrapi), store a quoted evidence ledger with Admiralty grades, compute confidence, and diff two dated collections. | 92 pytest tests |
| `proofdesk/` | Fetch-agnostic claim checker: audit drafted rows against exact source text, enforce the disclosure-aware gate, build a token-minimised evidence packet, diff ledgers, and emit a client pack. | 18 unittest tests |

## The pipeline

```
intel-core collect   ->  quoted evidence ledger + snapshot
        |
proofdesk audit      ->  quote-backed claim check + blocking flags
        |
proofdesk packet     ->  token-minimised evidence for human/LLM review
        |
proofdesk pack       ->  client-ready XLSX + HTML/PDF + provenance
```

`intel-core` answers *"what do the official sources actually say about this
entity, and did it change?"* `proofdesk` answers *"is every sentence I drafted
supported by the source I archived?"* Neither asserts confidence from vibes:
confidence is arithmetic over source grades, and unverified rows stay visible.

## Quick start

```powershell
cd intel-core
py -m pytest tests -q
py -m intel collect --country PL --id 0000000001 --date 2026-11-16 `
    --out out/smoke-pl.md --html out/smoke-pl.html
py -m intel diff --subject "SAMPLE TRANSLATIONS SP. Z O.O."

cd ../proofdesk
py -m unittest discover -s tests -q
py -m proofdesk audit --bundle tests/fixtures/draft_bundle.json --strict `
    --ledger ledger.jsonl
py -m proofdesk packet --bundle tests/fixtures/final_bundle.json --out EVIDENCE_PACKET.md
```

`proofdesk/tests/fixtures/` contains two fully synthetic bundles with invented
buyers, references and `example.org` URLs. No real client, buyer, notice or
case file is included anywhere in this repository.

## Boundaries

- Public sources only; no login/paywall/CAPTCHA bypass, no private-data storage.
- Russia and China are declared blind spots (EGRUL / GSXT have no open API),
  not "no findings". Germany, Spain, Italy, Portugal, Sweden, Netherlands,
  Romania and Ireland require paid register extracts; no report is claimed for
  them without one.
- `PASS` is a publication verdict, not "safe to deal with"; subject risk is
  separate. `HOLD` and `REFUSE` name what would lift them.
- Polish law: PKE art. 398 blocks cold B2B email. This is research tooling, not
  an outreach tool, and not legal or tax advice.

See `intel-core/README.md` and `proofdesk/README.md` for full schemas, grading
tables and rule lists.
