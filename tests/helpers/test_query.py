"""Tests for finding the field names in a query."""

from ebisearch_mcp.helpers.query import query_fields


def test_finds_the_fields_a_query_names_in_order() -> None:
    assert query_fields(
        'hemoglobin AND organism_scientific_name:"Homo sapiens" OR name:hbb'
    ) == ["organism_scientific_name", "name"]


def test_a_query_without_fields_has_none() -> None:
    assert query_fields("brca1 AND human") == []


def test_quoted_text_and_web_links_are_not_fields() -> None:
    assert query_fields('"note: see below" https://www.ebi.ac.uk') == []


def test_ids_with_a_colon_are_not_fields() -> None:
    assert query_fields("GO:0008150 OR CHEBI:15377") == []


def test_a_field_in_the_wrong_letter_case_is_found() -> None:
    assert query_fields("hemoglobin AND taxonomy:9606") == ["taxonomy"]


def test_fields_after_brackets_and_signs_are_found() -> None:
    assert query_fields("(name:a OR -description:b) +keywords:c") == [
        "name",
        "description",
        "keywords",
    ]
