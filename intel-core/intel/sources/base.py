"""Shared types for source adapters.

Claims are deliberately generic so the same finding can be corroborated by more
than one source. The specifics live in the verbatim quote, which is what a
reader actually checks. A source adapter never decides confidence or verdict -
it only reports what it saw, with a grade.
"""
from __future__ import annotations

from dataclasses import dataclass, field

CLAIM_EXISTS = "The entity exists and is active"
CLAIM_INCORPORATED = "The registry records an incorporation date"
CLAIM_OFFICE = "The registry records a registered office"
CLAIM_CAPITAL = "The registry records share capital"
CLAIM_EMPLOYEES = "The registry records a workforce size"
CLAIM_NO_BANKRUPTCY = "The registry records no bankruptcy or liquidation"
CLAIM_REVENUE = "The entity reports annual revenue"
CLAIM_PROFIT = "The entity reports an annual result"
CLAIM_ASSETS = "The entity reports total assets"
CLAIM_FINANCIALS = "The entity's financial statements are publicly available"
CLAIM_VAT = "The entity's VAT registration is valid"
CLAIM_VAT_REGISTERED = "The entity is registered in the national VAT register"
CLAIM_VAT_UNCONFIRMED = "VIES does not confirm the VAT number"
CLAIM_BANK_ACCOUNTS = "The entity has disclosed bank accounts to the tax authority"
CLAIM_REPRESENTATION = "The registry records who may represent the entity"
CLAIM_OWNERS = "The registry records the ownership split"
CLAIM_LEGAL_FORM = "The registry records the legal form"
CLAIM_CONTRACTS = "The entity is named as a winner in public contract awards"


CLAIM_VAT_INACTIVE = "The tax authority does not show an active VAT registration"
CLAIM_VAT_OTHER_ENTITY = "The VAT number is registered to a different legal name"
CLAIM_INSOLVENCY = "The registry records insolvency or restructuring proceedings"
CLAIM_RESTRUCTURING = "The court records a preventive conciliation or restructuring procedure"
CLAIM_DISSOLVED = "The registry records the entity as dissolved or struck off"


class SourceError(RuntimeError):
    """A source did not answer, or answered with something unusable."""


def quote_fields(*pairs: tuple[str, object]) -> str:
    """Build the verbatim quote for a fact.

    The quote is never a paraphrase: it is the source's own labels and values,
    joined. That is what a reader checks the claim against, so it has to be the
    field values, not our sentence about them.
    """
    parts = []
    for label, value in pairs:
        if value is None or value == "" or value == [] or value == {}:
            continue
        parts.append(f"{label}: {value}")
    return "; ".join(parts)


def pick_text(value: object) -> str:
    """KRS and TED both return text as str or {lang: [str]}. Take the first."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for _, item in sorted(value.items()):
            if isinstance(item, list) and item:
                return str(item[0])
            if isinstance(item, str) and item:
                return item
    if isinstance(value, list) and value:
        return str(value[0])
    return ""


def money(amount: object, currency: object) -> str:
    """Format an amount the way an accountant reads it, without inventing digits."""
    if amount is None or amount == "":
        return ""
    try:
        number = float(str(amount).replace(" ", "").replace(",", "."))
    except ValueError:
        return f"{amount} {currency or ''}".strip()
    rendered = f"{number:,.2f}".rstrip("0").rstrip(".")
    return f"{rendered} {currency or ''}".strip()


@dataclass(frozen=True)
class Hit:
    claim: str
    source_name: str
    source_url: str
    quote: str
    reliability: str = "A"
    credibility: int = 1
    language: str = "en"
    kind: str = "registry"


@dataclass
class CollectResult:
    subject: str
    name: str
    hits: list[Hit] = field(default_factory=list)
    vat: str | None = None
    errors: list[str] = field(default_factory=list)

    def add(self, hit: Hit) -> None:
        self.hits.append(hit)
