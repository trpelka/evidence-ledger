"""Tests for the workarounds that close the free-source gaps.

Every payload below is trimmed from a live answer seen on 2026-11-16. The point
of these tests is not that the parsers run, but that they do not over-attribute:
one wrong award or one wrong insolvency notice would end the product.
"""
import pytest

from intel.assess import PASS, assess
from intel.ledger import Ledger
from intel.monitor import ADDED, CHANGED, GONE, compare, render_changes
from intel.sources import collect, to_facts
from intel.sources.base import (
    CLAIM_CONTRACTS,
    CLAIM_DISSOLVED,
    CLAIM_EXISTS,
    CLAIM_FINANCIALS,
    CLAIM_INSOLVENCY,
    CLAIM_RESTRUCTURING,
    CLAIM_VAT_UNCONFIRMED,
    SourceError,
)
from intel.sources import france, uk
from intel.sources import france_bodacc, uk_open
from intel.sources.eu import ted, vies


# --------------------------------------------------------------- TED one-token

TED_EQUINOR = {"notices": [
    {"publication-number": "762019-2023",
     "winner-name": {"fra": ["Dhumeaux", "Equinox"], "nld": ["Dhumeaux", "Equinox"]},
     "winner-country": ["BEL", "FRA"], "total-value": 1400000,
     "total-value-cur": ["EUR"], "publication-date": "2023-11-01+01:00",
     "buyer-name": {"fra": ["Someone"]}, "notice-title": {"fra": "Other work"}},
    {"publication-number": "28982-2024",
     "winner-name": {"fin": ["Equinor ASA", "Equinor ASA"]},
     "winner-country": ["NOR", "NOR"], "total-value": 28640000,
     "total-value-cur": ["EUR"], "publication-date": "2024-05-02+02:00",
     "buyer-name": {"fin": ["A buyer"]}, "notice-title": {"eng": "Subsea work"}},
    {"publication-number": "777777-2024",
     "winner-name": {"eng": ["Equinor ASA"]},
     "winner-country": ["SWE"], "total-value": 99000000,
     "total-value-cur": ["EUR"], "publication-date": "2024-06-01+02:00"},
]}


def test_ted_finds_a_one_token_winner_in_its_own_country_only():
    hits = ted("Equinor ASA", "NOR", client=lambda *a, **k: TED_EQUINOR)
    awards = [h for h in hits if h.claim == CLAIM_CONTRACTS]
    assert len(awards) == 1
    assert "28982-2024" in awards[0].quote
    assert "28,640,000 EUR" not in awards[0].quote  # source value, not re-formatted
    assert "28640000 EUR" in awards[0].quote
    # Identity corroboration requires the exact name, and is one extra hit.
    identity = [h for h in hits if h.claim == CLAIM_EXISTS]
    assert len(identity) == 1
    assert "named as winner: Equinor ASA" in identity[0].quote
    assert identity[0].source_name == "TED"


def test_ted_does_not_turn_a_swedish_kesko_into_a_finnish_one():
    payload = {"notices": [
        {"publication-number": "1", "winner-name": {"eng": ["Kesko AB"]},
         "winner-country": ["SWE"], "total-value": 1, "total-value-cur": ["SEK"]},
        {"publication-number": "2", "winner-name": {"fin": ["Kesko Oyj"]},
         "winner-country": ["FIN"], "total-value": 310000,
         "total-value-cur": ["EUR"], "publication-date": "2024-01-01+02:00"},
    ]}
    hits = ted("Kesko Oyj", "FIN", client=lambda *a, **k: payload)
    assert [h.claim for h in hits].count(CLAIM_CONTRACTS) == 1
    assert "publication-number: 2" in next(
        h.quote for h in hits if h.claim == CLAIM_CONTRACTS)


def test_ted_does_not_absorb_a_subsidiary_or_a_similar_name():
    payload = {"notices": [
        {"publication-number": "3", "winner-name": {"nld": ["Danone Belux NV"]},
         "winner-country": ["BEL", "FRA"], "total-value": 900000,
         "total-value-cur": ["EUR"]},
    ]}
    assert ted("DANONE", "FRA", client=lambda *a, **k: payload) == []

    # A three-letter core is not an identity; do not even call the API.
    def never_called(*_a, **_k):
        raise AssertionError("a three-letter name must not be searched")

    assert ted("ČEZ, a. s.", "CZE", client=never_called) == []


