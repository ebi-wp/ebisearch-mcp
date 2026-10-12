"""Tests for turning EBI Search's answer into a GlobalSearchResult."""

from typing import Any

import pytest

from ebisearch_mcp.exceptions import UnexpectedResponseError
from ebisearch_mcp.models.global_search import GlobalSearchResult

# A small answer in EBI Search's format: folders contain databases, and each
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


def test_keeps_databases_with_hits_as_a_flat_list_with_categories() -> None:
    result = GlobalSearchResult.from_ebi_response("brca1", SMALL_RESPONSE)

    assert result.query == "brca1"
    assert result.total_hits == 30
    assert result.domains_with_hits == 3
    assert [d.model_dump() for d in result.domains] == [
        {"id": "uniprot", "hit_count": 15, "category": "proteinSequences"},
        {"id": "uniref100", "hit_count": 10, "category": "proteinSequences > uniref"},
        {"id": "europepmc", "hit_count": 5, "category": "literature"},
    ]
    assert result.unavailable_domains == []


def test_real_answer_loses_no_hits(brca1_response: Any) -> None:
    result = GlobalSearchResult.from_ebi_response("brca1", brca1_response)

    counts = [domain.hit_count for domain in result.domains]
    assert all(count > 0 for count in counts)
    assert counts == sorted(counts, reverse=True)
    # Folder totals are sums, so the listed databases add up to EBI's total.
    assert result.total_hits == brca1_response["hitCount"] == sum(counts)
    assert result.unavailable_domains == []
    assert len({domain.id for domain in result.domains}) == len(result.domains)
    assert "allebi" not in {domain.category for domain in result.domains}


def test_uncounted_databases_are_listed_as_unavailable() -> None:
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
    assert [d.model_dump() for d in result.unavailable_domains] == [
        {"id": "interpro7_family", "category": "proteinFamilies"}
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
