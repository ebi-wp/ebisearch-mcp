"""Tests for prefixed IDs (CURIEs), e.g. uniprot:P42212."""

import re
from pathlib import Path

import pytest

from ebisearch_mcp.models.curies import _PREFIXES, curie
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
        ("omim", "113705", "mim:113705"),
        ("interpro7_domain", "IPR001490", "interpro:IPR001490"),
        ("chembl-molecule", "CHEMBL25", "chembl.compound:CHEMBL25"),
        ("biosamples", "SAMEA104012588", "biosample:SAMEA104012588"),
        ("biostudies-arrayexpress", "E-MTAB-1898", "arrayexpress:E-MTAB-1898"),
        ("uniref50", "UniRef50_Q08209", "uniref:UniRef50_Q08209"),
        ("merops_id", "A01.001", "merops:A01.001"),
    ],
)
def test_ids_get_their_identifiers_org_prefix(
    domain: str, entry_id: str, expected: str
) -> None:
    assert curie(domain, entry_id) == expected


@pytest.mark.parametrize(
    ("domain", "entry_id"),
    [("hgnc", "HGNC:1100"), ("chebi", "CHEBI:15377"), ("go", "GO:0008150")],
)
def test_an_id_that_already_has_its_prefix_keeps_it_once(
    domain: str, entry_id: str
) -> None:
    assert curie(domain, entry_id) == entry_id


@pytest.mark.parametrize(
    ("domain", "entry_id"),
    [
        ("europepmc", "27325824"),
        # Their IDs fit a prefix that means something else.
        ("paxdb", "723550849"),
        ("imgt-hla", "HLA00036"),
    ],
)
def test_a_domain_without_a_prefix_gets_no_curie(domain: str, entry_id: str) -> None:
    assert curie(domain, entry_id) is None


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


def test_the_identifiers_page_lists_exactly_the_prefixes_in_the_code() -> None:
    # The guidelines (§10.1) require the ID forms to be documented; this keeps
    # docs/identifiers.md from going out of date when a prefix is added.
    page = Path(__file__).parents[2] / "docs" / "identifiers.md"
    rows = re.findall(r"^\| `([^`]+)` \| `([^`]+)` \|$", page.read_text(), re.M)

    assert dict(rows) == {domain: prefix for domain, (prefix, _) in _PREFIXES.items()}
    assert len(rows) == len(_PREFIXES)
