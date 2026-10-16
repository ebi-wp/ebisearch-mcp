"""Tests for building entries, shared by multi-search and get-entries."""

from ebisearch_mcp.models.entries import EBIEntry, build_entry, describe_fields


def test_text_is_shortened_only_when_a_limit_is_given() -> None:
    entry = EBIEntry(id="X", fields={"abstract": ["word " * 100]})

    shortened = build_entry("db", entry, text_max_chars=300)
    whole = build_entry("db", entry)

    assert shortened.fields_shortened == ["abstract"]
    assert len(shortened.fields["abstract"]) <= 300
    assert whole.fields_shortened == []
    assert whole.fields["abstract"] == ("word " * 100).strip()


def test_descriptions_cover_only_fields_in_use() -> None:
    entry = build_entry("db", EBIEntry(id="X", fields={"name": ["A"]}))

    assert describe_fields({"name": "Name", "other": "Other"}, entry.fields) == {
        "name": "Name"
    }
