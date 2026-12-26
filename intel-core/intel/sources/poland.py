"""Poland: the court register (KRS) and the Ministry of Finance VAT whitelist.

Two different authorities, which is why a Polish check can reach PASS: the court
register proves the entity and its representation, the tax authority proves the
VAT status and the bank accounts the company itself disclosed. Neither one alone
is enough to publish, and saying so is the product.

What Poland does *not* give for free: the profit and loss account. Financial
statements are filed as PDFs in the KRS portal and are not in the JSON API, so a
Polish collector cannot claim revenue. It records the capital and stops there.
"""
from __future__ import annotations

from datetime import date as today_date
from typing import Any

from . import http
from .base import (
    CLAIM_BANK_ACCOUNTS,
    CLAIM_CAPITAL,
    CLAIM_EXISTS,
    CLAIM_INSOLVENCY,
    CLAIM_LEGAL_FORM,
    CLAIM_OFFICE,
    CLAIM_OWNERS,
    CLAIM_REPRESENTATION,
    CLAIM_VAT,
    CLAIM_VAT_INACTIVE,
    CLAIM_VAT_OTHER_ENTITY,
    CollectResult,
    Hit,
    SourceError,
    money,
    quote_fields,
)
from .eu import same_name, unrelated_names

COUNTRY = "PL"
NAME = "Poland"
ID_LABEL = "KRS"
ISO3 = "POL"
VIES = True

KRS_URL = "https://api-krs.ms.gov.pl/api/krs/OdpisAktualny/{id}?rejestr=P&format=json"
VAT_URL = "https://wl-api.mf.gov.pl/api/search/nip/{nip}"


def _source_url(krs: str) -> str:
    return KRS_URL.format(id=krs)


def _text(node: Any) -> str:
    """KRS wraps some values as {"nazwa": "..."} and leaves others plain."""
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        for key in ("nazwa", "wartosc", "opis", "nazwiskoICzlon"):
            if node.get(key):
                return _text(node[key])
    return ""


def _person(entry: dict[str, Any]) -> str:
    surname = _text(entry.get("nazwisko", {}))
    first = _text(entry.get("imiona", {}).get("imie", ""))
    role = entry.get("funkcjaWOrganie", "")
    name = " ".join(part for part in (first, surname) if part)
    return f"{name} ({role})" if role else name


def _address(adres: dict[str, Any]) -> str:
    street = " ".join(part for part in (adres.get("ulica", ""), adres.get("nrDomu", "")) if part)
    tail = " ".join(part for part in (adres.get("kodPocztowy", ""), adres.get("miejscowosc", "")) if part)
    return ", ".join(part for part in (street, tail) if part)


def parse_krs(krs: str, raw: dict[str, Any]) -> tuple[str, str, list[Hit]]:
    """Return (name, nip, hits). Pure function: no network, testable offline."""
    odpis = (raw or {}).get("odpis") or {}
    head = odpis.get("naglowekA") or {}
    dane = odpis.get("dane") or {}
    section1 = dane.get("dzial1") or {}
    section2 = dane.get("dzial2") or {}
    entity = section1.get("danePodmiotu") or {}
    identifiers = entity.get("identyfikatory") or {}

    name = _text(entity.get("nazwa"))
    if not name:
        raise SourceError(f"KRS {krs}: response has no entity name")

    url = _source_url(krs)
    registered = head.get("dataRejestracjiWKRS", "")
    as_of = head.get("stanZDnia", "")
    legal_form = _text(entity.get("formaPrawna"))
    nip = identifiers.get("nip", "")
    regon = identifiers.get("regon", "")[:9] or identifiers.get("regon", "")

    hits: list[Hit] = [Hit(
        claim=CLAIM_EXISTS,
        source_name="KRS",
        source_url=url,
        quote=quote_fields(
            ("nazwa", name),
            ("KRS", head.get("numerKRS", krs)),
            ("dataRejestracjiWKRS", registered),
            ("stanZDnia", as_of),
            ("status", "wpis aktualny"),
        ),
        reliability="A", credibility=1, language="pl", kind="registry",
    )]

    capital = ((section1.get("kapital") or {}).get("wysokoscKapitaluZakladowego") or {})
    if capital:
        hits.append(Hit(
            claim=CLAIM_CAPITAL,
            source_name="KRS",
            source_url=url,
            quote=quote_fields(
                ("kapitał zakładowy", capital.get("wartosc")),
                ("waluta", capital.get("waluta")),
                ("stanZDnia", as_of),
            ),
            reliability="A", credibility=1, language="pl", kind="registry",
        ))

    address = _address((section1.get("siedzibaIAdres") or {}).get("adres") or {})
    if address:
        hits.append(Hit(
            claim=CLAIM_OFFICE,
            source_name="KRS",
            source_url=url,
            quote=quote_fields(("adres", address), ("stanZDnia", as_of)),
            reliability="A", credibility=1, language="pl", kind="registry",
        ))

    if legal_form:
        hits.append(Hit(
            claim=CLAIM_LEGAL_FORM,
            source_name="KRS",
            source_url=url,
            quote=quote_fields(("formaPrawna", legal_form), ("stanZDnia", as_of)),
            reliability="A", credibility=1, language="pl", kind="registry",
        ))

    representation = section2.get("reprezentacja") or {}
    if representation:
        board = [_person(p) for p in representation.get("sklad") or []]
        hits.append(Hit(
            claim=CLAIM_REPRESENTATION,
            source_name="KRS",
            source_url=url,
            quote=quote_fields(
                ("organ", representation.get("nazwaOrganu")),
                ("sposób reprezentacji", representation.get("sposobReprezentacji")),
                ("skład", ", ".join(board) if board else None),
            ),
            reliability="A", credibility=1, language="pl", kind="registry",
        ))

    shareholders = section1.get("wspolnicySpzoo") or []
    if shareholders:
        holders = []
        for entry in shareholders:
            person = _text(entry.get("nazwisko", {}))
            shares = entry.get("posiadaneUdzialy", "")
            holders.append(f"{person}: {shares}" if person else shares)
        hits.append(Hit(
            claim=CLAIM_OWNERS,
            source_name="KRS",
            source_url=url,
            quote=quote_fields(("wspólnicy", " | ".join(holders)), ("stanZDnia", as_of)),
            reliability="A", credibility=1, language="pl", kind="registry",
        ))

    # Section 4 records insolvency and restructuring. Its presence is evidence;
    # its absence is not proof, because the separate KRZ register is not queried
    # here. Emit only what the source actually shows.
    section4 = dane.get("dzial4") or {}
    if section4:
        hits.append(Hit(
            claim=CLAIM_INSOLVENCY,
            source_name="KRS",
            source_url=url,
            quote=quote_fields(("dzial4", str(section4)[:400]), ("stanZDnia", as_of)),
            reliability="A", credibility=1, language="pl", kind="adverse",
        ))

    return name, nip, hits


