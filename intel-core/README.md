# intel-core â€” evidence ledger, collectors and sourced assessments

The missing piece between "I collected some data" and "here is an assessment you
can pay for". Every claim is a row with a source, a language, a retrieval date, an
exact quote and an Admiralty grade. Confidence is **computed from the grades, not
asserted**, and the tool **refuses to publish** when the evidence cannot carry the
conclusion.

```
92 tests green Â· Python 3.11+ Â· stdlib only (sqlite3, urllib) Â· no API key for six markets
```

## What it does, in one run

```bash
cd intel-core
py -m intel collect --country PL --id 0000000001 --date 2026-11-16 \
    --out out/smoke-pl.md --html out/smoke-pl.html
```

```
subject  SAMPLE TRANSLATIONS SPĂ“ĹKA Z OGRANICZONÄ„ ODPOWIEDZIALNOĹšCIÄ„ (KRS 0000000001)
facts    17 from 4 source(s)
            6  KRS
            6  TED
            3  VAT whitelist
            2  VIES
ledger   17 new, 0 already recorded
verdict  PASS / risk LOW / confidence HIGH
```

That is a real run against live registers, not a fixture. Every command also
saves a **snapshot** of the collection, so a second run can be compared with the
first. The same command with a French, Norwegian, Finnish or Danish identifier
now also produces a PASS; the Czech and key-free UK checks produce a HOLD or a
REFUSE that names exactly what would lift it. A HOLD that names the missing
authority is the product; a confident paragraph hiding the gap is not.

## Collection

Seven national adapters plus two EU-wide checks and two UK key-free checks. All
free. Only the full UK check wants a free Companies House key.

