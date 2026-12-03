"""Tests for prefixed IDs (CURIEs), e.g. uniprot:P42212."""

import re
from pathlib import Path

import pytest

from ebisearch_mcp.models.curies import (
    _PREFIXES,
    BIOREGISTRY_DOMAINS,
    curie,
    prefix_hint,
    resolve_id,
)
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
        # Added on 2026-12-03, after checking every domain's real IDs.
        ("pride", "PXD077433", "pride.project:PXD077433"),
        ("jpost", "PXD041499", "px:PXD041499"),
        ("intenz", "1.1.1.1", "ec-code:1.1.1.1"),
        ("ega", "EGAD00001003698", "ega.dataset:EGAD00001003698"),
        ("gwas_catalog", "GCST90238578", "gcst:GCST90238578"),
        ("sra-sample", "SAMEA5467137", "biosample:SAMEA5467137"),
        ("sra-submission", "ERA28320257", "insdc.sra:ERA28320257"),
        ("metabolomics_workbench", "ST001633", "mw.study:ST001633"),
        ("gnps", "MSV000078812", "massive:MSV000078812"),
        ("chembl-document", "CHEMBL1121978", "chembl:CHEMBL1121978"),
        ("hpa-covid19", "ENSG00000005007", "hpa:ENSG00000005007"),
        ("bioimages", "S-BIAD465", "biostudies:S-BIAD465"),
        ("eva", "PRJEB6930", "bioproject:PRJEB6930"),
        ("wgs_masters", "CDEVXG010000000.1", "insdc:CDEVXG010000000.1"),
        ("interpro7_family", "PTHR33790", "panther.family:PTHR33790"),
        ("interpro7_coiled_coil", "PF07889", "pfam:PF07889"),
        ("atlas-genes-differential", "BRADI_4g24417v3", "gxa.gene:BRADI_4g24417v3"),
        ("coding_wgs_1", "MBG7273021", "ena.embl:MBG7273021"),
        ("coding_std", "UJO46683", "ena.embl:UJO46683"),
        ("biomodels_autogen", "BMID000000141580", "biomodels.db:BMID000000141580"),
        ("dome-registry", "5i5yt6gjy3", "dome:5i5yt6gjy3"),
        # From Bioregistry, where identifiers.org has none.
        ("proteomes", "UP000240834", "uniprot.proteome:UP000240834"),
        ("human_diseases", "DI-04240", "uniprot.disease:DI-04240"),
        ("g2p", "G2P00001", "g2p:G2P00001"),
        ("interpro7_region", "ANF00001", "antifam:ANF00001"),
        ("merops_clan", "AA", "merops.clan:AA"),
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
        # A record of mixed databases' IDs; another site than the prefix's.
        ("expose-cohorts-mappings", "MTBLS93"),
        ("sc-genes", "ENSG00000286106"),
        # No prefix fits.
        ("alphafold", "AF-V6M9D6-F1"),
        # A placeholder for peptidases in no clan, not a clan.
        ("merops_clan", "A-"),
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


@pytest.mark.parametrize(
    ("domain", "acc", "entry_id", "expected"),
    [
        ("intenz", "EC 1.1.1.1", "1.1.1.1", "ec-code:1.1.1.1"),
        ("rhea", "RHEA:10000", "10000", "rhea:10000"),
    ],
)
def test_when_the_shown_id_does_not_fit_the_plain_id_gives_the_curie(
    domain: str, acc: str, entry_id: str, expected: str
) -> None:
    entry = build_entry(domain, EBIEntry(id=entry_id, acc=acc))

    # The entry is still shown as the database shows it.
    assert entry.id == acc
    assert entry.curie == expected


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
    text = page.read_text()
    rows = re.findall(r"^\| `([^`]+)` \| `([^`]+)` \|$", text, re.M)
    # Bioregistry's are in their own table, with what each ID is and why.
    fallbacks = re.findall(r"^\| `([^`]+)` \| `([^`]+)` \| [^|]+ \| `", text, re.M)

    assert dict(rows) == {
        domain: prefix
        for domain, (prefix, _) in _PREFIXES.items()
        if domain not in BIOREGISTRY_DOMAINS
    }
    assert dict(fallbacks) == {
        domain: prefix for domain, (prefix, _) in BIOREGISTRY_DOMAINS.items()
    }
    assert len(rows) + len(fallbacks) == len(_PREFIXES)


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
