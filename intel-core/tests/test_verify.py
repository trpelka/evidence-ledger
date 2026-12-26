"""Tests for the deterministic evidence checks.

Each test is one thing a reader would catch: a quote that is not a quote, a
source nobody can open, a date that has not happened, two sources that disagree
about the money, one passage reused for several claims.

The two rules that matter most are tested explicitly:
  * a single source is a note, not a blocker - it lowers confidence, and the
    document is still honest;
  * a number comparison is skipped rather than guessed, because a false blocker
    makes an honest report look unpublishable.
"""
from intel.ledger import Fact
from intel.verify import (
    BLOCKER,
    NOTE,
    WARNING,
    _money,
    _to_number,
    verify,
)

GOOD_URL = "https://example.gov/company/1"
GOOD_DATE = "2026-11-16"


def fact(claim="The entity exists and is active", source="KRS", **over) -> Fact:
    data = dict(
        subject="S", claim=claim, source_name=source, source_url=GOOD_URL,
        retrieved_at=GOOD_DATE, language="en", reliability="A", credibility=1,
        quote="nazwa: EXAMPLE SP. Z O.O.; KRS: 0000000001", kind="registry",
    )
    data.update(over)
    return Fact(**data)


def codes(result) -> set[str]:
    return result.codes()


def test_no_facts_is_a_blocker():
    result = verify([])
    assert result.blockers and codes(result) == {"NO_EVIDENCE"}
    assert not result.ok


def test_a_clean_pair_of_sources_passes():
    facts = [
        fact("The entity exists and is active", "KRS"),
        fact("The entity exists and is active", "VAT whitelist",
             source_url="https://example.gov/vat/1",
             quote="name: EXAMPLE SP. Z O.O.; nip: 1234567890"),
    ]
    result = verify(facts, today=GOOD_DATE)
    assert result.ok
    assert "SINGLE_SOURCE" not in codes(result)
    assert result.checked == 2


def test_empty_quote_blocks():
    result = verify([fact(quote="")])
    assert "EMPTY_QUOTE" in codes(result)
    assert not result.ok


def test_missing_url_blocks():
    result = verify([fact(claim="C1"), fact(claim="C2", source="X", source_url="")])
    assert "NO_URL" in codes(result)
    assert not result.ok


def test_missing_date_blocks():
    result = verify([fact(retrieved_at="")])
    assert "NO_DATE" in codes(result)


def test_future_retrieval_blocks_as_one_issue_not_one_per_row():
    facts = [fact("C1", retrieved_at="2026-12-01"),
             fact("C2", "X", retrieved_at="2026-12-01",
                  quote="nazwa: X; KRS: 0000000002")]
    result = verify(facts, today="2026-11-16")
    future = [i for i in result.issues if i.code == "FUTURE_DATE"]
    assert len(future) == 1
    assert "2 fact(s)" in future[0].message


def test_a_quote_that_repeats_the_claim_is_not_evidence():
    claim = "The entity exists and is active in Poland"
    result = verify([fact(claim=claim, quote=claim)])
    assert "NOT_EVIDENCE" in codes(result)


def test_a_single_source_is_a_note_not_a_blocker():
    result = verify([fact()])
    assert result.ok
    issue = next(i for i in result.issues if i.code == "SINGLE_SOURCE")
    assert issue.level == NOTE


def test_a_weak_source_is_a_warning_not_a_blocker():
    result = verify([fact(reliability="D", credibility=3)])
    assert result.ok
    issue = next(i for i in result.issues if i.code == "WEAK_SOURCE")
    assert issue.level == WARNING


def test_two_sources_disagreeing_on_revenue_blocks():
    claim = "The entity reports annual revenue"
    facts = [
        fact(claim, "Register", quote="exercice: 2025; chiffre d'affaires: 10,000,000 EUR"),
        fact(claim, "Accounts", source_url="https://example.gov/accounts",
             quote="periode: 2025; revenue 12,500,000 EUR"),
    ]
    result = verify(facts)
    assert "CONTRADICTION" in codes(result)
    assert not result.ok


def test_the_same_amount_in_two_number_formats_is_not_a_contradiction():
    claim = "The entity reports annual revenue"
    facts = [
        fact(claim, "Register", quote="chiffre d'affaires: 10,000,000 EUR"),
        fact(claim, "Accounts", source_url="https://example.gov/accounts",
             quote="umsatz 10.000.000 EUR"),
    ]
    assert "CONTRADICTION" not in codes(verify(facts))


def test_different_currencies_are_not_a_contradiction():
    claim = "The registry records share capital"
    facts = [
        fact(claim, "KRS", quote="kapitał zakładowy: 5000,00; waluta: PLN"),
        fact(claim, "Enhetsregisteret", source_url="https://example.gov/no",
             quote="kapital: 5,976,872,600 NOK"),
    ]
    assert "CONTRADICTION" not in codes(verify(facts))


def test_workforce_size_is_not_compared_as_an_amount():
    # France reports an INSEE band (42), Norway a headcount (21182). Treating
    # those as the same number would be a false accusation.
    claim = "The registry records a workforce size"
    facts = [
        fact(claim, "INSEE", quote="tranche_effectif_salarie: 42; annee: 2024"),
        fact(claim, "Enhetsregisteret", source_url="https://example.gov/no",
             quote="antallAnsatte: 21182"),
    ]
    assert "CONTRADICTION" not in codes(verify(facts))


def test_one_passage_cited_for_two_claims_is_flagged():
    quote = "Exercice 2025: chiffre d'affaires 10,000,000 EUR; résultat 2,000,000 EUR"
    facts = [
        fact("The entity reports annual revenue", "Register", quote=quote),
        fact("The entity reports an annual result", "Register", quote=quote),
    ]
    result = verify(facts)
    assert "REUSED_EVIDENCE" in codes(result)
    assert result.ok  # a warning, because one source can legitimately contain both


def test_number_parsing_handles_both_grouping_conventions():
    assert _to_number("5,976,872,600") == 5976872600
    assert _to_number("5.976.872.600") == 5976872600
    assert _to_number("5000,00") == 5000
    assert _to_number("5,000.00") == 5000
    assert _to_number("2.100.000.000,00") == 2100000000
    assert _to_number("not a number") is None


def test_money_finds_amounts_next_to_a_currency_only():
    assert _money("kapitał zakładowy: 5000,00; waluta: PLN") == [(5000, "PLN")]
    assert _money("11,904,000,000 USD") == [(11904000000, "USD")]
    assert _money("stanZDnia: 10.07.2026; numerOstatniegoWpisu: 16") == []


def test_blocker_level_is_reported_separately_from_notes():
    result = verify([fact(), fact("C2", "X", source_url="",
                                  quote="nazwa: SOMETHING ELSE; KRS: 0000000009")])
    assert [i.code for i in result.by_level(BLOCKER)] == ["NO_URL"]
    assert any(i.level == NOTE for i in result.issues)
