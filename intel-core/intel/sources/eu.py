"""EU-wide sources: VIES for VAT, TED for public contract awards.

These two are what turn a national register record into a cross-border check.
VIES is a different authority from the tax office that fed it, and TED is a
different authority again, so the same claim can reach HIGH without any of them
being a republisher.

The TED search is deliberately narrow. A fuzzy name search alone returns other
companies with similar names, and attributing someone else's EUR 2m award to your
subject is the single worst error this product could make. So: strip legal-form
tokens from both sides, require the remaining name to be identical, and require
the winner's country to match the market being checked. If in doubt, report less.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from . import http
from .base import (
    CLAIM_CONTRACTS,
    CLAIM_EXISTS,
    CLAIM_VAT,
    CLAIM_VAT_OTHER_ENTITY,
    CLAIM_VAT_UNCONFIRMED,
    Hit,
    SourceError,
    quote_fields,
)

VIES_URL = "https://ec.europa.eu/taxation_customs/vies/rest-api/ms/{cc}/vat/{number}"
TED_URL = "https://api.ted.europa.eu/v3/notices/search"
TED_FIELDS = [
    "publication-number", "notice-title", "buyer-name", "winner-name",
    "winner-country", "result-value-notice", "total-value", "total-value-cur",
    "publication-date", "notice-type",
]
# EU member states plus Northern Ireland (XI). Norway, the UK and Switzerland are
# not in VIES; asking would return a misleading "invalid".
VIES_COUNTRIES = frozenset({
    "AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "EL", "ES", "FI", "FR",
    "HR", "HU", "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PL", "PT", "RO",
    "SE", "SI", "SK", "XI",
})

# Legal-form tokens carry no identity: "Sample Translations Sp. z o.o." and
# "Sample Translations" are the same name in two spellings. Both the abbreviated
# and the spelled-out form of each form must be here, because registers and VIES
# disagree about which one to publish.
LEGAL_TOKENS = frozenset({
    "sp", "spolka", "spolecnost", "spol", "z", "o", "a", "s", "sa", "sas",
    "sarl", "sasu", "eurl", "snc", "sca", "srl", "spa", "bv", "nv", "gmbh",
    "ug", "ag", "kg", "kgaa", "ltd", "limited", "plc", "llp", "lp", "inc",
    "corp", "oy", "oyj", "ab", "aps", "as", "asa", "kft", "zrt", "nyrt", "doo",
    "sro", "lda", "unipessoal", "slu", "sll", "pte", "odpowiedzialnoscia",
    "ograniczona", "akcyjna", "komandytowa", "jawna", "partnerska",
})

# Letters that survive Unicode folding differently per country's keyboard.
_FOLD = str.maketrans({"ł": "l", "ø": "o", "æ": "ae", "đ": "d", "ß": "ss",
                       "ı": "i", "þ": "th", "ð": "d"})


def fold(text: str) -> str:
    """Lowercase and strip diacritics, so SPÓŁKA and SPOLKA are the same token."""
    text = (text or "").lower().translate(_FOLD)
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def name_tokens(name: str) -> list[str]:
    return [t for t in re.sub(r"[^\w\s]", " ", fold(name)).split()
            if t not in LEGAL_TOKENS]


def same_name(left: str, right: str) -> bool:
    """True when two spellings of a company name identify the same company.

    Deliberately strict: the first distinctive token must agree and the shorter
    name must be contained in the longer one with at most two extra tokens. A
    looser rule would let "Sample Translations" absorb someone else's award, and a
    one-token core only matches a one-token core.
    """
    a, b = name_tokens(left), name_tokens(right)
    if not a or not b:
        return False
    if a == b:
        return True
    if len(a) < 2 or len(b) < 2:
        return False
    if a[0] != b[0]:
        return False
    short, long = sorted((a, b), key=len)
    if not set(short) <= set(long):
        return False
    return len(long) - len(short) <= 2


def unrelated_names(left: str, right: str) -> bool:
    """True only when two names share nothing - safe to report as a mismatch."""
    a, b = name_tokens(left), name_tokens(right)
    return len(a) >= 2 and len(b) >= 2 and not set(a) & set(b)


def _text(value: Any, prefer: tuple[str, ...] = ("eng",)) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in prefer:
            entry = value.get(key)
            if isinstance(entry, list) and entry:
                return str(entry[0])
            if isinstance(entry, str) and entry:
                return entry
        for _, entry in sorted(value.items()):
            return _text(entry, prefer)
    if isinstance(value, list) and value:
        return str(value[0])
    return ""


def all_texts(value: Any) -> list[str]:
    """Every string in a TED field, in every language variant it arrived in.

    `winner-name` is a dict of language -> list of names, and the language keys
    differ per notice (a Finnish notice may only carry `fin`). Reading the first
    entry of the first language silently drops the name that matches.
    """
    found: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, str):
            if node.strip():
                found.append(node)
        elif isinstance(node, dict):
            for key in sorted(node):
                walk(node[key])
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(value)
    return found


def exact_name(left: str, right: str) -> bool:
    """The same distinctive tokens, with no extra word on either side.

    Used only to corroborate identity from an award. Attributing an award allows a
    one- or two-token suffix ("Sample Translations" -> "Sample Translations Sp. z
    o.o."), but saying "this register entry and this award are the same legal
    person" requires the names to reduce to the same tokens, so a subsidiary
    ("Novo Nordisk Denmark A/S") cannot corroborate its parent's identity.
    """
    a, b = name_tokens(left), name_tokens(right)
    return bool(a) and len(a) == len(b) and set(a) == set(b)


# VIES answers "INVALID" both for a genuinely deregistered number and when the
# member state behind it is down. These codes mean the service, not the trader.
TECHNICAL_ERRORS = frozenset({
    "MS_UNAVAILABLE", "MS_MAX_CONCURRENT_REQ", "GENERAL", "TIMEOUT",
    "SERVICE_UNAVAILABLE", "GLOBAL_MAX_CONCURRENT_REQ",
})


def vies(vat: str, *, subject_name: str = "", client=http.get_json,
         attempts: int = 3) -> list[Hit]:
    """VAT number as country code + digits, e.g. PL0000000001.

    When the member state also returns the trader's registered name, that is an
    independent confirmation of identity - or, if the names share nothing, a
    finding that the VAT number belongs to somebody else. Both outcomes matter
    and both are reported.

    A technical failure is retried, because it is the service and not the trader.
    A plain `INVALID` is retried once: France is known to answer INVALID for a
    number its own register publishes and VALID later (2026-11-16), so one retry
    catches a transient state without pretending the answer is deterministic.
    The number of attempts is written into the quote.
    """
    match = re.fullmatch(r"([A-Z]{2})([0-9A-Z]+)", vat.replace(" ", "").upper())
    if not match:
        raise SourceError(f"VIES: cannot parse VAT number {vat!r}")
    cc, number = match.groups()
    if cc not in VIES_COUNTRIES:
        raise SourceError(f"VIES: {cc} is not a VIES member state")

    raw: dict[str, Any] = {}
    checked_attempts = 0
    for _ in range(max(1, attempts)):
        checked_attempts += 1
        raw = client(VIES_URL.format(cc=cc, number=number))
        if bool(raw.get("valid") if "valid" in raw else raw.get("isValid")):
            break
        error = str(raw.get("userError", "")).upper()
        if error in TECHNICAL_ERRORS:
            continue          # the member state did not answer: try again
        if checked_attempts >= 2:
            break             # a plain INVALID: one retry is enough
    valid = bool(raw.get("valid") if "valid" in raw else raw.get("isValid"))
    url = "https://ec.europa.eu/taxation_customs/vies/#/vat-validation"
    checked = str(raw.get("requestDate", ""))[:10]
    registered = str(raw.get("name", "")).strip()
    if registered in {"---", ""}:
        registered = ""

    if not valid:
        # "VIES did not confirm" is not "the number is deregistered". The national
        # service behind VIES goes down: France answered INVALID for a number the
        # French register publishes, then VALID for the same number hours later
        # (2026-11-16). It is a note about the check, not a finding about the
        # company, so it never raises subject risk.
        return [Hit(
            claim=CLAIM_VAT_UNCONFIRMED, source_name="VIES", source_url=url,
            quote=quote_fields(("countryCode", raw.get("countryCode", cc)),
                               ("vatNumber", raw.get("vatNumber", number)),
                               ("valid", False),
                               ("userError", raw.get("userError")),
                               ("requestDate", checked), ("attempts", checked_attempts)),
            reliability="A", credibility=3, language="en", kind="unverified",
        )]

    hits = [Hit(
        claim=CLAIM_VAT, source_name="VIES", source_url=url,
        quote=quote_fields(("countryCode", raw.get("countryCode", cc)),
                           ("vatNumber", raw.get("vatNumber", number)),
                           ("valid", True),
                           ("name", registered),
                           ("requestDate", checked), ("attempts", checked_attempts)),
        reliability="A", credibility=2, language="en", kind="vat",
    )]

    if registered and subject_name:
        if same_name(registered, subject_name):
            hits.append(Hit(
                claim=CLAIM_EXISTS, source_name="VIES", source_url=url,
                quote=quote_fields(("registered name", registered),
                                   ("address", str(raw.get("address", "")).replace("\n", ", ")),
                                   ("requestDate", checked), ("attempts", checked_attempts)),
                reliability="A", credibility=2, language="en", kind="registry",
            ))
        elif unrelated_names(registered, subject_name):
            hits.append(Hit(
                claim=CLAIM_VAT_OTHER_ENTITY, source_name="VIES", source_url=url,
                quote=quote_fields(("VAT number", vat),
                                   ("registered name", registered),
                                   ("checked company", subject_name),
                                   ("requestDate", checked), ("attempts", checked_attempts)),
                reliability="A", credibility=1, language="en", kind="adverse",
            ))
    return hits


# A one-token core is searchable only when it is long enough to mean something:
# "equinor" identifies a company, "cez" (three letters) does not. The country
# filter is mandatory for those names, so a Swedish "Kesko AB" cannot be read as
# a Finnish "Kesko Oyj" and a Belgian "Danone Belux NV" cannot be read as "Danone".
MIN_SINGLE_TOKEN = 4


def ted(name: str, iso3: str, *, client=http.post_json, limit: int = 5) -> list[Hit]:
    """Award notices naming this company as winner. Empty beats a wrong match."""
    wanted = name_tokens(name)
    if not wanted:
        return []
    single = len(wanted) == 1
    if single and (len(wanted[0]) < MIN_SINGLE_TOKEN or not iso3):
        return []

    query = f'winner-name~"{" ".join(wanted)}"'
    raw = client(TED_URL, {
        "query": query,
        "fields": TED_FIELDS,
        "limit": 50,
        "page": 1,
    })
    notices = (raw or {}).get("notices") or []

    matched: list[tuple[float, str, dict[str, Any]]] = []
    for notice in notices:
        countries = notice.get("winner-country") or []
        if isinstance(countries, str):
            countries = [countries]
        if iso3 and iso3 not in countries:
            continue
        winner = ""
        for candidate in all_texts(notice.get("winner-name")):
            if same_name(candidate, name):
                winner = candidate
                break
        if not winner:
            continue
        value = notice.get("total-value")
        if value is None:
            try:
                value = float(notice.get("result-value-notice") or 0)
            except (TypeError, ValueError):
                value = 0.0
        matched.append((float(value or 0), winner, notice))

    matched.sort(key=lambda row: row[0], reverse=True)
    hits: list[Hit] = []
    identity_added = False
    for _, winner, notice in matched[:limit]:
        number = notice.get("publication-number", "")
        currency = _text(notice.get("total-value-cur"))
        value = notice.get("total-value")
        if value is None:
            value = notice.get("result-value-notice")
        published = str(notice.get("publication-date", ""))[:10]
        hits.append(Hit(
            claim=CLAIM_CONTRACTS, source_name="TED",
            source_url=f"https://ted.europa.eu/en/notice/-/detail/{number}",
            quote=quote_fields(
                ("publication-number", number),
                ("buyer", _text(notice.get("buyer-name"))),
                ("winner", winner),
                ("value", f"{value} {currency}".strip() if value else None),
                ("publication-date", published),
                ("title", _text(notice.get("notice-title"))[:160]),
            ),
            reliability="A", credibility=1, language="en", kind="award",
        ))
        # An award to the exact same legal name in the exact same country is also
        # independent evidence that the entity exists and was trading. The quote
        # is deliberately different from the award's, so `verify` does not flag
        # one passage as evidence for two claims.
        if not identity_added and exact_name(winner, name):
            identity_added = True
            hits.append(Hit(
                claim=CLAIM_EXISTS, source_name="TED",
                source_url=f"https://ted.europa.eu/en/notice/-/detail/{number}",
                quote=quote_fields(
                    ("named as winner", winner),
                    ("checked entity", name),
                    ("winner-country", iso3),
                    ("publication-number", number),
                    ("publication-date", published),
                ),
                reliability="A", credibility=2, language="en", kind="registry",
            ))
    return hits
