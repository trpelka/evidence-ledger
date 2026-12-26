"""Canonical data model. Everything serialises to plain JSON."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def lead_id_of(value: Any) -> str:
    """Row IDs may be qualified ('VT-03 / UNGM-325294'); lead ID is the prefix."""
    return str(value or "").split("/")[0].strip()


CANONICAL_FIELDS = (
    "organisation", "title", "service_line", "country_region", "value",
    "deadline", "status", "eligibility", "route", "prime_contractor",
    "original_url", "retrieved", "relevance", "confidence",
)
# 15-column client register (ID + 14 canonical fields)
PACK_COLUMNS = [
    "ID", "Organisation", "Title", "Service line", "Country/Region", "Value",
    "Deadline", "Status", "Eligibility", "Route", "Prime contractor",
    "Original URL", "Retrieved", "Relevance", "Confidence",
]
PACK_KEYS = ["id"] + list(CANONICAL_FIELDS)

SEVERITY_ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2, "INFO": 3}


@dataclass
class Source:
    id: str
    lead_id: str
    text: str
    label: str = ""
    url: str = ""
    kind: str = "text"          # text | html | json | pdf | excerpt
    grade: str = "A2"           # A1 original notice/record | A2 official index | A3 secondary
    retrieved: str = ""
    sha256: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Source":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class Claim:
    id: str
    lead_id: str
    field: str
    assertion: str
    source_id: str = ""          # empty = all sources of the lead
    quote: str = ""              # exact grounding quote supplied by the drafter
    quotes: list[str] = field(default_factory=list)  # multiple quotes for cross-source claims
    mode: str = "assert"         # assert | absent | quote

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Claim":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class Flag:
    id: str
    lead_id: str
    rule: str
    severity: str                # HIGH | MEDIUM | LOW | INFO
    message: str
    quotes: list[str] = field(default_factory=list)
    source_ids: list[str] = field(default_factory=list)
    suggestion: str = ""
    status: str = "open"         # open | disclosed (conflict explicitly shown to client)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Flag":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class Fact:
    lead_id: str
    field: str
    value: str
    quotes: list[str] = field(default_factory=list)
    source_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Fact":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class ClaimResult:
    id: str
    lead_id: str
    field: str
    assertion: str
    verdict: str                 # SUPPORTED | CONTRADICTED | UNSUPPORTED | UNVERIFIED | FLAGGED
    evidence: list[str] = field(default_factory=list)
    flag_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ClaimResult":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class AuditResult:
    run_id: str
    timestamp: str
    sources: list[dict[str, Any]]
    facts: list[Fact]
    flags: list[Flag]
    claims: list[ClaimResult]
    grades: dict[str, str]
    token_estimate: int = 0

    @property
    def blocking(self) -> list[Flag]:
        return [f for f in self.flags if f.severity == "HIGH" and f.status == "open"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "timestamp": self.timestamp,
            "sources": self.sources,
            "facts": [f.to_dict() for f in self.facts],
            "flags": [f.to_dict() for f in self.flags],
            "claims": [c.to_dict() for c in self.claims],
            "grades": self.grades,
            "token_estimate": self.token_estimate,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "AuditResult":
        return cls(
            run_id=d.get("run_id", ""),
            timestamp=d.get("timestamp", ""),
            sources=d.get("sources", []),
            facts=[Fact.from_dict(x) for x in d.get("facts", [])],
            flags=[Flag.from_dict(x) for x in d.get("flags", [])],
            claims=[ClaimResult.from_dict(x) for x in d.get("claims", [])],
            grades=d.get("grades", {}),
            token_estimate=d.get("token_estimate", 0),
        )
