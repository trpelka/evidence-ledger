"""Assessment: turn graded facts into a judgement, or refuse to.

The rule that makes this worth paying for: an assessment cannot be published on
one source, or on sources nobody can vouch for. The refusal names exactly what
evidence would unlock it, which is also the sales conversation.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .ledger import Fact, Ledger

HIGH, MODERATE, LOW = "HIGH", "MODERATE", "LOW"
PASS, HOLD, REFUSE = "PASS", "HOLD", "REFUSE"

# The publication verdict says whether the evidence can carry a document.
# Subject risk says whether what the document found is bad news. They are
# different questions and must never be shown as one number: a well-evidenced
# report on a company with a material discrepancy is PASS / MEDIUM, not FAIL.
RISK_LOW, RISK_MEDIUM, RISK_HIGH = "LOW", "MEDIUM", "HIGH"
ADVERSE_KINDS = {"adverse"}
DISCREPANCY_KINDS = {"discrepancy"}


@dataclass
class Finding:
    claim: str
    confidence: str
    facts: list[Fact]
    reason: str

    @property
    def sources(self) -> int:
        return len({f.source_name for f in self.facts})


@dataclass
class Assessment:
    subject: str
    findings: list[Finding]
    verdict: str
    confidence: str
    sources: int
    languages: list[str]
    missing: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    reversal: list[str] = field(default_factory=list)
    subject_risk: str = RISK_LOW

    @property
    def is_publishable(self) -> bool:
        return self.verdict != REFUSE


def _confidence(facts: list[Fact]) -> tuple[str, str]:
    """Derive confidence. Never asserted, always computed from the grades."""
    if not facts:
        return LOW, "no evidence"
    best = min(facts, key=lambda f: f.rank)
    independent = len({f.source_name for f in facts})
    rel_index = "ABCDEF".index(best.reliability)

    if rel_index <= 1 and best.credibility <= 2 and independent >= 2:
        return HIGH, f"best {best.grade} and {independent} independent sources"
    if rel_index <= 2 and best.credibility <= 3:
        return MODERATE, f"best {best.grade}" + (
            "" if independent >= 2 else ", single source")
    return LOW, f"best {best.grade}, unverified"


def assess(ledger: Ledger, subject: str) -> Assessment:
    facts = ledger.facts(subject)
    if not facts:
        return Assessment(subject, [], REFUSE, LOW, 0, [],
                          missing=[f"no evidence recorded for {subject!r}"])

    by_claim: dict[str, list[Fact]] = {}
    for f in facts:
        by_claim.setdefault(f.claim, []).append(f)

    findings: list[Finding] = []
    for claim, group in by_claim.items():
        label, reason = _confidence(group)
        findings.append(Finding(claim, label, sorted(group, key=lambda f: f.rank), reason))
    findings.sort(key=lambda f: ({HIGH: 0, MODERATE: 1, LOW: 2}[f.confidence],
                                -f.sources, f.claim))

    sources = len({f.source_name for f in facts})
    languages = sorted({f.language for f in facts})
    best_rank = min(f.rank for f in facts)
    high = sum(1 for f in findings if f.confidence == HIGH)

    # ---- the gate
    missing: list[str] = []
    if best_rank[0] <= 2 and best_rank[1] <= 3:
        evidence_ok = True
    else:
        evidence_ok = False
        missing.append("at least one source graded C3 or better "
                       "(a primary document, not a summary)")

    if sources < 2:
        missing.append(f"a second independent source (currently {sources})")
        verdict = REFUSE
    elif not evidence_ok:
        verdict = REFUSE
    elif high == 0 or sources < 3:
        verdict = HOLD
        if high == 0:
            missing.append("a second independent source for any single claim, "
                           "which is what raises a finding from MODERATE to HIGH")
        if sources < 3:
            missing.append(f"a third independent source (currently {sources})")
    else:
        verdict = PASS

    overall = HIGH if verdict == PASS else MODERATE if verdict == HOLD else LOW

    limitations: list[str] = []
    if len(languages) == 1:
        limitations.append(
            f"single-language sourcing ({languages[0]}) - a claim repeated in one "
            "language is one source, not many")
    single = [f for f in findings if f.sources == 1]
    if single:
        limitations.append(
            f"Single-source findings: {len(single)} of {len(findings)}")
    low = [f for f in findings if f.confidence == LOW]
    if low:
        limitations.append(f"Unverified findings labelled LOW: {len(low)}")

    reversal: list[str] = [
        f"a primary document contradicting “{f.claim}”" for f in single[:3]
    ]
    reversal.append("a newer award or contract notice for the same buyer and subject")
    if len(languages) < 3:
        reversal.append("evidence in a language not yet covered by this collection")

    # ---- risk, kept separate from whether the document may be published
    adverse = [f for f in findings if any(x.kind in ADVERSE_KINDS for x in f.facts)]
    discrep = [f for f in findings if any(x.kind in DISCREPANCY_KINDS for x in f.facts)]
    if any(f.confidence == HIGH for f in adverse):
        risk = RISK_HIGH
    elif adverse or discrep:
        risk = RISK_MEDIUM
    else:
        risk = RISK_LOW

    return Assessment(subject, findings, verdict, overall, sources, languages,
                      missing, limitations, reversal, risk)