def test_ted_award_does_not_come_from_a_subsidiary_with_an_extra_token():
    payload = {"notices": [
        {"publication-number": "218278-2024",
         "winner-name": {"eng": ["Novo Nordisk Denmark A/S"]},
         "winner-country": ["DNK"], "total-value": 130000000,
         "total-value-cur": ["EUR"], "publication-date": "2024-02-01+01:00"},
    ]}
    hits = ted("NOVO NORDISK A/S", "DNK", client=lambda *a, **k: payload)
    assert {h.claim for h in hits} == {CLAIM_CONTRACTS}
    assert "Novo Nordisk Denmark A/S" in hits[0].quote


# ------------------------------------------------------------------ VIES retry

def test_vies_retries_a_technical_failure_and_records_the_attempts():
    answers = [
        {"isValid": False, "userError": "MS_UNAVAILABLE", "countryCode": "PL"},
        {"isValid": True, "requestDate": "2026-11-16T12:00:00Z",
         "countryCode": "PL", "vatNumber": "0000000001",
         "name": "SAMPLE TRANSLATIONS SP. Z O.O."},
    ]
    calls = []

    def client(*_a, **_k):
        calls.append(1)
        return answers[len(calls) - 1]

    hits = vies("PL0000000001", subject_name="SAMPLE TRANSLATIONS SP. Z O.O.",
                client=client)
    assert len(calls) == 2
    assert any(h.claim == CLAIM_EXISTS for h in hits)
    assert any("attempts: 2" in h.quote for h in hits)


def test_vies_retries_an_invalid_once_then_stays_unverified():
    calls = []

    def client(*_a, **_k):
        calls.append(1)
        return {"isValid": False, "userError": "INVALID", "countryCode": "FR"}

    hits = vies("FR27552032534", subject_name="DANONE", client=client)
    assert len(calls) == 2
    assert [h.kind for h in hits] == ["unverified"]
    assert hits[0].claim == CLAIM_VAT_UNCONFIRMED
    assert "attempts: 2" in hits[0].quote


# ---------------------------------------------------------------------- BODACC

BODACC = {"results": [
    {"id": "C202601103541", "familleavis": "dpc",
     "familleavis_lib": "Dépôts des comptes", "dateparution": "2026-06-12",
     "depot": '{"dateCloture": "2025-12-31", "typeDepot": "Comptes consolidés et rapports"}',
     "tribunal": "Greffe du Tribunal des Activités Economiques de paris",
     "commercant": "DANONE",
     "url_complete": "https://www.bodacc.fr/pages/annonces-commerciales-detail/?q.id=id:C202601103541"},
    {"id": "C202501100001", "familleavis": "dpc",
     "familleavis_lib": "Dépôts des comptes", "dateparution": "2025-06-12",
     "depot": '{"dateCloture": "2024-12-31", "typeDepot": "Comptes consolidés"}',
     "tribunal": "Greffe du Tribunal de Commerce de Paris"},
    {"id": "A202602191321", "familleavis": "collective",
     "familleavis_lib": "Procédures collectives", "dateparution": "2026-11-15",
     "jugement": '{"nature": "Dépôt de l\'état des créances", "date": "2026-11-05"}',
     "tribunal": "Greffe du Tribunal de Commerce de Soissons"},
    {"id": "C202600000001", "familleavis": "conciliation",
     "familleavis_lib": "Procédures de conciliation", "dateparution": "2026-09-01",
     "jugement": '{"nature": "Conciliation", "date": "2026-08-20"}'},
    {"id": "C202600000002", "familleavis": "radiation",
     "familleavis_lib": "Radiations", "dateparution": "2026-10-01",
     "radiationaurcs": '{"date": "2026-09-30"}'},
]}


