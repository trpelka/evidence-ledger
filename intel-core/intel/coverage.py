"""What this tool can and cannot check, per market. Declared, never implied.

The list of markets follows the 14 languages in `profiles/source-data.md`, not a
guess about where clients are. Two of those markets are blind spots and are shown
as blind spots rather than quietly dropped: a client who cannot be checked must
be told so, in the same table where the others are sold.

Czechia and Finland are added as source markets even though neither language is
in the profile, because the registers are free and the check is cheap. They are
extras, not a redefinition of coverage.

`best` is the strongest publication verdict the *free* sources can reach. It is
derived from how many independent authorities answer, not from how much data one
source returns. Four markets can reach PASS for free; the conditions are written
into the notes, because a conditional PASS must never be sold as unconditional.
"""
from __future__ import annotations

from dataclasses import dataclass

# The 14 languages of the working profile: PL and EN native; RU, DE, ES, FR, IT,
# PT conversational; SV, NO, DA, ZH basic; NL and RO for source analysis.
PROFILE_LANGUAGES = ("pl", "en", "ru", "de", "es", "fr", "it", "pt",
                     "sv", "no", "da", "zh", "nl", "ro")

LIVE = "live"        # open JSON API, no key, official
KEY = "key"          # open API, free registration required
PORTAL = "portal"    # exists, but web/paid only - no machine access
NONE = "none"        # no usable source
BLIND = "blind"      # inaccessible from here; not the same as no demand

STATUS_NOTE = {
    LIVE: "open API, no key",
    KEY: "free key required",
    PORTAL: "web or paid only",
    NONE: "no free source",
    BLIND: "inaccessible from here",
}


@dataclass(frozen=True)
class Market:
    language: str          # ISO 639-1, per the profile
    market: str            # country
    country: str           # adapter code, "" when there is no adapter
    identifier: str        # what the collector is given
    status: str
    vat: str               # VIES / national / —
    accounts: str          # free / portal / paid / —
    contracts: str         # TED / other / —
    best: str              # strongest verdict free sources can carry
    note: str

    @property
    def machine_readable(self) -> bool:
        return self.status in (LIVE, KEY)


