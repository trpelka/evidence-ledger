"""France: BODACC, the official bulletin of civil and commercial announcements.

The Annuaire des Entreprises gives identity, managers and tax figures. It is one
publisher. BODACC is a different one: the court registry announces filed accounts,
insolvency judgments, preventive procedures and strike-offs. Adding it is what
lets a French check reach HIGH confidence without buying a report.

BODACC is published by DILA under an open-data licence. The API is the public
OpenDataSoft endpoint; each fact links to the individual announcement on
bodacc.fr, so a reader can open the exact page rather than a query.

Absence is never turned into "no insolvency": BODACC only indexes notices from
2008 onward and only for traders registered with a commercial court.
"""
from __future__ import annotations

import json
from typing import Any

from . import http
from .base import (
    CLAIM_DISSOLVED,
    CLAIM_FINANCIALS,
    CLAIM_INSOLVENCY,
    CLAIM_RESTRUCTURING,
    Hit,
    SourceError,
    quote_fields,
)

BASE = ("https://bodacc-datadila.opendatasoft.com/api/explore/v2.1/catalog/"
        "datasets/annonces-commerciales/records")
SOURCE = "BODACC (DILA)"

ACCOUNTS = frozenset({"dpc"})
INSOLVENCY = frozenset({"collective"})
PREVENTIVE = frozenset({"conciliation", "retablissement_professionnel"})
DISSOLUTION = frozenset({"radiation"})


def _json(value: Any) -> dict[str, Any]:
    """OpenDataSoft returns several structured columns as JSON strings."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            decoded = json.loads(value)
        except ValueError:
            return {}
        return decoded if isinstance(decoded, dict) else {}
    return {}


def _url(record: dict[str, Any], siren: str) -> str:
    return str(record.get("url_complete") or f"{BASE}?where=registre%3D%22{siren}%22")


def _latest(records: list[dict[str, Any]], families: frozenset[str],
            limit: int = 1) -> list[dict[str, Any]]:
    selected = [r for r in records if r.get("familleavis") in families]
    selected.sort(key=lambda r: str(r.get("dateparution") or ""), reverse=True)
    return selected[:limit]


def parse_records(siren: str, raw: dict[str, Any], *, limit: int = 2) -> list[Hit]:
    """Map BODACC announcements to graded facts. No family, no fact."""
    records = (raw or {}).get("results") or []
    hits: list[Hit] = []

    for record in _latest(records, ACCOUNTS, limit):
        deposit = _json(record.get("depot"))
        hits.append(Hit(
            claim=CLAIM_FINANCIALS, source_name=SOURCE,
            source_url=_url(record, siren),
            quote=quote_fields(
                ("avis", record.get("id")),
                ("familleavis_lib", record.get("familleavis_lib")),
                ("dateparution", record.get("dateparution")),
                ("dateCloture", deposit.get("dateCloture")),
                ("typeDepot", deposit.get("typeDepot")),
                ("tribunal", record.get("tribunal")),
            ),
            reliability="A", credibility=2, language="fr", kind="financial",
        ))

    for record in _latest(records, INSOLVENCY):
        judgment = _json(record.get("jugement"))
        hits.append(Hit(
            claim=CLAIM_INSOLVENCY, source_name=SOURCE,
            source_url=_url(record, siren),
            quote=quote_fields(
                ("avis", record.get("id")),
                ("dateparution", record.get("dateparution")),
                ("nature", judgment.get("nature")),
                ("date", judgment.get("date")),
                ("type", judgment.get("type")),
                ("tribunal", record.get("tribunal")),
            ),
            reliability="A", credibility=1, language="fr", kind="adverse",
        ))

    for record in _latest(records, PREVENTIVE):
        judgment = _json(record.get("jugement"))
        hits.append(Hit(
            claim=CLAIM_RESTRUCTURING, source_name=SOURCE,
            source_url=_url(record, siren),
            quote=quote_fields(
                ("avis", record.get("id")),
                ("familleavis_lib", record.get("familleavis_lib")),
                ("dateparution", record.get("dateparution")),
                ("nature", judgment.get("nature")),
                ("date", judgment.get("date")),
                ("tribunal", record.get("tribunal")),
            ),
            reliability="A", credibility=1, language="fr", kind="adverse",
        ))

    for record in _latest(records, DISSOLUTION):
        radiation = _json(record.get("radiationaurcs"))
        hits.append(Hit(
            claim=CLAIM_DISSOLVED, source_name=SOURCE,
            source_url=_url(record, siren),
            quote=quote_fields(
                ("avis", record.get("id")),
                ("familleavis_lib", record.get("familleavis_lib")),
                ("dateparution", record.get("dateparution")),
                ("radiation", radiation or None),
                ("tribunal", record.get("tribunal")),
            ),
            reliability="A", credibility=1, language="fr", kind="adverse",
        ))
    return hits


def collect(siren: str, *, client: Any = http.get_json, limit: int = 100) -> list[Hit]:
    raw = client(BASE, params={
        "where": f'registre="{siren}"',
        "order_by": "dateparution desc",
        "limit": limit,
    })
    if not isinstance(raw, dict):
        raise SourceError(f"BODACC {siren}: unexpected response")
    return parse_records(siren, raw)
