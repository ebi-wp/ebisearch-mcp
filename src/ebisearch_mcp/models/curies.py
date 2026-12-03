"""Prefixed IDs (CURIEs), e.g. uniprot:P42212, as registered at identifiers.org.

A CURIE names the database inside the ID, so it cannot be confused with the
same ID in another database, and https://identifiers.org/<curie> opens it.

Only domains whose IDs were checked against real EBI Search entries are
listed (all 187 domains were checked on 2026-12-03). An ID is given a CURIE only
when it matches the prefix's pattern from identifiers.org, so an unexpected ID
never gets a wrong one. Why the other domains have none: docs/identifiers.md.
"""

import re

# EBI Search domain -> identifiers.org prefix and the pattern its IDs match.
# Copied from the identifiers.org registry on 2026-11-10, 2026-11-16 and
# 2026-12-03; then the few from Bioregistry, below.
_PREFIXES: dict[str, tuple[str, re.Pattern[str]]] = {
    domain: (prefix, re.compile(pattern))
    for domain, prefix, pattern in [
        ("atlas-experiments", "gxa.expt", r"^[AEP]-\w{4}-\d+$"),
        ("atlas-genes", "gxa.gene", r"^\w+$"),
        ("atlas-genes-differential", "gxa.gene", r"^\w+$"),
        ("bioimages", "biostudies", r"^S-[A-Z]{4}[\-\_A-Z\d]+$"),
        ("biomodels", "biomodels.db", r"^((BIOMD|MODEL)\d{10})|(BMID\d{12})$"),
        ("biomodels_autogen", "biomodels.db", r"^((BIOMD|MODEL)\d{10})|(BMID\d{12})$"),
        ("biosamples", "biosample", r"^SAM[NED](\w)?\d+$"),
        ("biosamples-covid19", "biosample", r"^SAM[NED](\w)?\d+$"),
        ("biostudies-arrayexpress", "arrayexpress", r"^[AEP]-\w{4}-\d+$"),
        ("biostudies-literature", "biostudies", r"^S-[A-Z]{4}[\-\_A-Z\d]+$"),
        ("biostudies-other", "biostudies", r"^S-[A-Z]{4}[\-\_A-Z\d]+$"),
        ("biotools", "biotools", r"^[-A-Za-z0-9\_]*$"),
        ("cellosaurus", "cellosaurus", r"^CVCL_[A-Z0-9]{4}(\.txt)?$"),
        ("chebi", "chebi", r"^CHEBI:\d+$"),
        ("chembl-assay", "chembl", r"^CHEMBL\d+$"),
        ("chembl-document", "chembl", r"^CHEMBL\d+$"),
        ("chembl-molecule", "chembl.compound", r"^CHEMBL\d+$"),
        ("chembl-target", "chembl.target", r"^CHEMBL\d+$"),
        ("coding_con", "ena.embl", r"^[A-Z]+[0-9]+(\.\d+)?$"),
        ("coding_std", "ena.embl", r"^[A-Z]+[0-9]+(\.\d+)?$"),
        ("coding_tls", "ena.embl", r"^[A-Z]+[0-9]+(\.\d+)?$"),
        ("coding_tsa", "ena.embl", r"^[A-Z]+[0-9]+(\.\d+)?$"),
        ("coding_wgs_1", "ena.embl", r"^[A-Z]+[0-9]+(\.\d+)?$"),
        ("coding_wgs_2", "ena.embl", r"^[A-Z]+[0-9]+(\.\d+)?$"),
        ("coding_wgs_3", "ena.embl", r"^[A-Z]+[0-9]+(\.\d+)?$"),
        ("complex-portal", "complexportal", r"^CPX-[0-9]+$"),
        ("dbgap", "dbgap", r"^phs[0-9]{6}(.v\d+.p\d+)?$"),
        ("dome-registry", "dome", r"^[a-z0-9]{10}$"),
        ("earlycause-molecular-sequences", "bioproject", r"^PRJ[DEN][A-Z]\d+$"),
        ("efo", "efo", r"^\d{7}$"),
        ("ega", "ega.dataset", r"^EGAD\d{11}$"),
        ("ega-bycovid", "ega.dataset", r"^EGAD\d{11}$"),
        (
            "embl-covid19",
            "insdc",
            r"^([A-Z]\d{5}|[A-Z]{2}\d{6}|[A-Z]{4,6}\d{8,10}|[A-J][A-Z]{2}\d{5})"
            r"(\.\d+)?$",
        ),
        (
            "embl-pathogen",
            "insdc",
            r"^([A-Z]\d{5}|[A-Z]{2}\d{6}|[A-Z]{4,6}\d{8,10}|[A-J][A-Z]{2}\d{5})"
            r"(\.\d+)?$",
        ),
        (
            "emblcon",
            "insdc",
            r"^([A-Z]\d{5}|[A-Z]{2}\d{6}|[A-Z]{4,6}\d{8,10}|[A-J][A-Z]{2}\d{5})"
            r"(\.\d+)?$",
        ),
        (
            "emblstandard",
            "insdc",
            r"^([A-Z]\d{5}|[A-Z]{2}\d{6}|[A-Z]{4,6}\d{8,10}|[A-J][A-Z]{2}\d{5})"
            r"(\.\d+)?$",
        ),
        ("emdb", "emdb", r"^EMD-\d{4,5}$"),
        ("empiar", "empiar", r"^EMPIAR-\d{5,}$"),
        (
            "ensembl_gene",
            "ensembl",
            r"^((ENS[FPTG]\d{11}(\.\d+)?)|(FB\w{2}\d{7})|(Y[A-Z]{2}\d{3}[a-zA-Z](\-[A-Z])?)"
            r"|([A-Z_a-z0-9]+(\.)?(t)?(\d+)?([a-z])?))$",
        ),
        ("eva", "bioproject", r"^PRJ[DEN][A-Z]\d+$"),
        ("eva_studies", "bioproject", r"^PRJ[DEN][A-Z]\d+$"),
        ("genome_assembly", "insdc.gca", r"^GCA_[0-9]{9}(\.[0-9]+)?$"),
        ("geo", "geo", r"^G(PL|SM|SE|DS)\d+$"),
        ("geo_datasets", "geo", r"^G(PL|SM|SE|DS)\d+$"),
        ("gnps", "massive", r"^MSV\d+$"),
        ("go", "go", r"^GO:\d{7}$"),
        ("gpcrdb", "gpcrdb", r"^\w+$"),
        ("gpmdb", "gpmdb", r"^GPM\d+$"),
        ("gwas_catalog", "gcst", r"^GCST\d{6}\d*$"),
        ("hgnc", "hgnc", r"^((HGNC|hgnc):)?\d{1,5}$"),
        ("hpa-covid19", "hpa", r"^ENSG\d{11}$"),
        (
            "intenz",
            "ec-code",
            r"^\d+\.-\.-\.-|\d+\.\d+\.-\.-|\d+\.\d+\.\d+\.-|\d+\.\d+\.\d+\.(n)?\d+$",
        ),
        ("interpro7_active-site", "interpro", r"^IPR\d{6}$"),
        ("interpro7_binding-site", "interpro", r"^IPR\d{6}$"),
        ("interpro7_coiled_coil", "pfam", r"^PF\d{5}$"),
        ("interpro7_conserved-site", "interpro", r"^IPR\d{6}$"),
        ("interpro7_disordered", "pfam", r"^PF\d{5}$"),
        ("interpro7_domain", "interpro", r"^IPR\d{6}$"),
        ("interpro7_family", "panther.family", r"^PTHR\d{5}(\:SF\d{1,3})?$"),
        ("interpro7_ptm", "interpro", r"^IPR\d{6}$"),
        ("interpro7_repeat", "interpro", r"^IPR\d{6}$"),
        ("iprox", "px", r"^(R)?PXD\d{6}$"),
        ("jpost", "px", r"^(R)?PXD\d{6}$"),
        ("lincs", "lincs.data", r"^[EL]D[SG]-\d+$"),
        ("lrg", "lrg", r"^LRG_\d+$"),
        ("massive", "massive", r"^MSV\d+$"),
        ("merops_family", "merops.family", r"^[SCTAGMNU]\d+$"),
        ("merops_id", "merops", r"^[SCTAGMNU]\d{2}\.([AB]\d{2}|\d{3})$"),
        ("mesh", "mesh", r"^(C|D|M)\d{6,9}$"),
        ("metabolights", "metabolights", r"^MTBL[CS]\d+$"),
        ("metabolights_dataset", "metabolights", r"^MTBL[CS]\d+$"),
        ("metabolomics_workbench", "mw.study", r"^ST[0-9]{6}$"),
        ("metagenomics_projects", "mgnify.proj", r"^[A-Z]+[0-9]+$"),
        ("omim", "mim", r"^[*#+%^]?\d{6}$"),
        ("panorama", "px", r"^(R)?PXD\d{6}$"),
        ("pdbe", "pdb", r"^[0-9][A-Za-z0-9]{3}$"),
        ("pdbechem", "pdb-ccd", r"^(\w{5}|\w{1,3})$"),
        ("pfam_entries", "pfam", r"^PF\d{5}$"),
        ("pride", "pride.project", r"^P(X|R|A)D\d{6}$"),
        ("project", "bioproject", r"^PRJ[DEN][A-Z]\d+$"),
        ("rfam", "rfam", r"^RF\d{5}$"),
        ("rhea", "rhea", r"^\d{5}$"),
        ("rnacentral", "rnacentral", r"^URS[0-9A-F]{10}(\_\d+)?$"),
        ("sc-experiments", "gxa.expt", r"^[AEP]-\w{4}-\d+$"),
        ("sra-analysis", "insdc.sra", r"^[SED]R[APRSXZ]\d+$"),
        ("sra-analysis-covid19", "insdc.sra", r"^[SED]R[APRSXZ]\d+$"),
        ("sra-analysis-mpox", "insdc.sra", r"^[SED]R[APRSXZ]\d+$"),
        ("sra-experiment", "insdc.sra", r"^[SED]R[APRSXZ]\d+$"),
        ("sra-run", "insdc.sra", r"^[SED]R[APRSXZ]\d+$"),
        ("sra-sample", "biosample", r"^SAM[NED](\w)?\d+$"),
        ("sra-study", "insdc.sra", r"^[SED]R[APRSXZ]\d+$"),
        ("sra-submission", "insdc.sra", r"^[SED]R[APRSXZ]\d+$"),
        ("taxonomy", "taxonomy", r"^\d+$"),
        (
            "tls_masters",
            "insdc",
            r"^([A-Z]\d{5}|[A-Z]{2}\d{6}|[A-Z]{4,6}\d{8,10}|[A-J][A-Z]{2}\d{5})"
            r"(\.\d+)?$",
        ),
        (
            "tsa_masters",
            "insdc",
            r"^([A-Z]\d{5}|[A-Z]{2}\d{6}|[A-Z]{4,6}\d{8,10}|[A-J][A-Z]{2}\d{5})"
            r"(\.\d+)?$",
        ),
        ("uniparc", "uniparc", r"^UPI[A-F0-9]{10}$"),
        (
            "uniprot",
            "uniprot",
            r"^([A-N,R-Z][0-9]([A-Z][A-Z, 0-9][A-Z, 0-9][0-9]){1,2})"
            r"|([O,P,Q][0-9][A-Z, 0-9][A-Z, 0-9][A-Z, 0-9][0-9])"
            r"(\.\d+)?(-\d+)?(#PRO_\d+)?$",
        ),
        (
            "uniprot-covid19",
            "uniprot",
            r"^([A-N,R-Z][0-9]([A-Z][A-Z, 0-9][A-Z, 0-9][0-9]){1,2})"
            r"|([O,P,Q][0-9][A-Z, 0-9][A-Z, 0-9][A-Z, 0-9][0-9])"
            r"(\.\d+)?(-\d+)?(#PRO_\d+)?$",
        ),
        (
            "uniref100",
            "uniref",
            r"^UniRef(100|90|50)_([OPQ][0-9][A-Z0-9]{3}[0-9]|"
            r"[A-NR-Z][0-9]([A-Z][A-Z0-9]{2}[0-9]){1,2}|UPI[A-F0-9]{10})$",
        ),
        (
            "uniref50",
            "uniref",
            r"^UniRef(100|90|50)_([OPQ][0-9][A-Z0-9]{3}[0-9]|"
            r"[A-NR-Z][0-9]([A-Z][A-Z0-9]{2}[0-9]){1,2}|UPI[A-F0-9]{10})$",
        ),
        (
            "uniref90",
            "uniref",
            r"^UniRef(100|90|50)_([OPQ][0-9][A-Z0-9]{3}[0-9]|"
            r"[A-NR-Z][0-9]([A-Z][A-Z0-9]{2}[0-9]){1,2}|UPI[A-F0-9]{10})$",
        ),
        (
            "wgs_masters",
            "insdc",
            r"^([A-Z]\d{5}|[A-Z]{2}\d{6}|[A-Z]{4,6}\d{8,10}|[A-J][A-Z]{2}\d{5})"
            r"(\.\d+)?$",
        ),
    ]
}

