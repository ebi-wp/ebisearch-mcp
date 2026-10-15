"""Tests for the small text helpers."""

from ebisearch_mcp.helpers.text import clean_text, first_text, shorten


def test_first_text_joins_values_and_ignores_empty_and_repeated_ones() -> None:
    assert first_text(["BRCA1", "", "  RNF53 ", "BRCA1"]) == "BRCA1; RNF53"
    assert first_text([]) is None
    assert first_text(None) is None
    assert first_text("single") == "single"


def test_clean_text_removes_html_and_extra_spaces() -> None:
    assert clean_text("<title>Abstract</title>  <p>DNA &amp; repair</p>") == (
        "Abstract DNA & repair"
    )


def test_shorten_cuts_at_a_word_and_marks_the_cut() -> None:
    assert shorten("short", 10) == "short"
    assert shorten(None, 10) is None
    cut = shorten("BRCA1 is involved in DNA repair", 20)
    assert cut == "BRCA1 is involved…"
    assert len(cut) <= 20