def test_bodacc_maps_court_announcements_to_graded_facts():
    hits = france_bodacc.parse_records("552032534", BODACC)
    claims = {h.claim for h in hits}
    assert {CLAIM_FINANCIALS, CLAIM_INSOLVENCY, CLAIM_RESTRUCTURING,
            CLAIM_DISSOLVED} <= claims
    accounts = [h for h in hits if h.claim == CLAIM_FINANCIALS]
    assert len(accounts) == 2
    assert "2025-12-31" in accounts[0].quote
    assert "Comptes consolidés et rapports" in accounts[0].quote
    assert "bodacc.fr" in accounts[0].source_url
    for claim in (CLAIM_INSOLVENCY, CLAIM_RESTRUCTURING, CLAIM_DISSOLVED):
        assert next(h for h in hits if h.claim == claim).kind == "adverse"
    insolvency = next(h for h in hits if h.claim == CLAIM_INSOLVENCY)
    assert "état des créances" in insolvency.quote
    assert "2026-11-05" in insolvency.quote


def test_bodacc_empty_result_is_not_a_clean_bill_of_health():
    assert france_bodacc.parse_records("123456789", {"results": []}) == []


FR_ANNUAIRE = {"results": [{
    "siren": "552032534", "nom_complet": "DANONE",
    "date_creation": "1899-01-01", "etat_administratif": "A",
    "siege": {"adresse": "17 BOULEVARD MALESHERBES", "siret": "55203253400017"},
    "dirigeants": [{"nom": "BERNARD", "prenoms": "ANTOINE", "qualite": "Directeur Général"}],
    "finances": {"2025": {"ca": 27376000000, "resultat_net": 2100000000}},
    "tva": ["FR27552032534"],
}]}

VIES_FR = {"isValid": True, "requestDate": "2026-11-16T12:00:00Z",
           "countryCode": "FR", "vatNumber": "552032534", "name": "DANONE"}


def _fr_client(url, payload=None, params=None, **_k):
    if "recherche-entreprises" in url:
        return FR_ANNUAIRE
    if "bodacc-datadila" in url:
        return {"results": BODACC["results"][:2]}
    if "vies" in url:
        return VIES_FR
    if "ted" in url:
        return {"notices": []}
    raise SourceError(f"unexpected FR URL: {url}")


def test_france_reaches_pass_with_bodacc_and_vies():
    result = collect("FR", "552032534", client=_fr_client, today="2026-11-16")
    names = {h.source_name for h in result.hits}
    assert "BODACC (DILA)" in names
    assert not result.errors
    with Ledger(":memory:") as ledger:
        ledger.add_many(to_facts(result, retrieved_at="2026-11-16"))
        assessment = assess(ledger, result.subject)
    assert assessment.verdict == PASS
    financials = next(f for f in assessment.findings if f.claim == CLAIM_FINANCIALS)
    assert financials.sources == 2  # Annuaire figures + BODACC court filing


# -------------------------------------------------------------------- UK, no key

CF_MONZO = {"hitCount": 1, "noticeList": [{"item": {
    "id": "7776ba31-4225-402b-9e96-05763b025008",
    "noticeIdentifier": "CF-123", "title": "Banking services",
    "awardedSupplier": "MONZO BANK LIMITED,Some Other Supplier",
    "organisationName": "A PUBLIC BUYER", "awardedValue": 1200000,
    "awardedDate": "2026-02-01T00:00:00Z", "noticeType": "Contract",
}}]}

GAZETTE_MONZO = {"entry": [{
    "id": "https://www.thegazette.co.uk/notice/L-1",
    "title": "Resolutions for Winding-up",
    "category": {"@term": "Resolutions for Winding-up"},
    "published": "2026-03-01T00:00:00",
    "content": "<div><p>Company Number: 09446231. Name of Company: "
               "<em class=\"highlight\">MONZO BANK LIMITED</em>.</p></div>",
}]}


def _uk_client(url, payload=None, params=None, **_k):
    if "contractsfinder" in url:
        return CF_MONZO
    if "thegazette" in url:
        return GAZETTE_MONZO
    raise SourceError(f"unexpected UK URL: {url}")


def test_contracts_finder_matches_the_supplier_not_the_tender_text():
    hits = uk_open.contracts_finder("Monzo Bank Limited", client=lambda *a, **k: CF_MONZO)
    claims = {h.claim for h in hits}
    assert {CLAIM_CONTRACTS, CLAIM_EXISTS} <= claims
    award = next(h for h in hits if h.claim == CLAIM_CONTRACTS)
    assert "awardedSupplier: MONZO BANK LIMITED" in award.quote
    assert "Some Other Supplier" not in award.quote
    assert "1,200,000 GBP" in award.quote


