"""Tests for turning EBI Search's answer for entries by ID into the result."""

from typing import Any

import pytest

from ebisearch_mcp.exceptions import InvalidQueryError, UnexpectedResponseError
from ebisearch_mcp.models.get_entries import CONTINUED_NOTE, entries_result_from_ebi

LONG_TEXT = "word " * 200  # 1,000 characters


def build(
    ids: list[str], entries: Any, max_chars: int = 100_000, **options: Any
) -> Any:
    return entries_result_from_ebi(
        "europepmc",
        "Europe PMC",
        {"name": "Name", "description": "Description"},
        ids,
        {"entries": entries},
        max_chars=max_chars,
        **options,
    )


def paper(entry_id: str, text: str = "A short abstract") -> dict[str, Any]:
    return {"id": entry_id, "fields": {"name": ["A paper"], "description": [text]}}


def test_text_is_returned_whole() -> None:
    [entry] = build(["1"], [paper("1", LONG_TEXT)]).entries

    assert entry.fields["description"] == LONG_TEXT.strip()
    assert entry.fields_continued == {}


def test_the_answer_starts_with_its_status_then_how_to_cite_its_entries() -> None:
    result = build(["PPR1354254"], [paper("PPR1354254")])

    assert list(result.model_dump())[:2] == ["status", "cite"]
    assert result.cite is not None
    assert "e.g. Europe PMC PPR1354254 (https://www.ebi.ac.uk/" in result.cite


def test_without_entries_there_is_nothing_to_cite() -> None:
    assert build(["missing"], []).cite is None


def test_ids_ebi_search_left_out_are_listed_as_not_found() -> None:
    result = build(["1", "missing", "2"], [paper("1"), paper("2")])

    assert [entry.id for entry in result.entries] == ["1", "2"]
    assert result.not_found == ["missing"]


def test_entries_come_back_in_the_order_requested() -> None:
    result = build(["2", "1"], [paper("1"), paper("2")])

    assert [entry.id for entry in result.entries] == ["2", "1"]


def test_ids_match_either_identifier_ignoring_case() -> None:
    entry = {"id": "BRCA1_HUMAN", "acc": "P38398"}

    result = build(["p38398", "brca1_human"], [entry])

    assert [e.id for e in result.entries] == ["P38398"]
    assert result.not_found == []


def test_entries_that_do_not_fit_are_listed_for_the_next_call() -> None:
    entries = [paper(str(n), LONG_TEXT) for n in range(5)]

    result = build([str(n) for n in range(5)], entries, max_chars=2_500)

    assert [entry.id for entry in result.entries] == ["0", "1"]
    assert result.not_included == ["2", "3", "4"]
    assert all(entry.fields_continued == {} for entry in result.entries)


def test_once_an_entry_does_not_fit_later_ones_wait_too() -> None:
    entries = [paper("big", LONG_TEXT), paper("small")]

    result = build(["small", "big", "small2"], [*entries, paper("small2")], 1_000)

    assert [entry.id for entry in result.entries] == ["small"]
    assert result.not_included == ["big", "small2"]


def test_an_entry_too_long_on_its_own_says_where_it_continues() -> None:
    result = build(["1"], [paper("1", LONG_TEXT)], max_chars=1_000)

    [entry] = result.entries
    shown = entry.fields["description"]
    assert len("name") + len("A paper") + len("description") + len(shown) == 1_000
    assert entry.fields_continued == {"description": len(shown)}
    assert result.not_included == []


def test_short_fields_come_whole_when_a_long_one_is_split() -> None:
    entry = {
        "id": "1",
        "fields": {
            "description": [LONG_TEXT],
            "name": ["A paper"],
            "journal": ["A journal"],
        },
    }

    [shown] = build(["1"], [entry], max_chars=500).entries

    assert shown.fields["name"] == "A paper"
    assert shown.fields["journal"] == "A journal"
    assert list(shown.fields) == ["description", "name", "journal"]
    assert shown.fields_continued == {"description": len(shown.fields["description"])}


def test_reading_on_returns_the_rest_of_one_field_in_parts() -> None:
    text = LONG_TEXT.strip()
    parts = []
    start = 0
    while True:
        [entry] = build(
            ["1"], [paper("1", LONG_TEXT)], 400, field="description", start=start
        ).entries
        parts.append(entry.fields["description"])
        if "description" not in entry.fields_continued:
            break
        start = entry.fields_continued["description"]

    assert "".join(parts) == text
    assert len(parts) == 3


def test_reading_past_the_end_is_explained() -> None:
    with pytest.raises(InvalidQueryError, match="past the end"):
        build(["1"], [paper("1")], field="description", start=10_000)


def test_only_fields_in_use_are_described() -> None:
    result = build(["1"], [{"id": "1", "fields": {"name": ["A paper"]}}])

    assert result.field_descriptions == {"name": "Name"}


def test_notes_are_passed_on() -> None:
    assert build(["1"], [paper("1")], notes=["a note"]).notes == ["a note"]


def test_text_not_shown_yet_is_pointed_out() -> None:
    result = build(["1"], [paper("1", LONG_TEXT)], max_chars=300, notes=["a note"])

    assert result.notes == ["a note", CONTINUED_NOTE]


def test_reading_on_points_out_text_still_not_shown() -> None:
    options = {"max_chars": 300, "field": "description"}

    middle = build(["1"], [paper("1", LONG_TEXT)], start=300, **options)
    last = build(["1"], [paper("1", LONG_TEXT)], start=900, **options)

    assert middle.notes == [CONTINUED_NOTE]
    assert last.notes == []


def test_unexpected_answers_are_rejected() -> None:
    with pytest.raises(UnexpectedResponseError):
        build(["1"], "not a list")
