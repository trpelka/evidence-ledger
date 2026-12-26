import pytest

from intel.assess import (HIGH, HOLD, LOW, PASS, REFUSE, RISK_HIGH, RISK_LOW,
                          RISK_MEDIUM, assess)
from intel.ledger import Fact, Ledger


@pytest.fixture()
def ledger(tmp_path):
    with Ledger(tmp_path / "l.db") as l:
        yield l


def add(ledger, claim, source, reliability="B", credibility=2, language="en", url=None,
        kind="notice"):
    ledger.add(Fact(
        subject="S", claim=claim, source_name=source,
        source_url=url or f"https://{source.lower()}/x",
        retrieved_at="2026-11-12", language=language,
        reliability=reliability, credibility=credibility, kind=kind,
    ))


def test_no_evidence_refuses(ledger):
    a = assess(ledger, "S")
    assert a.verdict == REFUSE
    assert not a.is_publishable
    assert "no evidence" in a.missing[0]


def test_single_source_refuses(ledger):
    add(ledger, "C1", "TED")
    add(ledger, "C2", "TED")
    a = assess(ledger, "S")
    assert a.verdict == REFUSE
    assert any("second independent source" in m for m in a.missing)


def test_low_grade_refuses_even_with_many_sources(ledger):
    for src in ("Blog", "Forum", "Tweet"):
        add(ledger, "C1", src, reliability="E", credibility=5)
    a = assess(ledger, "S")
    assert a.verdict == REFUSE
    assert any("C3 or better" in m for m in a.missing)


def test_three_sources_without_corroboration_holds(ledger):
    add(ledger, "C1", "TED")
    add(ledger, "C2", "BZP")
    add(ledger, "C3", "Press", reliability="E", credibility=5)
    a = assess(ledger, "S")
    assert a.verdict == HOLD
    assert a.confidence != HIGH


def test_corroborated_claim_reaches_high_and_passes(ledger):
    add(ledger, "Same fact", "TED")
    add(ledger, "Same fact", "BZP")
    add(ledger, "Another fact", "Registry")
    a = assess(ledger, "S")
    finding = next(f for f in a.findings if f.claim == "Same fact")
    assert finding.confidence == HIGH
    assert a.verdict == PASS
    assert a.is_publishable


def test_single_language_is_flagged_as_a_limitation(ledger):
    add(ledger, "A", "TED", language="en")
    add(ledger, "A", "BZP", language="en")
    add(ledger, "B", "Registry", language="en")
    a = assess(ledger, "S")
    assert any("single-language" in x for x in a.limitations)


def test_reversal_conditions_are_generated_from_weak_claims(ledger):
    add(ledger, "Only one source says this", "TED")
    add(ledger, "Corroborated", "TED", url="https://ted/2")
    add(ledger, "Corroborated", "BZP")
    add(ledger, "Third", "Registry")
    a = assess(ledger, "S")
    assert any("Only one source" in x for x in a.reversal)


def test_findings_sorted_strongest_first(ledger):
    add(ledger, "Weak", "Blog", reliability="E", credibility=5)
    add(ledger, "Strong", "TED")
    add(ledger, "Strong", "BZP")
    add(ledger, "Filler", "Registry")
    a = assess(ledger, "S")
    assert a.findings[0].claim == "Strong"
    assert a.findings[-1].confidence == LOW


def test_discrepancy_is_publishable_but_raises_subject_risk(ledger):
    # a well-evidenced inconsistency: publishable, but not a clean bill
    add(ledger, "Claim A", "TED", kind="discrepancy")
    add(ledger, "Claim A", "Site", reliability="E", credibility=5, kind="discrepancy")
    add(ledger, "Identity", "KRS")
    add(ledger, "Identity", "VAT", url="https://vat/1")
    a = assess(ledger, "S")
    assert a.verdict == PASS
    assert a.subject_risk == RISK_MEDIUM


def test_adverse_finding_drives_high_risk(ledger):
    add(ledger, "Sanctioned", "OJ", reliability="A", credibility=1, kind="adverse")
    add(ledger, "Sanctioned", "Second", reliability="A", credibility=1,
        kind="adverse", url="https://second/1")
    add(ledger, "Identity", "KRS")
    a = assess(ledger, "S")
    assert a.subject_risk == RISK_HIGH


def test_clean_evidence_is_low_risk(ledger):
    add(ledger, "Identity", "KRS")
    add(ledger, "Identity", "VAT", url="https://vat/1")
    add(ledger, "Contracts", "TED")
    a = assess(ledger, "S")
    assert a.subject_risk == RISK_LOW
