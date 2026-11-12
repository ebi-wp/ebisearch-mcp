"""Tests for building entries, shared by multi-search and get-entries."""

from ebisearch_mcp.models.entries import EBIEntry, build_entry, describe_fields
from ebisearch_mcp.models.get_entries import entries_result_from_ebi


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


def test_entry_dates_are_described_as_database_dates() -> None:
    descriptions = describe_fields(
        {"creation_date": "Creation date", "last_modification_date": "Last change"},
        ["creation_date", "last_modification_date"],
    )

    assert descriptions["creation_date"].startswith("Creation date (when this entry")
    assert "not a date in the biology" in descriptions["creation_date"]
    assert "last changed in the database" in descriptions["last_modification_date"]


def test_every_entry_names_the_domain_it_is_from() -> None:
    entry = build_entry("uniprot", EBIEntry(id="GFP_AEQVI", acc="P42212"))
    result = entries_result_from_ebi(
        "uniprot",
        "UniProtKB",
        {},
        ["P42212"],
        {"entries": [{"id": "GFP_AEQVI", "acc": "P42212"}]},
        max_chars=1000,
    )

    assert entry.domain == "uniprot"
    assert result.entries[0].domain == "uniprot"
