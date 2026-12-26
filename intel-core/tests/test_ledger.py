import pytest

from intel.ledger import Fact, Ledger


@pytest.fixture()
def ledger(tmp_path):
    with Ledger(tmp_path / "l.db") as l:
        yield l


def _fact(**kw):
    base = dict(subject="S", claim="C", source_name="TED",
                source_url="https://ted.europa.eu/1", retrieved_at="2026-11-12",
                language="en", reliability="B", credibility=2, quote="q")
    return Fact(**{**base, **kw})


def test_invalid_grade_is_rejected():
    with pytest.raises(ValueError):
        _fact(reliability="G")
    with pytest.raises(ValueError):
        _fact(credibility=7)


def test_add_is_idempotent(ledger):
    assert ledger.add(_fact()) is True
    assert ledger.add(_fact()) is False
    assert len(ledger.facts("S")) == 1


def test_retrieved_at_defaults_to_today(ledger):
    ledger.add(_fact(retrieved_at=""))
    assert ledger.facts("S")[0].retrieved_at


def test_grade_and_rank_order_strength(ledger):
    assert _fact(reliability="A", credibility=1).grade == "A1"
    assert _fact(reliability="A", credibility=4).rank < _fact(reliability="C", credibility=1).rank


def test_stats_count_independent_sources(ledger):
    ledger.add(_fact(source_name="TED", claim="C1"))
    ledger.add(_fact(source_name="BZP", claim="C1", source_url="https://bzp/1"))
    s = ledger.stats("S")
    assert s["facts"] == 2
    assert s["sources"] == 2
    assert s["single_source_claims"] == 0
    assert s["best"] == "B2"


def test_import_csv_skips_identical_rows(ledger, tmp_path):
    p = tmp_path / "f.csv"
    p.write_text(
        "subject,claim,source_name,source_url,retrieved_at,language,reliability,credibility,quote,kind\n"
        'S,C,TED,https://t/1,2026-11-12,en,B,2,"q",award\n'
        'S,C,TED,https://t/1,2026-11-12,en,B,2,"q",award\n',
        encoding="utf-8")
    assert ledger.import_csv(p) == 1


def test_subjects_lists_counts(ledger):
    ledger.add(_fact(subject="A"))
    ledger.add(_fact(subject="B", source_url="https://x/2"))
    assert dict(ledger.subjects())["A"] == 1
