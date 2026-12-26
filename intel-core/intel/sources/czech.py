"""Czechia: ARES, the state aggregate of the commercial, trade and tax registers.

Free, no key, one call. Gives identity, address, legal form, incorporation,
dissolution, the VAT registration state and the classification of activities.

Not available here: accounts. Czech financial statements are filed in the
collection of documents on justice.cz and are not part of ARES, so a Czech check
declares no revenue.
"""
from __future__ import annotations

from typing import Any

from . import http
from .base import (
    CLAIM_DISSOLVED,
    CLAIM_EXISTS,
    CLAIM_INCORPORATED,
    CLAIM_LEGAL_FORM,
    CLAIM_OFFICE,
    CLAIM_VAT_REGISTERED,
    CollectResult,
    Hit,
    SourceError,
    quote_fields,
)

COUNTRY = "CZ"
NAME = "Czechia"
ID_LABEL = "IČO"
ISO3 = "CZE"
VIES = True

ARES_URL = "https://ares.gov.cz/ekonomicke-subjekty-v-be/rest/ekonomicke-subjekty/{id}"
SOURCE = "ARES"


def parse_subject(ico: str, raw: dict[str, Any]) -> tuple[str, list[Hit]]:
    name = (raw or {}).get("obchodniJmeno", "")
    if not name:
        raise SourceError(f"ARES {ico}: response has no name")

    url = ARES_URL.format(id=ico)
    hits = [Hit(
        claim=CLAIM_EXISTS, source_name=SOURCE, source_url=url,
        quote=quote_fields(
            ("obchodniJmeno", name),
            ("ico", raw.get("ico", ico)),
            ("datumVzniku", raw.get("datumVzniku")),
            ("datumZaniku", raw.get("datumZaniku")),
            ("stavZdrojeVr", (raw.get("seznamRegistraci") or {}).get("stavZdrojeVr")),
        ),
        reliability="A", credibility=1, language="cs", kind="registry",
    )]

    if raw.get("datumVzniku"):
        hits.append(Hit(
            claim=CLAIM_INCORPORATED, source_name=SOURCE, source_url=url,
            quote=quote_fields(("datumVzniku", raw["datumVzniku"]),
                               ("datumAktualizace", raw.get("datumAktualizace"))),
            reliability="A", credibility=1, language="cs", kind="registry",
        ))

    address = (raw.get("sidlo") or {}).get("textovaAdresa", "")
    if address:
        hits.append(Hit(
            claim=CLAIM_OFFICE, source_name=SOURCE, source_url=url,
            quote=quote_fields(("sídlo", address)),
            reliability="A", credibility=1, language="cs", kind="registry",
        ))

    form = raw.get("pravniFormaRos") or raw.get("pravniForma")
    if form:
        hits.append(Hit(
            claim=CLAIM_LEGAL_FORM, source_name=SOURCE, source_url=url,
            quote=quote_fields(("právní forma", form), ("kód", raw.get("pravniForma"))),
            reliability="A", credibility=1, language="cs", kind="registry",
        ))

    registrations = raw.get("seznamRegistraci") or {}
    vat_state = registrations.get("stavZdrojeDph")
    if vat_state:
        active = vat_state == "AKTIVNI"
        hits.append(Hit(
            claim=CLAIM_VAT_REGISTERED, source_name=SOURCE, source_url=url,
            quote=quote_fields(("stavZdrojeDph", vat_state), ("DIČ", raw.get("dic"))),
            reliability="A", credibility=1, language="cs",
            kind="vat" if active else "adverse",
        ))

    if raw.get("datumZaniku"):
        hits.append(Hit(
            claim=CLAIM_DISSOLVED, source_name=SOURCE, source_url=url,
            quote=quote_fields(("datumZaniku", raw["datumZaniku"]), ("obchodniJmeno", name)),
            reliability="A", credibility=1, language="cs", kind="adverse",
        ))

    return name, hits


def collect(identifier: str, *, client=http.get_json, **_ignored: Any) -> CollectResult:
    ico = "".join(ch for ch in identifier if ch.isdigit()).zfill(8)
    try:
        raw = client(ARES_URL.format(id=ico))
    except SourceError as exc:
        raise SourceError(f"ARES {ico}: {exc}") from exc

    name, hits = parse_subject(ico, raw)
    result = CollectResult(subject=f"{name} (IČO {ico})", name=name)
    for hit in hits:
        result.add(hit)
    if raw.get("dic"):
        result.vat = raw["dic"].replace(" ", "")
    return result
