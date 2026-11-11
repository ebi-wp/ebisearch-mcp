"""Tests for prefixed IDs (CURIEs), e.g. uniprot:P42212."""

import pytest

from ebisearch_mcp.models.curies import curie
from ebisearch_mcp.models.entries import EBIEntry, build_entry
from ebisearch_mcp.models.get_entries import entries_result_from_ebi


@pytest.mark.parametrize(
    ("domain", "entry_id", "expected"),
    [
        ("uniprot", "P42212", "uniprot:P42212"),
        ("pdbe", "1gfl", "pdb:1gfl"),
        ("ensembl_gene", "ENSG00000012048", "ensembl:ENSG00000012048"),
        ("genome_assembly", "GCA_000001405.29", "insdc.gca:GCA_000001405.29"),
        ("taxonomy", "9606", "taxonomy:9606"),
    ],
)
def test_ids_get_their_identifiers_org_prefix(
    domain: str, entry_id: str, expected: str
) -> None:
    assert curie(domain, entry_id) == expected


def test_an_id_that_already_has_its_prefix_keeps_it_once() -> None:
    assert curie("hgnc", "HGNC:1100") == "HGNC:1100"


def test_a_domain_without_a_prefix_gets_no_curie() -> None:
    assert curie("europepmc", "27325824") is None


def test_an_id_that_does_not_fit_the_prefix_gets_no_curie() -> None:
    # e.g. a UniProt entry name rather than its accession
    assert curie("uniprot", "NPY_HUMAN") is None


def test_entries_carry_their_curie() -> None:
    entry = build_entry("uniprot", EBIEntry(id="GFP_AEQVI", acc="P42212"))

    assert entry.id == "P42212"
    assert entry.curie == "uniprot:P42212"


def test_whole_entries_carry_their_curie() -> None:
    result = entries_result_from_ebi(
        "uniprot",
        "UniProtKB",
        {},
        ["P42212"],
        {"entries": [{"id": "GFP_AEQVI", "acc": "P42212"}]},
        max_chars=1000,
    )

    assert result.entries[0].curie == "uniprot:P42212"