# Where identifiers.org has no prefix, Bioregistry's is used (guidelines §10.1:
# consult Bioregistry for gaps), copied on 2026-12-03. Each is documented in
# docs/identifiers.md, with why, and reported to identifiers.org.
# https://bioregistry.io/<curie> opens them, as it opens identifiers.org's.
# MEROPS clans have no pattern in Bioregistry: two capital letters, which leaves
# out the placeholders for unassigned clans (e.g. "A-").
BIOREGISTRY_DOMAINS: dict[str, tuple[str, re.Pattern[str]]] = {
    domain: (prefix, re.compile(pattern))
    for domain, prefix, pattern in [
        ("g2p", "g2p", r"^G2P\d{5}$"),
        ("human_diseases", "uniprot.disease", r"^DI-\d{5}$"),
        ("interpro7_region", "antifam", r"^ANF\d{5}$"),
        ("merops_clan", "merops.clan", r"^[A-Z]{2}$"),
        ("proteomes", "uniprot.proteome", r"^UP\d{9}$"),
    ]
}
_PREFIXES.update(BIOREGISTRY_DOMAINS)

_BIOREGISTRY_PREFIXES = {prefix for prefix, _ in BIOREGISTRY_DOMAINS.values()}


def curie_url(value: str | None) -> str | None:
    """The link that opens a CURIE's entry at its own database: through
    identifiers.org, or Bioregistry for the prefixes only it has."""
    if value is None:
        return None
    prefix = value.partition(":")[0].lower()
    if prefix in _BIOREGISTRY_PREFIXES:
        return f"https://bioregistry.io/{value}"
    return f"https://identifiers.org/{value}"


