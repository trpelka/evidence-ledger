"""United Kingdom: Companies House, plus two key-free official sources.

A free Companies House key is the strongest single source: profile, officers, PSC
and the accounts due date. It goes in `COMPANIES_HOUSE_API_KEY` and is never
written into a file. Without it the adapter can still run a real check when the
subject's name is supplied, because Contracts Finder and The Gazette need no key;
the absence of Companies House is recorded in `result.errors` and the verdict
stays a HOLD until the key arrives.

No name and no key is a hard error. A silent empty result would look like a clean
company, which is the one thing this product must never produce.

Not available: VAT validity (the UK left VIES and HMRC's check needs OAuth) and
accounts figures (a filing exists is not the same as what is in it).
"""
from __future__ import annotations

import os
from datetime import date
from typing import Any

from . import http, uk_open
from .base import (
    CLAIM_DISSOLVED,
    CLAIM_EXISTS,
    CLAIM_INCORPORATED,
    CLAIM_INSOLVENCY,
    CLAIM_LEGAL_FORM,
    CLAIM_OFFICE,
    CLAIM_OWNERS,
    CLAIM_REPRESENTATION,
    CollectResult,
    Hit,
    SourceError,
    quote_fields,
)

COUNTRY = "GB"
NAME = "United Kingdom"
ID_LABEL = "company number"
ISO3 = "GBR"
VIES = False

BASE = "https://api.company-information.service.gov.uk"
SOURCE = "Companies House"
ENV_KEY = "COMPANIES_HOUSE_API_KEY"


def _headers() -> dict[str, str]:
    key = os.environ.get(ENV_KEY, "").strip()
    if not key:
        raise SourceError(
            f"{ENV_KEY} is not set. Register a free key at "
            "https://developer.company-information.service.gov.uk/ then set it; "
            "the UK check cannot run without it")
    return http.basic_auth(key)


def _address(node: dict[str, Any]) -> str:
    parts = [node.get(k, "") for k in (
        "address_line_1", "address_line_2", "locality", "region", "postal_code", "country")]
    return ", ".join(part for part in parts if part)


NON_ACTIVE = {
    "dissolved": "dissolved",
    "liquidation": "in liquidation",
    "receivership": "in receivership",
    "administration": "in administration",
    "voluntary-arrangement": "in a voluntary arrangement",
    "converted-closed": "converted or closed",
}


def parse_company(number: str, raw: dict[str, Any], today: str | None = None) -> tuple[str, list[Hit]]:
    name = (raw or {}).get("company_name", "")
    if not name:
        raise SourceError(f"Companies House {number}: response has no name")

    url = f"{BASE}/company/{number}"
    status = raw.get("company_status", "")
    hits = [Hit(
        claim=CLAIM_EXISTS, source_name=SOURCE, source_url=url,
        quote=quote_fields(
            ("company_name", name),
            ("company_number", raw.get("company_number", number)),
            ("company_status", status),
            ("date_of_creation", raw.get("date_of_creation")),
            ("jurisdiction", raw.get("jurisdiction")),
        ),
        reliability="A", credibility=1, language="en", kind="registry",
    )]

    if raw.get("date_of_creation"):
        hits.append(Hit(
            claim=CLAIM_INCORPORATED, source_name=SOURCE, source_url=url,
            quote=quote_fields(("date_of_creation", raw["date_of_creation"])),
            reliability="A", credibility=1, language="en", kind="registry",
        ))

    address = _address(raw.get("registered_office_address") or {})
    if address:
        hits.append(Hit(
            claim=CLAIM_OFFICE, source_name=SOURCE, source_url=url,
            quote=quote_fields(("registered_office_address", address)),
            reliability="A", credibility=1, language="en", kind="registry",
        ))

    if raw.get("type"):
        hits.append(Hit(
            claim=CLAIM_LEGAL_FORM, source_name=SOURCE, source_url=url,
            quote=quote_fields(("type", raw["type"]),
                               ("sic_codes", ", ".join(raw.get("sic_codes") or []))),
            reliability="A", credibility=1, language="en", kind="registry",
        ))

    # The register publishes these as explicit booleans. True is a finding;
    # false is not elevated into "no insolvency", because the flag summarises
    # filings rather than proving their absence.
    if raw.get("has_insolvency_history") or raw.get("has_been_liquidated"):
        hits.append(Hit(
            claim=CLAIM_INSOLVENCY, source_name=SOURCE, source_url=url,
            quote=quote_fields(
                ("has_insolvency_history", raw.get("has_insolvency_history")),
                ("has_been_liquidated", raw.get("has_been_liquidated")),
                ("company_status", status),
            ),
            reliability="A", credibility=1, language="en", kind="adverse",
        ))

    if status in NON_ACTIVE:
        hits.append(Hit(
            claim=CLAIM_DISSOLVED, source_name=SOURCE, source_url=url,
            quote=quote_fields(("company_status", status),
                               ("description", NON_ACTIVE[status])),
            reliability="A", credibility=1, language="en", kind="adverse",
        ))

    accounts = raw.get("accounts") or {}
    last = accounts.get("last_accounts") or {}
    if last.get("made_up_to") or accounts.get("next_due"):
        due = accounts.get("next_due", "")
        overdue = bool(today and due and due < today)
        hits.append(Hit(
            claim="The company's accounts are filed and up to date",
            source_name=SOURCE, source_url=url,
            quote=quote_fields(
                ("last_accounts.made_up_to", last.get("made_up_to")),
                ("next_due", due),
                ("overdue", overdue),
                ("accounts.type", last.get("type")),
            ),
            reliability="A", credibility=1, language="en",
            kind="adverse" if overdue else "registry",
        ))

    return name, hits


