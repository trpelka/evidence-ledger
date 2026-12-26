"""Norway: Enhetsregisteret (entity register) and Regnskapsregisteret (accounts).

The best free pair in Europe. Enhetsregisteret gives identity, address, legal
form, employees, share capital and bankruptcy status; Regnskapsregisteret gives
filed annual accounts with revenue, result, assets and equity. Both are official
filings from Brønnøysund, both are open JSON, no key.

Norway is not in the EU, so there is no VIES check. A Norwegian report therefore
has two sources, not three, and lands on HOLD unless a TED award is found. That
limitation is declared, not hidden.
"""
from __future__ import annotations

from typing import Any

from . import http
from .base import (
    CLAIM_ASSETS,
    CLAIM_CAPITAL,
    CLAIM_EMPLOYEES,
    CLAIM_EXISTS,
    CLAIM_INCORPORATED,
    CLAIM_LEGAL_FORM,
    CLAIM_NO_BANKRUPTCY,
    CLAIM_OFFICE,
    CLAIM_PROFIT,
    CLAIM_REVENUE,
    CLAIM_VAT_REGISTERED,
    CollectResult,
    Hit,
    SourceError,
    money,
    quote_fields,
)

COUNTRY = "NO"
NAME = "Norway"
ID_LABEL = "orgnr"
ISO3 = "NOR"
VIES = False

ENTITY_URL = "https://data.brreg.no/enhetsregisteret/api/enheter/{id}"
ACCOUNTS_URL = "https://data.brreg.no/regnskapsregisteret/regnskap/{id}"


def _address(node: dict[str, Any]) -> str:
    lines = node.get("adresse") or []
    tail = " ".join(part for part in (node.get("postnummer", ""), node.get("poststed", "")) if part)
    return ", ".join(part for part in (" ".join(lines).strip(), tail) if part)


def _amount(node: dict[str, Any] | None, *path: str) -> Any:
    current: Any = node or {}
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def parse_entity(orgnr: str, raw: dict[str, Any]) -> tuple[str, list[Hit]]:
    name = (raw or {}).get("navn", "")
    if not name:
        raise SourceError(f"Enhetsregisteret {orgnr}: response has no name")
    url = ENTITY_URL.format(id=orgnr)

    hits = [Hit(
        claim=CLAIM_EXISTS,
        source_name="Enhetsregisteret",
        source_url=url,
        quote=quote_fields(
            ("navn", name),
            ("organisasjonsnummer", raw.get("organisasjonsnummer", orgnr)),
            ("organisasjonsform", _amount(raw, "organisasjonsform", "beskrivelse")),
            ("registreringsdatoEnhetsregisteret", raw.get("registreringsdatoEnhetsregisteret")),
        ),
        reliability="A", credibility=1, language="no", kind="registry",
    )]

    if raw.get("stiftelsesdato"):
        hits.append(Hit(
            claim=CLAIM_INCORPORATED, source_name="Enhetsregisteret", source_url=url,
            quote=quote_fields(("stiftelsesdato", raw["stiftelsesdato"]),
                               ("registreringsdatoEnhetsregisteret",
                                raw.get("registreringsdatoEnhetsregisteret"))),
            reliability="A", credibility=1, language="no", kind="registry",
        ))

    address = _address(raw.get("forretningsadresse") or {})
    if address:
        hits.append(Hit(
            claim=CLAIM_OFFICE, source_name="Enhetsregisteret", source_url=url,
            quote=quote_fields(("forretningsadresse", address)),
            reliability="A", credibility=1, language="no", kind="registry",
        ))

    form = _amount(raw, "organisasjonsform", "beskrivelse")
    if form:
        hits.append(Hit(
            claim=CLAIM_LEGAL_FORM, source_name="Enhetsregisteret", source_url=url,
            quote=quote_fields(("organisasjonsform", form), ("kode",
                               _amount(raw, "organisasjonsform", "kode"))),
            reliability="A", credibility=1, language="no", kind="registry",
        ))

    capital = raw.get("kapital") or {}
    if capital.get("belop"):
        hits.append(Hit(
            claim=CLAIM_CAPITAL, source_name="Enhetsregisteret", source_url=url,
            quote=quote_fields(
                ("kapital", money(capital.get("belop"), capital.get("valuta"))),
                ("type", capital.get("type")),
                ("antallAksjer", capital.get("antallAksjer")),
                ("innførtDato", capital.get("innfortDato")),
            ),
            reliability="A", credibility=1, language="no", kind="registry",
        ))

    if raw.get("antallAnsatte") is not None:
        hits.append(Hit(
            claim=CLAIM_EMPLOYEES, source_name="Enhetsregisteret", source_url=url,
            quote=quote_fields(("antallAnsatte", raw["antallAnsatte"]),
                               ("harRegistrertAntallAnsatte",
                                raw.get("harRegistrertAntallAnsatte"))),
            reliability="A", credibility=1, language="no", kind="registry",
        ))

    # konkurs is a boolean published by the register: False is a recorded answer,
    # not an absent field, so it may carry a negative claim.
    if isinstance(raw.get("konkurs"), bool):
        hits.append(Hit(
            claim=CLAIM_NO_BANKRUPTCY, source_name="Enhetsregisteret", source_url=url,
            quote=quote_fields(("konkurs", raw["konkurs"]),
                               ("underAvvikling", raw.get("underAvvikling")),
                               ("underTvangsavviklingEllerTvangsopplosning",
                                raw.get("underTvangsavviklingEllerTvangsopplosning"))),
            reliability="A", credibility=1, language="no",
            kind="registry" if not raw["konkurs"] else "adverse",
        ))

    if raw.get("registrertIMvaregisteret") is not None:
        hits.append(Hit(
            claim=CLAIM_VAT_REGISTERED, source_name="Enhetsregisteret", source_url=url,
            quote=quote_fields(("registrertIMvaregisteret", raw["registrertIMvaregisteret"])),
            reliability="A", credibility=1, language="no", kind="vat",
        ))

    return name, hits


