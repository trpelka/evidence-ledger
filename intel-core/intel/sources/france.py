"""France: the state company search API (INSEE SIRENE + RNE + DGFiP finances).

One endpoint, three official feeds behind it, which makes France the most
informative free source after Norway: identity, address, legal form, managers,
employee band and — for companies that filed — revenue and net result.

The SIREN is the key. The VAT number is derived from it by a published formula,
so the French check can be corroborated through VIES without asking the company
for anything.
"""
from __future__ import annotations

from typing import Any

from . import http
from .base import (
    CLAIM_DISSOLVED,
    CLAIM_EMPLOYEES,
    CLAIM_EXISTS,
    CLAIM_FINANCIALS,
    CLAIM_INCORPORATED,
    CLAIM_LEGAL_FORM,
    CLAIM_OFFICE,
    CLAIM_PROFIT,
    CLAIM_REPRESENTATION,
    CLAIM_REVENUE,
    CollectResult,
    Hit,
    SourceError,
    money,
    quote_fields,
)

COUNTRY = "FR"
NAME = "France"
ID_LABEL = "SIREN"
ISO3 = "FRA"
VIES = True

SEARCH_URL = "https://recherche-entreprises.api.gouv.fr/search"
SOURCE = "Annuaire des Entreprises (INSEE/RNE)"


def vat_from_siren(siren: str) -> str:
    """FR + two-digit key + SIREN. The key is a published check digit, not a guess."""
    key = (12 + 3 * (int(siren) % 97)) % 97
    return f"FR{key:02d}{siren}"


def parse_search(siren: str, raw: dict[str, Any]) -> tuple[str, list[Hit]]:
    results = (raw or {}).get("results") or []
    if not results:
        raise SourceError(f"recherche-entreprises {siren}: no result")
    entity = results[0]
    name = entity.get("nom_complet") or entity.get("nom_raison_sociale") or ""
    if not name:
        raise SourceError(f"recherche-entreprises {siren}: result has no name")

    url = f"{SEARCH_URL}?q={siren}"
    hits = [Hit(
        claim=CLAIM_EXISTS, source_name=SOURCE, source_url=url,
        quote=quote_fields(
            ("siren", entity.get("siren")),
            ("nom_complet", name),
            ("etat_administratif", entity.get("etat_administratif")),
            ("date_creation", entity.get("date_creation")),
        ),
        reliability="A", credibility=1, language="fr", kind="registry",
    )]

    if entity.get("date_creation"):
        hits.append(Hit(
            claim=CLAIM_INCORPORATED, source_name=SOURCE, source_url=url,
            quote=quote_fields(("date_creation", entity["date_creation"]),
                               ("date_mise_a_jour", entity.get("date_mise_a_jour"))),
            reliability="A", credibility=1, language="fr", kind="registry",
        ))

    siege = entity.get("siege") or {}
    if siege.get("adresse"):
        hits.append(Hit(
            claim=CLAIM_OFFICE, source_name=SOURCE, source_url=url,
            quote=quote_fields(("siège", siege.get("adresse")), ("siret", siege.get("siret"))),
            reliability="A", credibility=1, language="fr", kind="registry",
        ))

    hits.append(Hit(
        claim=CLAIM_LEGAL_FORM, source_name=SOURCE, source_url=url,
        quote=quote_fields(
            ("nature_juridique", entity.get("nature_juridique")),
            ("categorie_entreprise", entity.get("categorie_entreprise")),
        ),
        reliability="A", credibility=1, language="fr", kind="registry",
    ))

    if entity.get("tranche_effectif_salarie"):
        hits.append(Hit(
            claim=CLAIM_EMPLOYEES, source_name=SOURCE, source_url=url,
            quote=quote_fields(
                ("tranche_effectif_salarie", entity.get("tranche_effectif_salarie")),
                ("annee_tranche_effectif_salarie", entity.get("annee_tranche_effectif_salarie")),
                ("note", "INSEE band, not a headcount"),
            ),
            reliability="A", credibility=1, language="fr", kind="registry",
        ))

    managers = [d for d in (entity.get("dirigeants") or []) if isinstance(d, dict)]
    if managers:
        listed = []
        for person in managers[:6]:
            who = " ".join(part for part in (
                person.get("prenoms", ""), person.get("nom", "")) if part).strip()
            who = who or person.get("denomination", "") or "—"
            role = person.get("qualite") or person.get("type_dirigeant") or ""
            listed.append(f"{who} ({role})" if role else who)
        hits.append(Hit(
            claim=CLAIM_REPRESENTATION, source_name=SOURCE, source_url=url,
            quote=quote_fields(("dirigeants", " | ".join(listed))),
            reliability="A", credibility=1, language="fr", kind="registry",
        ))

    finances = entity.get("finances") or {}
    if finances:
        year = max(finances)
        figures = finances[year] or {}
        base = dict(source_name=SOURCE, source_url=url, reliability="A",
                    credibility=1, language="fr", kind="financial")
        # Same claim BODACC makes when it announces a deposit of accounts. One
        # publisher reports the figures, the other the court filing: together
        # they carry a HIGH-confidence finding instead of two single-source ones.
        hits.append(Hit(claim=CLAIM_FINANCIALS, quote=quote_fields(
            ("exercice", year),
            ("source", "DGFiP financial data via Annuaire des Entreprises"),
            ("chiffre d'affaires", money(figures["ca"], "EUR") if figures.get("ca") is not None else None),
        ), **base))
        if figures.get("ca") is not None:
            hits.append(Hit(claim=CLAIM_REVENUE, quote=quote_fields(
                ("exercice", year), ("chiffre d'affaires", money(figures["ca"], "EUR"))), **base))
        if figures.get("resultat_net") is not None:
            hits.append(Hit(claim=CLAIM_PROFIT, quote=quote_fields(
                ("exercice", year), ("résultat net", money(figures["resultat_net"], "EUR"))), **base))

    if entity.get("etat_administratif") == "C":
        hits.append(Hit(
            claim=CLAIM_DISSOLVED, source_name=SOURCE, source_url=url,
            quote=quote_fields(("etat_administratif", "C (cessée)"),
                               ("date_fermeture", entity.get("date_fermeture"))),
            reliability="A", credibility=1, language="fr", kind="adverse",
        ))

    return name, hits


def collect(identifier: str, *, client=http.get_json, **_ignored: Any) -> CollectResult:
    siren = "".join(ch for ch in identifier if ch.isdigit())[:9]
    try:
        raw = client(SEARCH_URL, params={"q": siren, "per_page": 1})
    except SourceError as exc:
        raise SourceError(f"recherche-entreprises {siren}: {exc}") from exc

    name, hits = parse_search(siren, raw)
    result = CollectResult(subject=f"{name} (SIREN {siren})", name=name)
    for hit in hits:
        result.add(hit)

    # Prefer the VAT number the register publishes over the derived one; the
    # derivation is correct, but a number read from the source is evidence.
    entity = ((raw or {}).get("results") or [{}])[0]
    published = entity.get("tva") or []
    if published:
        result.vat = str(published[0]).replace(" ", "")
    elif len(siren) == 9:
        result.vat = vat_from_siren(siren)

    # BODACC is a separate official publisher. If it does not answer, the check
    # stays a HOLD with the reason in the document - it never becomes a clean PASS.
    try:
        from . import france_bodacc
        for hit in france_bodacc.collect(siren, client=client):
            result.add(hit)
    except SourceError as exc:
        result.errors.append(f"BODACC: {exc}")
    return result