def test_gazette_only_attributes_a_notice_that_names_the_exact_company():
    parent = uk_open.gazette("Monzo Bank Limited", client=lambda *a, **k: GAZETTE_MONZO)
    assert len(parent) == 1
    assert parent[0].kind == "adverse"
    subsidiary = {"entry": [{**GAZETTE_MONZO["entry"][0], "content":
        "Name of Company: <em class=\"highlight\">MONZO BANK HOLDINGS LIMITED</em>"}]}
    assert uk_open.gazette("Monzo Bank Limited",
                           client=lambda *a, **k: subsidiary) == []


def test_uk_runs_without_a_key_when_the_name_is_supplied(monkeypatch):
    monkeypatch.delenv(uk.ENV_KEY, raising=False)
    result = collect("GB", "09446231", name="Monzo Bank Limited",
                     client=_uk_client, today="2026-11-16")
    claims = {h.claim for h in result.hits}
    assert {CLAIM_EXISTS, CLAIM_CONTRACTS, CLAIM_INSOLVENCY} <= claims
    assert any("Companies House: no key" in e for e in result.errors)
    assert result.name == "Monzo Bank Limited"


def test_uk_without_a_name_and_without_a_key_fails_loudly(monkeypatch):
    monkeypatch.delenv(uk.ENV_KEY, raising=False)
    with pytest.raises(SourceError) as err:
        collect("GB", "09446231", client=_uk_client)
    assert "--name" in str(err.value)


# -------------------------------------------------------------- snapshots/diff

def test_snapshots_and_diff_show_what_changed():
    from intel.ledger import Fact

    def fact(subject, claim, quote, source="VIES"):
        return Fact(subject=subject, claim=claim, source_name=source,
                    source_url="https://example.test/1", quote=quote,
                    retrieved_at="2026-11-16", reliability="A", credibility=2)

    before = [
        fact("X", CLAIM_EXISTS, "registered name: X ltd"),
        fact("X", CLAIM_CONTRACTS, "award: 100 EUR"),
    ]
    after = [
        fact("X", CLAIM_EXISTS, "registered name: X limited"),
        fact("X", CLAIM_INSOLVENCY, "winding up", source="The Gazette (insolvency)"),
    ]
    with Ledger(":memory:") as led:
        led.save_snapshot("X", before, "2026-10-01")
        led.save_snapshot("X", after, "2026-11-16")
        snaps = led.snapshots("X")
    assert [s["taken_at"] for s in snaps] == ["2026-11-16", "2026-10-01"]

    changes = compare(snaps[1]["facts"], snaps[0]["facts"])
    assert {c.kind for c in changes} == {CHANGED, ADDED, GONE}
    assert len(changes) == 3
    text = render_changes("X", "2026-10-01", "2026-11-16", changes)
    assert "Monitoring report: X" in text
    assert "was:" in text and "now:" in text


def test_diff_cli_writes_a_monitoring_report(tmp_path):
    from intel.cli import main
    from intel.ledger import Fact

    db = tmp_path / "monitor.db"
    out = tmp_path / "changes.md"
    base = Fact(subject="X", claim=CLAIM_EXISTS, source_name="VIES",
                source_url="https://example.test/1", quote="registered name: X ltd",
                retrieved_at="2026-10-01", reliability="A", credibility=2)
    changed = Fact(**{**base.__dict__, "quote": "registered name: X limited",
                      "retrieved_at": "2026-11-16"})
    with Ledger(db) as led:
        led.save_snapshot("X", [base], "2026-10-01")
        led.save_snapshot("X", [changed], "2026-11-16")

    assert main(["--db", str(db), "diff", "--subject", "X", "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8").startswith("# Monitoring report: X")


# ---------------------------------------------------------------------- coverage

def test_coverage_marks_the_markets_that_can_now_reach_pass():
    from intel import coverage
    best = {m.country: m.best for m in coverage.MARKETS}
    assert best["PL"] == best["FR"] == best["NO"] == best["FI"] == "PASS"
    assert best["GB"] == "HOLD"  # unconditional PASS needs the Companies House key
    assert coverage.validate(__import__("intel.sources", fromlist=["ADAPTERS"]).ADAPTERS) == []
