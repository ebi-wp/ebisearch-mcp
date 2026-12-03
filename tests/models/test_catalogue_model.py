"""Tests for the catalogue of EBI Search domains."""

from typing import Any

import pytest

from ebisearch_mcp.exceptions import UnexpectedResponseError
from ebisearch_mcp.models.catalogue import Catalogue


@pytest.fixture
def catalogue(catalogue_response: Any) -> Catalogue:
    return Catalogue.from_ebi_response(catalogue_response)


def test_domains_have_names_descriptions_and_readable_groups(
    catalogue: Catalogue,
) -> None:
    hgnc = catalogue.get("hgnc")

    assert hgnc is not None
    assert hgnc.is_searchable
    assert hgnc.name == "HGNC"
    assert "Gene Nomenclature" in (hgnc.description or "")
    assert catalogue.category("uniref100") == "Protein sequences > UniRef"


def test_groups_are_not_domains_but_list_what_they_contain(
    catalogue: Catalogue,
) -> None:
    uniref = catalogue.get("uniref")

    assert uniref is not None
    assert not uniref.is_searchable
    assert catalogue.domains_in("uniref") == ["uniref100", "uniref90", "uniref50"]
    assert not catalogue.get("allebi").is_searchable


def test_domains_list_their_entry_fields_with_descriptions(
    catalogue: Catalogue,
) -> None:
    fields = catalogue.get("uniprot").fields  # type: ignore[union-attr]

    assert fields["descRecName"] == "Recommended name (full and short names)"
    assert "CHEBI" not in fields  # a cross-reference list
    assert "$facets" not in fields  # internal to EBI Search
    assert catalogue.get("uniref").fields == {}  # a group, not a domain


def test_only_retrievable_non_reference_fields_are_kept() -> None:
    def field(field_id: str, retrievable: str, kind: str) -> dict[str, Any]:
        return {
            "id": field_id,
            "name": field_id.title(),
            "options": [
                {"name": "retrievable", "value": retrievable},
                {"name": "type", "value": kind},
            ],
        }

    data = {
        "domains": [
            {
                "id": "db",
                "name": "DB",
                "fieldInfos": [
                    field("title", "true", "TEXT"),
                    field("hidden", "false", "TEXT"),
                    field("CHEBI", "true", "XREF"),
                    field("id", "true", "KEYWORD"),
                    field("domain_source", "true", "KEYWORD"),
                ],
            }
        ]
    }

    fields = Catalogue.from_ebi_response(data).get("db").fields  # type: ignore[union-attr]

    assert fields == {"title": "Title"}


def test_options_without_a_value_are_accepted() -> None:
    data = {
        "domains": [
            {
                "id": "db",
                "name": "DB",
                "fieldInfos": [
                    {
                        "id": "title",
                        "options": [
                            {"name": "retrievable", "value": "true"},
                            {"name": "sortable", "value": None},
                        ],
                    }
                ],
            }
        ]
    }

    fields = Catalogue.from_ebi_response(data).get("db").fields  # type: ignore[union-attr]

    assert fields == {"title": "title"}


def test_suggests_domains_for_mistyped_names(catalogue: Catalogue) -> None:
    assert "uniprot" in catalogue.suggest("uniprotkb")
    assert "europepmc" in catalogue.suggest("EuropePMC")


def test_domains_list_the_fields_a_query_can_name(catalogue: Catalogue) -> None:
    pdbe = catalogue.get("pdbe")

    assert pdbe is not None
    assert "TAXONOMY" in pdbe.search_fields  # a cross-reference, but searchable
    assert "organism_scientific_name" not in pdbe.search_fields


def test_a_field_the_domain_lacks_is_explained_with_the_right_one(
    catalogue: Catalogue,
) -> None:
    reason = catalogue.field_problem("pdbe", ["organism_scientific_name"])

    assert reason is not None
    assert "pdbe has no field 'organism_scientific_name'" in reason
    assert "TAXONOMY:9606" in reason


def test_a_field_in_the_wrong_letter_case_is_pointed_out(catalogue: Catalogue) -> None:
    reason = catalogue.field_problem("pdbe", ["taxonomy"])

    assert reason is not None
    assert "Did you mean TAXONOMY instead of taxonomy?" in reason


def test_without_a_close_match_some_of_the_domains_fields_are_listed(
    catalogue: Catalogue,
) -> None:
    reason = catalogue.field_problem("pdbe", ["zzz"])

    assert reason is not None
    assert "Its fields include:" in reason
    assert "_text_" not in reason  # internal to EBI Search


def test_fields_the_domain_has_and_unchecked_domains_are_fine(
    catalogue: Catalogue,
) -> None:
    assert catalogue.field_problem("pdbe", ["TAXONOMY", "name"]) is None
    assert catalogue.field_problem("pdbe", []) is None
    assert catalogue.field_problem("not-a-domain", ["anything"]) is None
    # EBI Search lists no fields for ega, so its searches are not checked.
    assert catalogue.field_problem("ega", ["anything"]) is None


def test_global_search_note_names_where_a_field_exists(catalogue: Catalogue) -> None:
    note = catalogue.fields_note(["organism_scientific_name"])

    assert note is not None
    assert "'organism_scientific_name' is a field only in uniprot" in note
    assert "no domain has a field 'zzz'" in (catalogue.fields_note(["zzz"]) or "")
    assert catalogue.fields_note(["description"]) is None
    assert catalogue.fields_note([]) is None


def test_short_description_is_the_first_sentence_within_the_limit(
    catalogue: Catalogue,
) -> None:
    description = catalogue.short_description("uniprot", 40)

    assert description is not None
    assert len(description) <= 40
    assert catalogue.short_description("not-a-domain", 40) is None


def test_unexpected_catalogue_is_rejected() -> None:
    with pytest.raises(UnexpectedResponseError):
        Catalogue.from_ebi_response({"no": "domains"})


def test_domains_give_the_release_ebi_search_has(catalogue: Catalogue) -> None:
    # Provenance (guidelines §5.3): which version of the data was searched.
    release = catalogue.get("uniprot").release

    assert release is not None
    assert release.model_dump() == {
        "version": "2026_04",
        "date": "2026-11-04",
        "updated": "2026-12-02",
        "home_page": "https://www.uniprot.org",
    }


def test_a_domain_without_release_facts_has_no_release() -> None:
    data = {"domains": [{"id": "pdbe", "name": "PDBe"}]}

    assert Catalogue.from_ebi_response(data).get("pdbe").release is None


def test_release_dates_in_another_form_are_left_out() -> None:
    infos = [
        {"name": "Release version", "value": "1.0"},
        {"name": "Release date", "value": "4 November 2026"},
        {"name": "Last modification date", "value": "Thu Sep 10 14:27:00 BST 2026"},
    ]
    data = {"domains": [{"id": "dgva", "name": "DGVa", "indexInfos": infos}]}

    release = Catalogue.from_ebi_response(data).get("dgva").release

    assert (release.version, release.date, release.updated) == (
        "1.0",
        None,
        "2026-09-10",
    )