MARKETS: tuple[Market, ...] = (
    Market("pl", "Poland", "PL", "KRS 0000000001", LIVE, "VIES", "portal",
           "TED", "PASS",
           "court register + tax authority + VIES: three authorities, so a "
           "Polish check can be published without buying anything"),
    Market("en", "United Kingdom", "GB", "company number 09446231", KEY, "—",
           "portal", "Contracts Finder + Gazette", "HOLD",
           "Contracts Finder awards and The Gazette insolvency notices need no "
           "key, so the check runs today; add a free Companies House key for "
           "status, officers, PSC and overdue accounts, which is what lifts it "
           "to PASS when an award corroborates identity"),
    Market("en", "Ireland", "", "CRO number", PORTAL, "VIES", "portal", "TED", "—",
           "CRO extracts are paid; only the VAT check is free"),
    Market("en", "United States", "", "state registration number", PORTAL, "—",
           "portal", "SAM.gov", "—",
           "no national register: incorporation is per state and paid, so a US "
           "check is a different product"),
    Market("ru", "Russia", "", "INN/OGRN", BLIND, "—", "—", "—", "—",
           "EGRUL has no open API and sanctions rules restrict the work: "
           "declare it, do not fake it"),
    Market("de", "Germany", "", "Handelsregisternummer", PORTAL, "VIES", "portal",
           "TED", "—",
           "Handelsregister/Unternehmensregister is per-document; there is no "
           "free JSON feed, so no German report is claimed"),
    Market("es", "Spain", "", "NIF", PORTAL, "VIES", "paid", "TED", "—",
           "BORME publishes filings as PDFs; company data is sold per report"),
    Market("fr", "France", "FR", "SIREN 552032534", LIVE, "VIES", "free", "TED",
           "PASS",
           "Annuaire des Entreprises (INSEE/RNE/DGFiP) plus BODACC court filings "
           "are two independent authorities, so financials can reach HIGH; "
           "VIES is the third. If VIES returns INVALID the check is an honest "
           "HOLD, never deregistration"),
    Market("it", "Italy", "", "codice fiscale/REA", PORTAL, "VIES", "paid", "TED",
           "—",
           "Registro Imprese is a paid per-company extract"),
    Market("pt", "Portugal", "", "NIPC", PORTAL, "VIES", "paid", "TED", "—",
           "Portal da Justiça sells each certidão; no open API"),
    Market("sv", "Sweden", "", "organisationsnummer", NONE, "VIES", "paid", "TED",
           "—",
           "Bolagsverket has no free API; allabolag and similar are "
           "republishers and must not be counted as an authority"),
    Market("no", "Norway", "NO", "orgnr 923609016", LIVE, "national", "free",
           "TED", "PASS",
           "entity register plus filed accounts, with TED awards corroborating "
           "identity for companies that win public contracts; Norway is outside "
           "the EU, so no VIES"),
    Market("da", "Denmark", "DK", "CVR 24256790", LIVE, "VIES", "portal", "TED",
           "HOLD",
           "cvrapi answers but only republishes CVR, so it caps at B2; official "
           "accounts need Erhvervsstyrelsen, and the Danish CVR endpoints are "
           "unreachable from here"),
    Market("zh", "China", "", "USCC", BLIND, "—", "—", "—", "—",
           "GSXT requires a Chinese ID and captcha; treat as a blind spot and "
           "prove demand through vendor pages and job ads instead"),
    Market("nl", "Netherlands", "", "KvK number", KEY, "VIES", "paid", "TED",
           "—",
           "KvK has an API but the company data is a paid subscription"),
    Market("ro", "Romania", "", "CUI", PORTAL, "VIES", "portal", "TED", "—",
           "ONRC sells extracts; the Ministry of Finance publishes limited "
           "financial indicators for free"),

    # Outside the 14-language profile, but the source is free and good enough
    # that a client who asks for it should not be turned away.
    Market("cs", "Czechia", "CZ", "IČO 45274649", LIVE, "VIES", "portal", "TED",
           "HOLD",
           "ARES aggregates the commercial, trade and tax registers in one "
           "call; no accounts, and the three-letter core of ČEZ is too short to "
           "attribute TED awards safely, so revenue stays unverified"),
    Market("fi", "Finland", "FI", "business ID 0109862-8", LIVE, "VIES", "portal",
           "TED", "PASS",
           "PRH open data in one call with English descriptions, VIES, and TED "
           "awards that corroborate the exact legal name; filed accounts sit "
           "behind a separate service"),
)


def by_country() -> dict[str, Market]:
    return {m.country: m for m in MARKETS if m.country}


def by_language() -> dict[str, list[Market]]:
    grouped: dict[str, list[Market]] = {}
    for market in MARKETS:
        grouped.setdefault(market.language, []).append(market)
    return grouped


def validate(adapter_countries: dict[str, object]) -> list[str]:
    """Cross-check the table against the code. Returns a list of problems."""
    problems: list[str] = []
    covered = by_country()
    for code in adapter_countries:
        if code not in covered:
            problems.append(f"adapter {code} is missing from MARKETS")
        elif covered[code].status not in (LIVE, KEY):
            problems.append(f"adapter {code} is marked {covered[code].status}")
    for code, market in covered.items():
        if code not in adapter_countries:
            problems.append(f"MARKETS claims a {code} adapter that does not exist "
                            f"({market.market})")
    missing = set(PROFILE_LANGUAGES) - set(by_language())
    if missing:
        problems.append(f"profile language(s) dropped from coverage: "
                        f"{', '.join(sorted(missing))}")
    return problems


def table() -> list[list[str]]:
    """Rows for the console table: one line per market, nothing hidden."""
    rows = []
    for m in MARKETS:
        rows.append([
            m.language, m.market, m.identifier or "—",
            STATUS_NOTE[m.status], m.vat, m.accounts, m.contracts,
            m.best or "—",
        ])
    return rows
