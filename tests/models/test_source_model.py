"""Tests for the source block added to every tool's result."""

from datetime import UTC, datetime, timedelta

from ebisearch_mcp.models.get_entries import GetEntriesResult
from ebisearch_mcp.models.source import Source
from ebisearch_mcp.observability import VERSION


def test_source_names_ebi_search_and_this_server_version() -> None:
    source = Source.now()

    assert source.name == "EBI Search"
    assert source.url == "https://www.ebi.ac.uk/ebisearch/"
    assert source.terms_of_use == "https://www.ebi.ac.uk/about/terms-of-use/"
    assert source.server_version == VERSION


def test_source_says_when_the_data_was_fetched_in_utc() -> None:
    source = Source.now()

    fetched = datetime.strptime(source.retrieved_at, "%Y-%m-%dT%H:%M:%SZ")
    now = datetime.now(UTC).replace(tzinfo=None)
    assert now - timedelta(seconds=5) <= fetched <= now


def test_results_get_a_source_when_they_are_built() -> None:
    result = GetEntriesResult(
        domain="uniprot",
        domain_name="UniProtKB",
        field_descriptions={},
        entries=[],
        not_found=["P00000"],
        not_included=[],
        notes=[],
    )

    assert result.source.name == "EBI Search"


def test_source_says_how_to_cite_ebi_search() -> None:
    # The publication EBI Search's About page asks for ("How to cite").
    cite = Source.now().cite

    assert (
        "EBI Search: providing discovery tools for biological metadata in 2025" in cite
    )
    assert "doi:10.1093/nar/gkaf359" in cite