def curie(domain: str, entry_id: str) -> str | None:
    """The entry's CURIE, or None if its domain has no prefix or the ID does
    not match it."""
    known = _PREFIXES.get(domain)
    if known is None:
        return None
    prefix, pattern = known
    if not pattern.fullmatch(entry_id):
        return None
    # Some IDs already carry the prefix, e.g. HGNC:1100.
    if entry_id.lower().startswith(f"{prefix}:"):
        return entry_id
    return f"{prefix}:{entry_id}"


# identifiers.org prefix -> the domains whose IDs it is used for.
_DOMAINS_BY_PREFIX: dict[str, list[str]] = {}
for _domain, (_prefix, _) in sorted(_PREFIXES.items()):
    _DOMAINS_BY_PREFIX.setdefault(_prefix, []).append(_domain)


def resolve_id(domain: str, entry_id: str) -> str:
    """The ID to look up in EBI Search for an ID given in this domain.

    A prefixed ID (CURIE) whose prefix is this domain's, e.g. uniprot:P42212
    in uniprot, is looked up without the prefix (guidelines §10.1: accept known,
    unambiguous aliases). The prefix is matched in any case, but the ID after
    it is kept exactly as given. IDs whose own form already starts with their
    prefix (e.g. CHEBI:15377) are kept whole. Anything else is returned as it
    is, for EBI Search to look up, so a missing ID is reported, never guessed.
    """
    known = _PREFIXES.get(domain)
    if known is None or ":" not in entry_id:
        return entry_id
    prefix, pattern = known
    if pattern.fullmatch(entry_id):
        return entry_id
    given_prefix, _, rest = entry_id.partition(":")
    if given_prefix.lower() == prefix and pattern.fullmatch(rest):
        return rest
    return entry_id


def prefix_hint(domain: str, entry_id: str) -> str | None:
    """Why an ID with a prefix was not found in this domain, or None.

    For an ID that was not found: if it starts with another database's prefix,
    say which domain it belongs to; if the prefix is not one this server knows,
    say to give the ID without it. Only the prefix is judged: the namespace is
    never guessed from the rest of the ID.
    """
    given_prefix, colon, rest = entry_id.partition(":")
    if not colon or not rest:
        return None
    domains = _DOMAINS_BY_PREFIX.get(given_prefix.lower(), [])
    if domain in domains:
        return None
    if domains:
        return (
            f"'{entry_id}' is a {given_prefix} ID, which belongs to the domain "
            f"{' or '.join(domains)}, not {domain}: look it up there."
        )
    return (
        f"'{entry_id}' was not found in {domain}. If '{given_prefix}:' is a "
        f"prefix, give the ID without it, as {domain} lists it."
    )
