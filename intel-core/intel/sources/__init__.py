"""Source adapters, one per market, plus the two EU-wide checks.

`collect()` is the only entry point the rest of the program needs:

    result = collect("PL", "0000000001")          # KRS + VAT + VIES + TED
    facts  = to_facts(result)                     # ready for the ledger

Each adapter reports what it saw and how well it is graded. None of them decides
confidence or a verdict - that stays in `intel.assess`, where the rules are
visible and tested.
"""
from __future__ import annotations

from typing import Any

from . import czech, denmark, eu, finland, france, norway, poland, uk
from .base import CollectResult, Hit, SourceError

ADAPTERS = {
    module.COUNTRY: module
    for module in (poland, uk, norway, denmark, france, finland, czech)
}

__all__ = ["ADAPTERS", "CollectResult", "Hit", "SourceError", "collect",
           "to_facts", "countries"]


def countries() -> list[str]:
    return sorted(ADAPTERS)


def collect(
    country: str,
    identifier: str,
    *,
    client: Any = None,
    with_vies: bool = True,
    with_ted: bool = True,
    today: str | None = None,
    name: str = "",
) -> CollectResult:
    """Run the national adapter, then corroborate through VIES and TED.

    A national register that does not answer is fatal: there is no subject to
    report on. A corroborating source that does not answer is recorded in
    `result.errors` and lowers the achievable verdict - which is the honest
    outcome, and visible in the document.
    """
    code = country.strip().upper()
    adapter = ADAPTERS.get(code)
    if adapter is None:
        raise SourceError(
            f"no source adapter for {country!r}; available: {', '.join(countries())}")

    kwargs: dict[str, Any] = {"today": today, "name": name}
    if client is not None:
        kwargs["client"] = client
    result = adapter.collect(identifier, **kwargs)

    if with_vies and getattr(adapter, "VIES", False) and result.vat:
        try:
            vies_kwargs: dict[str, Any] = {"subject_name": result.name}
            if client is not None:
                vies_kwargs["client"] = client
            for hit in eu.vies(result.vat, **vies_kwargs):
                result.add(hit)
        except SourceError as exc:
            result.errors.append(f"VIES: {exc}")

    if with_ted:
        try:
            ted_kwargs: dict[str, Any] = {}
            if client is not None:
                ted_kwargs["client"] = client
            for hit in eu.ted(result.name, adapter.ISO3, **ted_kwargs):
                result.add(hit)
        except SourceError as exc:
            result.errors.append(f"TED: {exc}")

    return result


def to_facts(result: CollectResult, retrieved_at: str = "") -> list:
    """Convert collector output into ledger rows. Imported lazily to keep the
    adapter layer free of storage concerns."""
    from ..ledger import Fact

    return [
        Fact(
            subject=result.subject,
            claim=hit.claim,
            source_name=hit.source_name,
            source_url=hit.source_url,
            retrieved_at=retrieved_at,
            language=hit.language,
            reliability=hit.reliability,
            credibility=hit.credibility,
            quote=hit.quote,
            kind=hit.kind,
        )
        for hit in result.hits
    ]