| Country | Identifier | Adapter | Sources that answer |
|---|---|---|---|
| Poland | KRS | `poland.py` | KRS court register, Ministry of Finance VAT whitelist (with the company's disclosed bank accounts) |
| United Kingdom | company number + name | `uk.py`, `uk_open.py` | Companies House (with a free key), Contracts Finder awards and The Gazette insolvency notices (no key) |
| Norway | orgnr | `norway.py` | Enhetsregisteret + Regnskapsregisteret (filed accounts: revenue, result, assets, equity) |
| Denmark | CVR | `denmark.py` | cvrapi.dk (a CVR **republisher**, graded B2) |
| France | SIREN | `france.py`, `france_bodacc.py` | Annuaire des Entreprises (INSEE/RNE/DGFiP) + BODACC court filings: accounts deposits, judgments, strike-offs |
| Finland | business ID | `finland.py` | PRH YTJ v3, legal name and English descriptions |
| Czechia | IÄŚO | `czech.py` | ARES (commercial, trade and tax registers in one call) |
| EU | VAT number | `eu.py` | VIES: confirms the number **and** the registered name, with a retry on technical errors |
| EU | name + country | `eu.py` | TED award notices where the winner is this company |

`eu.py` adds VIES and TED to every EU adapter automatically. VIES is a different
authority from the tax office that fed it, TED another, BODACC another. That is
why the same claim can reach HIGH without any of them being a republisher.

### Name matching: attributing someone else's award is the worst error here

TED is searched by winner name. A fuzzy match returns other companies with
similar names, and a EUR 2m award attached to the wrong company would end the
product. So `eu.py`:

- folds diacritics (`Ĺ‚`, `Ăł`, `Ă¸`, `Ăź`) **after** lowercasing, so `SPĂ“ĹKA` and
  `SPOLKA` are one token;
- drops legal-form tokens (`sp. z o.o.`, `a.s.`, `GmbH`, `Oy`, `ASA`, â€¦);
- reads **every** language variant of `winner-name`, not just the first â€” a
  Finnish notice may carry only `fin`, and that is where "Equinor ASA" lives;
- requires the winner's country to match the market being checked, so a Swedish
  "Kesko AB" never becomes a Finnish "Kesko Oyj" and a Belgian "Danone Belux NV"
  never becomes "Danone";
- allows a one-token core only when it is at least four characters long
  ("Equinor" yes, "ÄŚEZ" no) and the country matches;
- returns nothing rather than a guess.

An award can corroborate identity only when the winner's tokens are **exactly**
the subject's tokens. That is why "Novo Nordisk Denmark A/S" can be reported as a
Danish award but cannot be used to say "Novo Nordisk A/S won it". The exact
winner name is always in the quote.

The UK parsers apply the same rule to `awardedSupplier` and to the company name
inside a Gazette insolvency notice.

### How a market gets to PASS

`PASS` needs three independent sources and at least one finding that two of them
support. That arithmetic, not search effort, decides the verdict:

| Market | Authority 1 | Authority 2 | Authority 3 | Result |
|---|---|---|---|---|
| Poland | KRS | VAT whitelist | VIES (+ TED) | PASS |
| France | Annuaire (INSEE/RNE/DGFiP) | **BODACC court filings** | VIES | PASS when VIES answers |
| Norway | Enhetsregisteret | Regnskapsregisteret | TED award | PASS when the company wins contracts |
| Finland | PRH YTJ | VIES | TED award | PASS when the company wins contracts |
| Denmark | cvrapi (B2 republisher) | VIES | TED award | PASS when the award names the exact entity |
| Czechia | ARES | VIES | â€” | HOLD |
| UK | Companies House (key) | Contracts Finder | Gazette | HOLD without the key; PASS with it when an award corroborates identity |

The BODACC workaround is the important one. Before it, France had one publisher
and could only be a HOLD. Now the DGFiP figures in the Annuaire and the court's
announcement of the same accounts deposit are two independent authorities for the
same claim, so the financials finding reaches HIGH. VIES is the third source.

Russia and China are **blind spots**: EGRUL and GSXT have no open API and GSXT
requires a Chinese identity and captcha. They are shown as blind spots, not as
"no demand". Germany, Spain, Italy, Portugal, Sweden, the Netherlands, Romania
and Ireland sell per-company extracts; no report is claimed for them without
paid register access.

### VIES is not a lie detector

On 2026-11-16 VIES returned `INVALID` for `FR27552032534`, a number the French
register itself publishes for Danone, then `VALID` for the same number hours
later. The adapter now retries a technical error and retries a plain `INVALID`
once, and writes the number of attempts into the quote. When the answer is still
negative it is a **note about the check**, kind `unverified`, never "deregistered"
and never a subject-risk hit:

- `valid` + matching name â†’ independent confirmation of identity (`CLAIM_EXISTS`);
- `valid` + unrelated name â†’ the number belongs to another company â†’ **adverse**;
- `invalid` â†’ the check did not confirm it â†’ note, subject risk untouched.

The same logic applies to the Polish whitelist: a NIP registered to a different
name is adverse, because the identifier is wrong or borrowed.

## Assessment output: two verdicts, never one

`PASS` answers "may this document be published?" It does **not** answer "is the
subject safe to deal with?". Those are different questions, and collapsing them
is how due-diligence reports become misleading.

- **Publication** â€” `PASS` / `HOLD` / `REFUSE`, computed from source grades.
- **Subject risk** â€” `LOW` / `MEDIUM` / `HIGH`, computed from what the findings
  contain (`discrepancy`, `adverse`). A well-evidenced report on a company with a
  contradiction is `PASS / MEDIUM`, not `FAIL`.

| File | Publication | Subject risk | What it shows |
|---|---|---|---|
| `out/smoke-pl.html` | **PASS** | LOW | Poland live: 17 facts, 4 authorities, HIGH confidence |
| `out/smoke-fr.html` | **PASS** | LOW | France live: DGFiP figures plus BODACC court filings |
| `out/smoke-no.html` | **PASS** | LOW | Norway live: identity, filed accounts, one TED award |
| `out/smoke-fi.html` | **PASS** | LOW | Finland live: PRH, VIES and four TED awards under the exact legal name |
| `out/smoke-dk.html` | **PASS** | LOW | Denmark live: three sources, one of them a declared republisher |
| `out/smoke-cz.html` | HOLD | LOW | Czechia live: ARES + VIES, no third authority |
| `out/smoke-gb.html` | REFUSE | LOW | UK without a key and without an indexed award: no facts, no pretence |
| `out/smoke-pl-changes.md` | â€” | â€” | Monthly monitoring output: two real collections, no changes |
| `out/sample.html` | PASS | MEDIUM | hand-built check with a material discrepancy between website and register |
| `out/refusal.md` | REFUSE | â€” | one fact, grade D4, single source: not publishable at any price |

The HOLD document lists exactly what would lift it. That list *is* the next client
conversation: "one more independent authority and this becomes a HIGH-confidence
finding."

## Grading

Admiralty convention, written as a two-character code:

| Reliability | | Credibility | |
|---|---|---|---|
| A | completely reliable | 1 | confirmed by other sources |
| B | usually reliable | 2 | probably true |
| C | fairly reliable | 3 | possibly true |
| D | not usually reliable | 4 | doubtful |
| E | unreliable | 5 | improbable |
| F | cannot be judged | 6 | cannot be judged |

Confidence per finding:

- **HIGH** â€” best grade B2 or better **and** at least two independent sources
- **MODERATE** â€” best grade C3 or better
- **LOW** â€” anything else, and labelled as such in the document

Assessment verdict:

- **PASS** â€” at least one HIGH finding and three independent sources
- **HOLD** â€” publishable but not corroborated; the document says so in the first line
- **REFUSE** â€” fewer than two sources, or nothing better than C3

## Evaluation: deterministic checks first, no second agent

`py -m intel verify --subject "â€¦"` answers the questions a reader would ask, using
rules rather than a model:

| Code | Level | What it catches |
|---|---|---|
| `NO_EVIDENCE` | blocker | nothing recorded for the subject |
| `EMPTY_QUOTE` | blocker | a claim with no verbatim quote |
| `NOT_EVIDENCE` | blocker | the "quote" just repeats the claim |
| `NO_URL` | blocker | a fact nobody can open |
| `NO_DATE` | blocker | no retrieval date |
| `FUTURE_DATE` | blocker | a source read after today (one issue, not one per row) |
| `CONTRADICTION` | blocker | two sources disagree on the same amount by more than 1% |
| `WEAK_SOURCE` | warning | nothing better than D supports the claim |
| `REUSED_EVIDENCE` | warning | one passage cited for several different claims |
| `SINGLE_SOURCE` | note | the claim rests on one authority â€” the reason a HOLD is a HOLD |

Three design rules keep this honest:

1. **It cannot change a verdict.** `verify` returns issues; `assess` alone decides
   publishability. A blocker stops a bad document earlier, it never upgrades one.
2. **Amounts are compared only when unambiguous.** Only currency-adjacent
   numbers, one per source, same currency. Workforce size is not compared at all,
   because France reports an INSEE band (`42`) and Norway a headcount (`21182`).
   A silent skip beats a false accusation.
3. **Numbers are parsed in both conventions.** `5000,00` and `5,000.00`, and
   `5.976.872.600` and `5,976,872,600`, all read the same.

`verify` exits **1** when a blocker is present, so a pipeline can stop on it, and
**0** when only notes and warnings remain.

### Why there is no separate evaluation agent

A second LLM agent would be a second opinion that cannot be audited: it would
disagree with itself between runs, and a client cannot check why. The semantics
that need judgement â€” "the site says 35 years, the register says the company was
incorporated in 2021" â€” are already handled by putting the conflicting rows side
by side and letting `assess` call it a `discrepancy`.

If a model is added later, it may only read the rendered document and append
**flags** ("this quote may not support this claim"). Non-negotiable constraints:
grade **D**, kind `flag`, append-only, no write access to existing rows, no
verdict authority, one flag per line for a human to accept or reject. That is a
review checklist, not an agent.

## Monitoring: the renewal product

Every `collect` stores a snapshot of exactly what the sources returned. Compare
two of them:

```bash
py -m intel --db data/samples.db diff \
    --subject "SAMPLE TRANSLATIONS SPĂ“ĹKA Z OGRANICZONÄ„ ODPOWIEDZIALNOĹšCIÄ„ (KRS 0000000001)" \
    --since 2026-11-01 --out out/changes.md
```

The report lists facts **added**, facts **no longer returned** and facts whose
**quote changed** (an officer resignation, an accounts status flip, a VAT note
becoming a validation). It never interprets a change: the two dated quotes are
shown side by side and the reader decides. Absence of a notice is never sold as
"no insolvency".

This is what makes a monthly subscription possible: the same engine, re-run,
with a one-page answer to "what changed since last month?".

## Why a buyer cares

The document answers the four questions a diligence reader actually asks, in
order, and in the order they will check:

1. What do you conclude?
2. How sure are you, and why that number?
3. Show me the sentence, in the original language, and its date.
4. What would make you wrong?

The fourth section is the one competitors leave out, and it is the one that gets
you invited back. Unlike a credit score, every line here has a URL you can open
and a date you can check.

## Selling it

`demand-agent` rejected "company data enrichment / registry" as a commercial
topic: one named buyer, two awards, no supplier names. Nobody visibly buys a
standalone verification report, so **the report is an evidence annex, not the
headline product**. Sell what the demand data proves is bought — localisation
(275 buyers, median €317,782), market intelligence (66 buyers, €150,000) — and
attach this evidence layer to the bid. `SELL.md` has the route plan and the
30-day test with kill criteria.

| Product | Price | What is delivered | Why it sells |
|---|---|---|---|
| Company verification report â€” Poland | â‚¬290 | KRS + VAT + VIES + TED, markdown and printable HTML, 3-day delivery | Cross-border and procurement history, not a credit score |
| Cross-border pack (5 reports) | â‚¬1,250 | any five of PL, FR, NO, FI, DK, each with its own evidence register | One buyer verifying a supply chain across markets |
| Monthly monitoring | â‚¬180/month | re-collection plus a dated change report | New awards, officer changes, overdue filings, VAT status flips |

Position â‚¬290 against Creditsafe/D&B on **auditability**, not on scoring: each
claim has an exact source URL, retrieval date, original-language quote and grade,
plus a section naming what would change the conclusion. A HOLD is delivered with
the missing authority named, which is a reason to come back, not a defect.

Route to buyer: tender portals (the notice is the proof of spend), Upwork Project
Catalog and the existing ProZ reputation, then data vendors via published contact
forms — not the LinkedIn feed. Contact forms are allowed; cold B2B email is not
(PKE art. 398). No investigation of individuals; company officers appear only as
registry facts, without birth dates. This is an open-source check, not legal, tax
or criminal-record advice.

## CSV format

```csv
subject,claim,source_name,source_url,retrieved_at,language,reliability,credibility,quote,kind
```

`kind` is free text (`registry`, `financial`, `vat`, `award`, `adverse`,
`discrepancy`, `notice`, `press`, `flag`). Quote the verbatim sentence â€” it is
what the client checks.

## What is deliberately not here

- **PDF.** HTML prints cleanly and keeps the tables intact. Add a renderer when a
  client asks for one.
- **Language detection.** `language` is declared per fact. Guessing it would
  undermine the one field a reader can verify at a glance.
- **PDF-only financial statements.** Polish, Danish and Czech accounts are filed
  as PDFs in the register portals, not in the APIs, so those collectors declare
  no revenue rather than estimating one.
- **A US adapter.** Incorporation is per state and paid; a US check is a different
  product, not another endpoint.
- **Russian and Chinese coverage.** Declared blind spots. Prove demand through
  vendor pages and job ads instead of pretending the register exists.

