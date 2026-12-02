"""Tests for prefixed IDs (CURIEs), e.g. uniprot:P42212."""

import re
from pathlib import Path

import pytest

from ebisearch_mcp.models.curies import _PREFIXES, curie, prefix_hint, resolve_id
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


@pytest.mark.parametrize(
    ("domain", "given", "used"),
    [
        # The domain's own prefix is taken off, in any case.
        ("uniprot", "uniprot:P42212", "P42212"),
        ("uniprot", "UniProt:P42212", "P42212"),
        ("pdbe", "pdb:1jm7", "1jm7"),
        ("chebi", "chebi:CHEBI:15377", "CHEBI:15377"),
        # IDs whose own form has a prefix stay as they are.
        ("chebi", "CHEBI:15377", "CHEBI:15377"),
        ("go", "GO:0008150", "GO:0008150"),
        # Anything else is left for EBI Search to look up.
        ("uniprot", "P42212", "P42212"),
        ("uniprot", "pdb:1JM7", "pdb:1JM7"),
        ("uniprot", "mystery:P42212", "mystery:P42212"),
        ("europepmc", "pmc:PMC123", "pmc:PMC123"),
    ],
)
def test_a_prefixed_id_for_the_domain_is_looked_up_without_its_prefix(
    domain: str, given: str, used: str
) -> None:
    assert resolve_id(domain, given) == used


def test_a_prefix_of_another_database_says_which_domain_to_use() -> None:
    hint = prefix_hint("uniprot", "pdb:1JM7")

    assert hint is not None
    assert "'pdb:1JM7'" in hint
    assert "pdbe" in hint


def test_an_unknown_prefix_says_to_give_the_id_without_it() -> None:
    hint = prefix_hint("uniprot", "mystery:P42212")

    assert hint is not None
    assert "'mystery:'" in hint
    assert "without" in hint


def test_an_id_without_a_prefix_needs_no_hint() -> None:
    assert prefix_hint("uniprot", "P99999") is None