def parse_accounts(orgnr: str, raw: Any) -> list[Hit]:
    """Take the most recent filed accounting period. Currency is whatever was filed."""
    filings = raw or []
    if not isinstance(filings, list) or not filings:
        return []
    latest = max(filings, key=lambda f: (f.get("regnskapsperiode") or {}).get("tilDato", ""))
    period = latest.get("regnskapsperiode") or {}
    currency = latest.get("valuta", "")
    url = ACCOUNTS_URL.format(id=orgnr)
    label = f"{period.get('fraDato', '')} – {period.get('tilDato', '')}"

    hits: list[Hit] = []
    revenue = _amount(latest, "resultatregnskapResultat", "driftsinntekter", "sumDriftsinntekter")
    profit = _amount(latest, "resultatregnskapResultat", "aarsresultat")
    assets = _amount(latest, "eiendeler", "sumEiendeler")
    equity = _amount(latest, "egenkapitalGjeld", "egenkapital", "sumEgenkapital")

    base = dict(source_name="Regnskapsregisteret", source_url=url,
                reliability="A", credibility=1, language="no", kind="financial")

    if revenue is not None:
        hits.append(Hit(claim=CLAIM_REVENUE, quote=quote_fields(
            ("periode", label), ("driftsinntekter", money(revenue, currency))), **base))
    if profit is not None:
        hits.append(Hit(claim=CLAIM_PROFIT, quote=quote_fields(
            ("periode", label), ("årsresultat", money(profit, currency)),
            ("driftsresultat", money(
                _amount(latest, "resultatregnskapResultat", "driftsresultat"), currency))), **base))
    if assets is not None:
        hits.append(Hit(claim=CLAIM_ASSETS, quote=quote_fields(
            ("periode", label), ("sumEiendeler", money(assets, currency)),
            ("egenkapital", money(equity, currency))), **base))
    return hits


def collect(identifier: str, *, client=http.get_json, **_ignored: Any) -> CollectResult:
    orgnr = "".join(ch for ch in identifier if ch.isdigit()).zfill(9)
    try:
        raw = client(ENTITY_URL.format(id=orgnr))
    except SourceError as exc:
        raise SourceError(f"Enhetsregisteret {orgnr}: {exc}") from exc

    name, hits = parse_entity(orgnr, raw)
    result = CollectResult(subject=f"{name} (orgnr {orgnr})", name=name)
    for hit in hits:
        result.add(hit)

    try:
        for hit in parse_accounts(orgnr, client(ACCOUNTS_URL.format(id=orgnr))):
            result.add(hit)
    except SourceError as exc:
        result.errors.append(f"Regnskapsregisteret: {exc}")

    return result
