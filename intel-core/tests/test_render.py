import pytest

from intel.assess import assess
from intel.ledger import Fact, Ledger
from intel.render import render_html, render_markdown


@pytest.fixture()
def ledger(tmp_path):
    with Ledger(tmp_path / "l.db") as l:
        yield l


def seed(ledger):
    for claim, src, rel, cred, lang in [
        ("Fact one", "TED", "B", 2, "en"),
        ("Fact one", "BZP", "B", 2, "pl"),
        ("Fact two", "Registry", "B", 3, "de"),
    ]:
        ledger.add(Fact(subject="S", claim=claim, source_name=src,
                        source_url=f"https://{src.lower()}/1", retrieved_at="2026-11-12",
                        language=lang, reliability=rel, credibility=cred, quote="verbatim line"))


def test_published_markdown_has_register_and_grades(ledger):
    seed(ledger)
    md = render_markdown(assess(ledger, "S"))
    assert "Source register" in md
    assert "B2" in md
    assert "verbatim line" in md
    assert "What would change this assessment" in md


def test_refused_markdown_says_why_and_lists_missing(ledger):
    ledger.add(Fact(subject="S", claim="Only claim", source_name="Blog", retrieved_at="2026-11-12",
                    reliability="E", credibility=5))
    md = render_markdown(assess(ledger, "S"))
    assert "Not published" in md
    assert "What is missing" in md
    assert "Source register" not in md


def test_polish_labels(ledger):
    seed(ledger)
    md = render_markdown(assess(ledger, "S"), lang="pl")
    assert "Ocena źródłowa" in md
    assert "Rejestr źródeł" in md


def test_html_escapes_and_includes_confidence_class(ledger):
    seed(ledger)
    h = render_html(assess(ledger, "S"))
    assert h.startswith("<!doctype html>")
    assert 'class="high"' in h
    assert "<table>" in h


def test_html_refusal_is_a_refusal_page(ledger):
    h = render_html(assess(ledger, "nothing here"))
    assert "Not published" in h


def test_quote_pipes_do_not_break_the_table(ledger):
    ledger.add(Fact(subject="S", claim="C", source_name="TED", retrieved_at="2026-11-12",
                    reliability="B", credibility=2, quote="a | b"))
    ledger.add(Fact(subject="S", claim="C", source_name="BZP", retrieved_at="2026-11-12",
                    reliability="B", credibility=2))
    ledger.add(Fact(subject="S", claim="D", source_name="Registry", retrieved_at="2026-11-12"))
    md = render_markdown(assess(ledger, "S"))
    row = next(line for line in md.splitlines() if "a \\| b" in line)
    # 5 cells means 6 structural pipes; the escaped pipe must not count as one
    assert row.count("|") - row.count("\\|") == 6