def parse_vat(raw: dict[str, Any], nip: str, *, subject_name: str = "") -> list[Hit]:
    """Parse the Ministry of Finance whitelist response (Biała lista podatników VAT).

    The whitelist is keyed by NIP supplied by the user, so the name it returns is
    a real cross-check: if the NIP belongs to another company, the identifiers in
    the request are wrong or borrowed, and that is worth knowing before signing.
    """
    subject = ((raw or {}).get("result") or {}).get("subject") or {}
    if not subject:
        raise SourceError(f"VAT whitelist: no subject for NIP {nip}")
    url = f"https://wl-api.mf.gov.pl/api/search/nip/{nip}"
    status = subject.get("statusVat", "")
    accounts = subject.get("accountNumbers") or []
    checked = ((raw.get("result") or {}).get("requestDateTime") or "")[:10]

    hits: list[Hit] = []
    if status == "Czynny":
        hits.append(Hit(
            claim=CLAIM_VAT,
            source_name="VAT whitelist",
            source_url=url,
            quote=quote_fields(
                ("statusVat", status),
                ("registrationLegalDate", subject.get("registrationLegalDate")),
                ("rachunkiBankowe", len(accounts)),
                ("sprawdzenie", checked),
            ),
            reliability="A", credibility=1, language="pl", kind="vat",
        ))
        if accounts:
            hits.append(Hit(
                claim=CLAIM_BANK_ACCOUNTS,
                source_name="VAT whitelist",
                source_url=url,
                quote=quote_fields(
                    ("rachunkiBankowe", len(accounts)),
                    ("hasVirtualAccounts", subject.get("hasVirtualAccounts")),
                    ("sprawdzenie", checked),
                ),
                reliability="A", credibility=1, language="pl", kind="vat",
            ))
        registered = subject.get("name", "")
        if subject_name and registered:
            if same_name(registered, subject_name):
                hits.append(Hit(
                    claim=CLAIM_EXISTS, source_name="VAT whitelist", source_url=url,
                    quote=quote_fields(("name", registered), ("nip", nip),
                                       ("sprawdzenie", checked)),
                    reliability="A", credibility=1, language="pl", kind="registry",
                ))
            elif unrelated_names(registered, subject_name):
                hits.append(Hit(
                    claim=CLAIM_VAT_OTHER_ENTITY, source_name="VAT whitelist",
                    source_url=url,
                    quote=quote_fields(("NIP", nip), ("registered name", registered),
                                       ("checked company", subject_name)),
                    reliability="A", credibility=1, language="pl", kind="adverse",
                ))
    else:
        hits.append(Hit(
            claim=CLAIM_VAT_INACTIVE,
            source_name="VAT whitelist",
            source_url=url,
            quote=quote_fields(
                ("statusVat", status or "brak"),
                ("removalDate", subject.get("removalDate")),
                ("sprawdzenie", checked),
            ),
            reliability="A", credibility=1, language="pl", kind="adverse",
        ))
    return hits


def collect(identifier: str, *, client=http.get_json, today: str | None = None,
            **_ignored: Any) -> CollectResult:
    krs = "".join(ch for ch in identifier if ch.isdigit()).zfill(10)
    try:
        raw = client(_source_url(krs))
    except SourceError as exc:
        raise SourceError(f"KRS {krs}: {exc}") from exc

    name, nip, hits = parse_krs(krs, raw)
    result = CollectResult(subject=f"{name} (KRS {krs})", name=name)
    for hit in hits:
        result.add(hit)
    if nip:
        result.vat = f"PL{nip}"

    if nip:
        # The whitelist rejects a request with no date (WL-101). Default to today
        # so a plain `collect` without --date still gets the tax authority.
        date = today or today_date.today().isoformat()
        try:
            vat_raw = client(VAT_URL.format(nip=nip), params={"date": date})
            for hit in parse_vat(vat_raw, nip, subject_name=name):
                result.add(hit)
        except SourceError as exc:
            # A national register answering and the tax authority not answering are
            # different states. Keep the failure in the record, never hide it.
            result.errors.append(f"VAT whitelist: {exc}")

    return result
