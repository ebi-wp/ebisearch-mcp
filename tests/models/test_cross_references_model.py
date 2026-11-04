"""Tests for turning EBI Search's cross-reference answers into links."""

from typing import Any

import pytest

from ebisearch_mcp.exceptions import UnexpectedResponseError
from ebisearch_mcp.models.catalogue import Catalogue
from ebisearch_mcp.models.cross_references import (
    linked_domains_from_ebi,
    target_links_from_ebi,
)


@pytest.fixture
def catalogue(catalogue_response: dict[str, Any]) -> Catalogue:
    return Catalogue.from_ebi_response(catalogue_response)


def test_linked_domains_come_most_links_first_with_names(
    link_responses: dict[str, Any], catalogue: Catalogue
) -> None:
    linked = linked_domains_from_ebi(
        link_responses["xref_uniprot_P38398"], catalogue, 120
    )

    assert len(linked) == 15
    assert [d.linked_entries for d in linked] == sorted(
        (d.linked_entries for d in linked), reverse=True
    )
    assert (linked[0].domain, linked[0].linked_entries) == ("interpro7_domain", 14)
    uniprot = next(d for d in linked if d.domain == "uniprot")
    assert uniprot.name == "UniProtKB"
    assert uniprot.description


def test_linked_domains_without_the_catalogue_have_no_names(
    link_responses: dict[str, Any],
) -> None:
    linked = linked_domains_from_ebi(link_responses["xref_uniprot_P38398"], None, 120)

    assert linked[0].domain == "interpro7_domain"
    assert linked[0].name is None
    assert linked[0].description is None


def test_domains_with_no_links_are_left_out() -> None:
    data = {
        "domains": [
            {"id": "pdbe", "referenceEntryCount": 0},
            {"id": "uniprot", "referenceEntryCount": 2},
        ]
    }

    assert [d.domain for d in linked_domains_from_ebi(data, None, 120)] == ["uniprot"]


def test_linked_entries_keep_their_fields_and_links(
    link_responses: dict[str, Any],
) -> None:
    target = target_links_from_ebi(
        "uniprot",
        link_responses["xref_pdbe_1jm7_uniprot"],
        start=0,
        size=10,
        text_max_chars=300,
    )

    assert target is not None
    assert target.total_linked == 2
    assert [e.id for e in target.linked_entries] == ["P38398", "Q99728"]
    assert target.linked_entries[0].fields["gene_primary_name"] == "BRCA1"
    assert target.linked_entries[0].url == (
        "https://www.ebi.ac.uk/ebisearch/search?query=P38398&db=uniprot"
    )
    assert target.next_start is None
    assert target.mentioned_in == []


def test_a_full_page_with_more_links_says_where_to_continue() -> None:
    references = [{"id": f"E{n}", "source": "x"} for n in range(5)]
    data = {"entries": [{"referenceCount": 12, "references": references}]}

    target = target_links_from_ebi("x", data, start=5, size=5, text_max_chars=300)

    assert target is not None
    assert (target.start, target.returned, target.next_start) == (5, 5, 10)


def test_an_entry_that_does_not_exist_gives_none() -> None:
    assert target_links_from_ebi("x", {"entries": []}, 0, 10, 300) is None


@pytest.mark.parametrize(
    "build",
    [
        lambda: linked_domains_from_ebi({"hitCount": 3}, None, 120),
        lambda: target_links_from_ebi("x", {"domains": []}, 0, 10, 300),
    ],
)
def test_unexpected_answers_are_reported(build: Any) -> None:
    with pytest.raises(UnexpectedResponseError):
        build()