def parse_officers(number: str, raw: dict[str, Any]) -> list[Hit]:
    active = [o for o in (raw or {}).get("items", [])
              if isinstance(o, dict) and not o.get("resigned_on")]
    if not active:
        return []
    listed = [f"{o.get('name', '')} ({o.get('officer_role', '')})".strip() for o in active[:12]]
    return [Hit(
        claim=CLAIM_REPRESENTATION,
        source_name=SOURCE,
        source_url=f"{BASE}/company/{number}/officers",
        quote=quote_fields(("active officers", " | ".join(listed)),
                           ("count", len(active))),
        reliability="A", credibility=1, language="en", kind="registry",
    )]


def parse_psc(number: str, raw: dict[str, Any]) -> list[Hit]:
    items = [p for p in (raw or {}).get("items", []) if isinstance(p, dict)]
    if not items:
        return []
    listed = []
    for person in items[:8]:
        who = person.get("name") or person.get("name_elements", {}).get("surname", "") or "—"
        control = ", ".join(person.get("natures_of_control") or [])
        listed.append(f"{who}: {control}" if control else who)
    return [Hit(
        claim=CLAIM_OWNERS,
        source_name=SOURCE,
        source_url=f"{BASE}/company/{number}/persons-with-significant-control",
        quote=quote_fields(("persons with significant control", " | ".join(listed))),
        reliability="A", credibility=1, language="en", kind="registry",
    )]


def collect(identifier: str, *, client=http.get_json, today: str | None = None,
            name: str = "", **_ignored: Any) -> CollectResult:
    number = identifier.strip().upper()
    day = today or date.today().isoformat()

    if not os.environ.get(ENV_KEY, "").strip():
        if not name.strip():
            raise SourceError(
                f"{ENV_KEY} is not set. Register a free key at "
                "https://developer.company-information.service.gov.uk/ and set it, "
                "or pass --name to run the key-free Contracts Finder + Gazette check")
        subject_name = name.strip()
        result = CollectResult(
            subject=f"{subject_name} (company number {number})", name=subject_name)
        result.errors.append(
            "Companies House: no key; status, officers and PSC were not checked")
    else:
        headers = _headers()
        try:
            raw = client(f"{BASE}/company/{number}", headers=headers)
        except SourceError as exc:
            raise SourceError(f"Companies House {number}: {exc}") from exc

        subject_name, hits = parse_company(number, raw, day)
        result = CollectResult(
            subject=f"{subject_name} (company number {number})", name=subject_name)
        for hit in hits:
            result.add(hit)

        for path, parser in (("officers", parse_officers),
                             ("persons-with-significant-control", parse_psc)):
            try:
                data = client(f"{BASE}/company/{number}/{path}", headers=headers)
                for hit in parser(number, data):
                    result.add(hit)
            except SourceError as exc:
                result.errors.append(f"{SOURCE} {path}: {exc}")

    # Both paths: official, key-free corroboration from procurement and insolvency.
    # Contracts Finder is a POST and Gazette a GET, so the generic GET client the
    # other adapters use cannot be forwarded here; each source keeps its own.
    open_client = None if client is http.get_json else client
    for source in (uk_open.contracts_finder, uk_open.gazette):
        try:
            kwargs = {"client": open_client} if open_client is not None else {}
            for hit in source(result.name, **kwargs):
                result.add(hit)
        except SourceError as exc:
            result.errors.append(f"{source.__name__}: {exc}")
    return result
