"""Tests for turning a single-domain answer into entries."""

from typing import Any

import pytest

from ebisearch_mcp.exceptions import UnexpectedResponseError
from ebisearch_mcp.models.catalogue import Catalogue
from ebisearch_mcp.models.entries import entry_url
from ebisearch_mcp.models.multi_search import domain_result_from_ebi


def build(
    domain: str,
    data: Any,
    fields: dict[str, str] | None = None,
    start: int = 0,
    size: int = 10,
) -> Any:
    return domain_result_from_ebi(
        domain,
        "Name",
        fields or {},
        data,
        start=start,
        size=size,
        text_max_chars=300,
    )


@pytest.fixture
def catalogue(catalogue_response: dict[str, Any]) -> Catalogue:
    return Catalogue.from_ebi_response(catalogue_response)


def test_entries_keep_the_fields_ebi_search_sent(
    domain_responses: dict[str, Any], catalogue: Catalogue
) -> None:
    fields = catalogue.get("uniprot").fields  # type: ignore[union-attr]
    result = build("uniprot", domain_responses["uniprot"], fields)

    first = result.entries[0]
    assert first.id == "P38398"
    assert first.fields["gene_primary_name"] == "BRCA1"
    assert first.fields["organism_scientific_name"] == "Homo sapiens"
    assert first.url == entry_url("uniprot", "P38398")


def test_only_fields_in_use_are_described(
    domain_responses: dict[str, Any], catalogue: Catalogue
) -> None:
    fields = catalogue.get("uniprot").fields  # type: ignore[union-attr]
    result = build("uniprot", domain_responses["uniprot"], fields)

    used = {name for entry in result.entries for name in entry.fields}
    assert set(result.field_descriptions) == used
    assert result.field_descriptions["descRecName"] == (
        "Recommended name (full and short names)"
    )


def test_text_is_cleaned_and_shortened(
    domain_responses: dict[str, Any], catalogue: Catalogue
) -> None:
    fields = catalogue.get("europepmc").fields  # type: ignore[union-attr]
    result = build("europepmc", domain_responses["europepmc"], fields)

    for entry in result.entries:
        for value in entry.fields.values():
            assert len(value) <= 300
            assert "<" not in value


def test_empty_and_repeated_values_are_dropped() -> None:
    data = {
        "hitCount": 1,
        "entries": [
            {
                "id": "R-HSA-1",
                "fields": {"name": ["A pathway", "A pathway"], "description": []},
            }
        ],
    }

    entry = build("reactome", data).entries[0]

    assert entry.fields == {"name": "A pathway"}


def test_fields_repeating_another_fields_text_are_left_out() -> None:
    data = {
        "hitCount": 1,
        "entries": [
            {
                "id": "CPX-1",
                "fields": {
                    "curated-complex": ["A ligase complex."],
                    "description": ["A ligase complex."],
                    "name": ["BRCA1-BARD1 complex"],
                },
            }
        ],
    }

    entry = build("complex-portal", data).entries[0]

    assert entry.fields == {
        "curated-complex": "A ligase complex.",
        "name": "BRCA1-BARD1 complex",
    }


def test_every_field_is_kept_and_shortened_ones_are_listed() -> None:
    data = {
        "hitCount": 1,
        "entries": [
            {
                "id": "X",
                "fields": {
                    "name": ["Short name"],
                    "abstract": ["word " * 100],
                    **{f"f{n}": [f"value {n}"] for n in range(40)},
                },
            }
        ],
    }

    entry = build("db", data).entries[0]

    assert len(entry.fields) == 42
    assert entry.fields["name"] == "Short name"
    assert entry.fields["abstract"].endswith("…")
    assert len(entry.fields["abstract"]) <= 300
    assert entry.fields_shortened == ["abstract"]


def test_accession_is_preferred_over_internal_id() -> None:
    data = {"hitCount": 1, "entries": [{"id": "internal-7", "acc": "ACC7"}]}

    assert build("db", data).entries[0].id == "ACC7"


@pytest.mark.parametrize(
    ("hits", "start", "size", "returned", "expected_next"),
    [
        (15483, 0, 10, 10, 10),
        (15483, 10, 10, 10, 20),
        (20, 10, 10, 10, None),
        (25, 20, 10, 5, None),
        (0, 0, 10, 0, None),
    ],
)
def test_next_start_says_where_more_entries_begin(
    hits: int, start: int, size: int, returned: int, expected_next: int | None
) -> None:
    data = {"hitCount": hits, "entries": [{"id": f"E{n}"} for n in range(returned)]}

    result = build("pdbe", data, start=start, size=size)

    assert result.returned == returned
    assert result.next_start == expected_next


def test_unexpected_answers_are_rejected() -> None:
    with pytest.raises(UnexpectedResponseError):
        build("uniprot", {"entries": "not a list"})


def test_links_are_safely_encoded() -> None:
    assert entry_url("db", "A B&C") == (
        "https://www.ebi.ac.uk/ebisearch/search?query=A%20B%26C&db=db"
    )
