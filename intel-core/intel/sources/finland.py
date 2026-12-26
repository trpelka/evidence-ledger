"""Finland: the Patent and Registration Office open data (YTJ v3).

Free, no key, one call, English descriptions included. Gives identity, legal
form, registered address, main business line, trade register status and the EU
VAT number (which VIES can then confirm independently).

Not available here: filed accounts. The Finnish financial statement API is a
separate service with its own terms, so a Finnish check declares no revenue
rather than estimating one from a business line.
"""
from __future__ import annotations

import re
from typing import Any

from . import http
from .base import (
    CLAIM_DISSOLVED,
    CLAIM_EXISTS,
    CLAIM_INCORPORATED,
    CLAIM_LEGAL_FORM,
    CLAIM_OFFICE,
    CollectResult,
    Hit,
    SourceError,
    quote_fields,
)

COUNTRY = "FI"
NAME = "Finland"
ID_LABEL = "business ID"
ISO3 = "FIN"
VIES = True

SEARCH_URL = "https://avoindata.prh.fi/opendata-ytj-api/v3/companies"
SOURCE = "PRH YTJ"


def _current(entries: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Registers keep history. The entry without endDate is the one in force."""
    live = [e for e in (entries or []) if isinstance(e, dict) and not e.get("endDate")]
    return (live or (entries or [{}]))[-1] if (live or entries) else {}


def _current_name(entries: list[dict[str, Any]] | None) -> dict[str, Any]:
    """The legal name (type 1), not a translation (type 2) or a trade name (3).

    PRH lists "Kesko Oyj", "Kesko Abp" and "Kesko Corporation" side by side. The
    last live entry is the English translation, but the entry that matches the
    register and the award notices is the Finnish legal name.
    """
    live = [e for e in (entries or []) if isinstance(e, dict) and not e.get("endDate")]
    primary = [e for e in live if str(e.get("type")) == "1"]
    return (primary or live or [{}])[-1]


def _description(node: dict[str, Any], language: str = "3") -> str:
    """languageCode 1 = Finnish, 2 = Swedish, 3 = English."""
    for item in node.get("descriptions") or []:
        if str(item.get("languageCode")) == language:
            return item.get("description", "")
    for item in node.get("descriptions") or []:
        if item.get("description"):
            return item["description"]
    return ""


def _address(entries: list[dict[str, Any]] | None) -> str:
    # type 1 = street address, type 2 = post office box
    for want in (1, 2):
        for entry in entries or []:
            if entry.get("type") != want:
                continue
            if want == 1:
                line = " ".join(part for part in (
                    entry.get("street", ""), entry.get("buildingNumber", "")) if part)
            else:
                line = f"PO Box {entry.get('postOfficeBox', '')}".strip()
            city = ""
            for office in entry.get("postOffices") or []:
                if str(office.get("languageCode")) == "1":
                    city = office.get("city", "")
                    break
            tail = " ".join(part for part in (entry.get("postCode", ""), city) if part)
            return ", ".join(part for part in (line, tail) if part)
    return ""


def parse_company(business_id: str, raw: dict[str, Any]) -> tuple[str, list[Hit]]:
    companies = (raw or {}).get("companies") or []
    if not companies:
        raise SourceError(f"PRH {business_id}: no company")
    company = companies[0]
    name = _current_name(company.get("names")).get("name", "")
    if not name:
        raise SourceError(f"PRH {business_id}: company has no current name")

    url = f"{SEARCH_URL}?businessId={business_id}"
    hits = [Hit(
        claim=CLAIM_EXISTS, source_name=SOURCE, source_url=url,
        quote=quote_fields(
            ("name", name),
            ("businessId", (company.get("businessId") or {}).get("value", business_id)),
            ("tradeRegisterStatus", company.get("tradeRegisterStatus")),
            ("status", company.get("status")),
            ("registrationDate", company.get("registrationDate")),
        ),
        reliability="A", credibility=1, language="fi", kind="registry",
    )]

    if company.get("registrationDate"):
        hits.append(Hit(
            claim=CLAIM_INCORPORATED, source_name=SOURCE, source_url=url,
            quote=quote_fields(("registrationDate", company["registrationDate"])),
            reliability="A", credibility=1, language="fi", kind="registry",
        ))

    address = _address(company.get("addresses"))
    if address:
        hits.append(Hit(
            claim=CLAIM_OFFICE, source_name=SOURCE, source_url=url,
            quote=quote_fields(("address", address)),
            reliability="A", credibility=1, language="fi", kind="registry",
        ))

    form = _description(_current(company.get("companyForms")))
    if form:
        hits.append(Hit(
            claim=CLAIM_LEGAL_FORM, source_name=SOURCE, source_url=url,
            quote=quote_fields(("companyForm", form),
                               ("mainBusinessLine", _description(company.get("mainBusinessLine") or {}))),
            reliability="A", credibility=1, language="fi", kind="registry",
        ))

    situations = company.get("companySituations") or []
    adverse = [s for s in situations if isinstance(s, dict) and s.get("type")]
    if adverse:
        hits.append(Hit(
            claim=CLAIM_DISSOLVED, source_name=SOURCE, source_url=url,
            quote=quote_fields(("companySituations", str(adverse)[:300])),
            reliability="A", credibility=1, language="fi", kind="adverse",
        ))

    return name, hits


def vat_from_business_id(business_id: str) -> str:
    """FI + the business ID digits without the dash: 0109862-8 -> FI01098628."""
    digits = "".join(ch for ch in business_id if ch.isdigit())
    return f"FI{digits}" if len(digits) == 8 else ""


def collect(identifier: str, *, client=http.get_json, **_ignored: Any) -> CollectResult:
    business_id = identifier.strip().upper()
    try:
        raw = client(SEARCH_URL, params={"businessId": business_id})
    except SourceError as exc:
        raise SourceError(f"PRH {business_id}: {exc}") from exc

    name, hits = parse_company(business_id, raw)
    result = CollectResult(subject=f"{name} (business ID {business_id})", name=name)
    for hit in hits:
        result.add(hit)

    companies = (raw or {}).get("companies") or [{}]
    eu_id = companies[0].get("euId") or ""
    if isinstance(eu_id, dict):
        eu_id = eu_id.get("value", "")
    eu_id = str(eu_id).replace(" ", "")
    # PRH's euId is not always a VAT number (it can look like "FIFPRO.0109862-8"),
    # so accept it only when it parses as one and otherwise derive the Finnish
    # VAT number from the business ID.
    if re.fullmatch(r"[A-Z]{2}[0-9A-Z]{8,12}", eu_id):
        result.vat = eu_id
    else:
        result.vat = vat_from_business_id(business_id) or ""
    return result
