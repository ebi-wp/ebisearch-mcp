"""Tests for turning EBI Search's answer into a GlobalSearchResult."""

from typing import Any

import pytest

from ebisearch_mcp.exceptions import UnexpectedResponseError
from ebisearch_mcp.models.catalogue import Catalogue
from ebisearch_mcp.models.global_search import GlobalSearchResult

# A small answer in EBI Search's format: folders contain domains, and each
# folder's hitCount is the sum of its contents.
SMALL_RESPONSE = {
    "hitCount": 30,
    "domains": [
        {
            "id": "allebi",
            "hitCount": 30,
            "subdomains": [
                {
                    "id": "proteinSequences",
                    "hitCount": 25,
                    "subdomains": [
                        {"id": "uniprot", "hitCount": 15},
                        {"id": "proteomes", "hitCount": 0},
                        {
                            "id": "uniref",
                            "hitCount": 10,
                            "subdomains": [
                                {"id": "uniref100", "hitCount": 10},
                                {"id": "uniref90", "hitCount": 0},
                            ],
                        },
                    ],
                },
                {
                    "id": "literature",
                    "hitCount": 5,
                    "subdomains": [{"id": "europepmc", "hitCount": 5}],
                },
            ],
        }
    ],
}


def test_keeps_domains_with_hits_as_a_flat_list_with_categories() -> None:
    result = GlobalSearchResult.from_ebi_response("brca1", SMALL_RESPONSE)

    assert result.query == "brca1"
    assert result.total_hits == 30
    assert result.domains_with_hits == 3
    assert [(d.id, d.hit_count, d.category) for d in result.domains] == [
        ("uniprot", 15, "proteinSequences"),
        ("uniref100", 10, "proteinSequences > uniref"),
        ("europepmc", 5, "literature"),
    ]
    # Without the catalogue there are no readable names.
    assert all(d.name is None and d.description is None for d in result.domains)
    assert result.unavailable_domains == []


def test_catalogue_adds_names_descriptions_and_readable_categories(
    brca1_response: Any, catalogue_response: Any
) -> None:
    catalogue = Catalogue.from_ebi_response(catalogue_response)

    result = GlobalSearchResult.from_ebi_response(
        "brca1", brca1_response, catalogue=catalogue, description_max_chars=60
    )

    uniref100 = next(d for d in result.domains if d.id == "uniref100")
    assert uniref100.name == "UniRef100"
    assert uniref100.category == "Protein sequences > UniRef"
    assert uniref100.description is not None
    assert len(uniref100.description) <= 60


def test_real_answer_loses_no_hits(brca1_response: Any) -> None:
    result = GlobalSearchResult.from_ebi_response("brca1", brca1_response)

    counts = [domain.hit_count for domain in result.domains]
    assert all(count > 0 for count in counts)
    assert counts == sorted(counts, reverse=True)
    # Folder totals are sums, so the listed domains add up to EBI's total.
    assert result.total_hits == brca1_response["hitCount"] == sum(counts)
    assert result.unavailable_domains == []
    assert len({domain.id for domain in result.domains}) == len(result.domains)
    assert "allebi" not in {domain.category for domain in result.domains}


def test_uncounted_domains_are_listed_as_unavailable() -> None:
    partial = {
        "hitCount": -1,
        "domains": [
            {
                "id": "allebi",
                "hitCount": -1,
                "subdomains": [
                    {"id": "uniprot", "hitCount": 7},
                    {
                        "id": "proteinFamilies",
                        "hitCount": -1,
                        "subdomains": [{"id": "interpro7_family", "hitCount": -1}],
                    },
                ],
            }
        ],
    }

    result = GlobalSearchResult.from_ebi_response("p53", partial)

    assert result.total_hits == 7
    assert [d.id for d in result.domains] == ["uniprot"]
    assert [(d.id, d.category) for d in result.unavailable_domains] == [
        ("interpro7_family", "proteinFamilies")
    ]


def test_real_partial_answer_never_reports_a_negative_total(
    p53_partial_response: Any,
) -> None:
    assert p53_partial_response["hitCount"] == -1

    result = GlobalSearchResult.from_ebi_response("p53", p53_partial_response)

    assert result.total_hits > 0
    assert result.unavailable_domains
    assert all(domain.hit_count > 0 for domain in result.domains)


def test_no_hits_gives_an_empty_list() -> None:
    no_hits = {
        "hitCount": 0,
        "domains": [
            {
                "id": "allebi",
                "hitCount": 0,
                "subdomains": [{"id": "uniprot", "hitCount": 0}],
            }
        ],
    }

    result = GlobalSearchResult.from_ebi_response("zzqqxx", no_hits)

    assert result.total_hits == 0
    assert result.domains == []


@pytest.mark.parametrize(
    "bad_answer",
    [
        {},
        {"hitCount": 5},
        {"hitCount": "many", "domains": []},
        {"hitCount": 5, "domains": [{"id": "uniprot"}]},
        ["not", "an", "object"],
    ],
)
def test_unexpected_answers_are_rejected(bad_answer: Any) -> None:
    with pytest.raises(UnexpectedResponseError):
        GlobalSearchResult.from_ebi_response("brca1", bad_answer)


def test_without_counts_every_domain_is_listed_by_description(
    catalogue_response: Any,
) -> None:
    catalogue = Catalogue.from_ebi_response(catalogue_response)

    result = GlobalSearchResult.without_counts(
        "brca1", catalogue, reason="EBI Search did not answer in time."
    )

    ids = {domain.id for domain in result.unavailable_domains}
    assert result.counts_available is False
    assert result.total_hits is None  # not 0, which would read as "no results"
    assert result.domains_with_hits is None
    assert result.domains == []
    assert {"uniprot", "hgnc", "uniref100"} <= ids
    assert "uniref" not in ids  # a group, not a domain
    uniprot = next(d for d in result.unavailable_domains if d.id == "uniprot")
    assert uniprot.name == "UniProtKB"
    assert uniprot.description
    assert "did not answer in time" in result.notes[0]
    assert "does not mean there are no results" in result.notes[0]
    assert "ebi_ebisearch_get_matching_entries" in result.notes[0]


def test_the_note_comes_before_the_counts_and_domains() -> None:
    # The AI reads the answer from the top: what to do must come before the
    # (missing) counts and the long domain list.
    fields = list(GlobalSearchResult.model_fields)

    assert fields.index("notes") < fields.index("total_hits")
    assert fields.index("counts_available") < fields.index("unavailable_domains")
