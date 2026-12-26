"""Denmark: cvrapi.dk, a CVR republisher, plus VIES for the VAT check.

This is deliberately graded down. cvrapi copies the official CVR register; it is
a convenience, not an authority, and it is *one* source. A report must never
count "cvrapi says X" and "CVR says X" as two confirmations, because the second
is where the first came from. That is the same trap as an aggregator republishing
a stale shareholder split.

What is missing: filed annual accounts. They sit behind Erhvervsstyrelsen's
distribution service, which did not answer without registration. A Danish check
therefore proves identity, status and VAT, and declares that it has no revenue.
"""
from __future__ import annotations

from typing import Any

from . import http
from .base import (
    CLAIM_DISSOLVED,
    CLAIM_EMPLOYEES,
    CLAIM_EXISTS,
    CLAIM_INCORPORATED,
    CLAIM_LEGAL_FORM,
    CLAIM_OFFICE,
    CLAIM_OWNERS,
    CollectResult,
    Hit,
    SourceError,
    quote_fields,
)

COUNTRY = "DK"
NAME = "Denmark"
ID_LABEL = "CVR"
ISO3 = "DNK"
VIES = True

CVR_URL = "https://cvrapi.dk/api"

# A republisher is one step removed from the register: reliable enough to read,
# never good enough to be the only thing behind a published claim.
RELIABILITY = "B"


def parse_cvr(cvr: str, raw: dict[str, Any]) -> tuple[str, list[Hit]]:
    if (raw or {}).get("error"):
        raise SourceError(f"cvrapi CVR {cvr}: {raw['error']}")
    name = (raw or {}).get("name", "")
    if not name:
        raise SourceError(f"cvrapi CVR {cvr}: response has no name")

    url = f"{CVR_URL}?search={cvr}&country=dk"
    hits = [Hit(
        claim=CLAIM_EXISTS, source_name="cvrapi.dk (CVR republisher)", source_url=url,
        quote=quote_fields(
            ("name", name),
            ("vat", raw.get("vat")),
            ("startdate", raw.get("startdate")),
            ("enddate", raw.get("enddate")),
        ),
        reliability=RELIABILITY, credibility=2, language="da", kind="registry",
    )]

    if raw.get("startdate"):
        hits.append(Hit(
            claim=CLAIM_INCORPORATED, source_name="cvrapi.dk (CVR republisher)", source_url=url,
            quote=quote_fields(("startdate", raw["startdate"])),
            reliability=RELIABILITY, credibility=2, language="da", kind="registry",
        ))

    address = " ".join(part for part in (raw.get("address", ""), raw.get("zipcode", ""),
                                         raw.get("city", "")) if part)
    if address:
        hits.append(Hit(
            claim=CLAIM_OFFICE, source_name="cvrapi.dk (CVR republisher)", source_url=url,
            quote=quote_fields(("address", address)),
            reliability=RELIABILITY, credibility=2, language="da", kind="registry",
        ))

    if raw.get("companydesc"):
        hits.append(Hit(
            claim=CLAIM_LEGAL_FORM, source_name="cvrapi.dk (CVR republisher)", source_url=url,
            quote=quote_fields(("companydesc", raw["companydesc"]),
                               ("companycode", raw.get("companycode"))),
            reliability=RELIABILITY, credibility=2, language="da", kind="registry",
        ))

    if raw.get("employees") is not None:
        hits.append(Hit(
            claim=CLAIM_EMPLOYEES, source_name="cvrapi.dk (CVR republisher)", source_url=url,
            quote=quote_fields(("employees", raw["employees"]),
                               ("industrydesc", raw.get("industrydesc"))),
            reliability=RELIABILITY, credibility=2, language="da", kind="registry",
        ))

    owners = raw.get("owners") or []
    if owners:
        holders = []
        for entry in owners:
            if isinstance(entry, dict):
                holders.append(" ".join(str(entry.get(k, "")) for k in ("name", "function")
                                        if entry.get(k)).strip())
        if any(holders):
            hits.append(Hit(
                claim=CLAIM_OWNERS, source_name="cvrapi.dk (CVR republisher)", source_url=url,
                quote=quote_fields(("owners", " | ".join(holders))),
                reliability=RELIABILITY, credibility=3, language="da", kind="registry",
            ))

    if raw.get("enddate"):
        hits.append(Hit(
            claim=CLAIM_DISSOLVED, source_name="cvrapi.dk (CVR republisher)", source_url=url,
            quote=quote_fields(("enddate", raw["enddate"]), ("name", name)),
            reliability=RELIABILITY, credibility=2, language="da", kind="adverse",
        ))
    elif raw.get("creditbankrupt") is True:
        hits.append(Hit(
            claim="The credit record shows bankruptcy",
            source_name="cvrapi.dk (CVR republisher)", source_url=url,
            quote=quote_fields(("creditbankrupt", raw["creditbankrupt"]),
                               ("creditstartdate", raw.get("creditstartdate")),
                               ("creditstatus", raw.get("creditstatus"))),
            reliability=RELIABILITY, credibility=3, language="da", kind="adverse",
        ))

    return name, hits


def collect(identifier: str, *, client=http.get_json, **_ignored: Any) -> CollectResult:
    cvr = "".join(ch for ch in identifier if ch.isdigit()).zfill(8)
    try:
        raw = client(CVR_URL, params={"search": cvr, "country": "dk"})
    except SourceError as exc:
        raise SourceError(f"cvrapi CVR {cvr}: {exc}") from exc

    name, hits = parse_cvr(cvr, raw)
    result = CollectResult(subject=f"{name} (CVR {cvr})", name=name)
    for hit in hits:
        result.add(hit)
    result.vat = f"DK{cvr}"
    return result
