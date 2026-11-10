"""Prefixed IDs (CURIEs), e.g. uniprot:P42212, as registered at identifiers.org.

A CURIE names the database inside the ID, so it cannot be confused with the
same ID in another database, and https://identifiers.org/<curie> opens it.

Only domains whose IDs were checked against real EBI Search entries are
listed. An ID is given a CURIE only when it matches the prefix's pattern from
identifiers.org, so an unexpected ID never gets a wrong one. Not listed yet:
Europe PMC, whose IDs are PubMed IDs only for some articles, and Reactome,
whose EBI Search IDs are not Reactome's own.
"""

import re

# EBI Search domain -> identifiers.org prefix and the pattern its IDs match.
# Copied from the identifiers.org registry on 2026-11-10.
_PREFIXES: dict[str, tuple[str, re.Pattern[str]]] = {
    domain: (prefix, re.compile(pattern))
    for domain, prefix, pattern in [
        ("biotools", "biotools", r"^[-A-Za-z0-9\_]*$"),
        (
            "emblstandard",
            "insdc",
            r"^([A-Z]\d{5}|[A-Z]{2}\d{6}|[A-Z]{4,6}\d{8,10}|[A-J][A-Z]{2}\d{5})"
            r"(\.\d+)?$",
        ),
        (
            "ensembl_gene",
            "ensembl",
            r"^((ENS[FPTG]\d{11}(\.\d+)?)|(FB\w{2}\d{7})|(Y[A-Z]{2}\d{3}[a-zA-Z](\-[A-Z])?)"
            r"|([A-Z_a-z0-9]+(\.)?(t)?(\d+)?([a-z])?))$",
        ),
        ("genome_assembly", "insdc.gca", r"^GCA_[0-9]{9}(\.[0-9]+)?$"),
        ("geo", "geo", r"^G(PL|SM|SE|DS)\d+$"),
        ("hgnc", "hgnc", r"^((HGNC|hgnc):)?\d{1,5}$"),
        ("mesh", "mesh", r"^(C|D|M)\d{6,9}$"),
        ("pdbe", "pdb", r"^[0-9][A-Za-z0-9]{3}$"),
        ("project", "bioproject", r"^PRJ[DEN][A-Z]\d+$"),
        ("rhea", "rhea", r"^\d{5}$"),
        ("rnacentral", "rnacentral", r"^URS[0-9A-F]{10}(\_\d+)?$"),
        ("sra-run", "insdc.sra", r"^[SED]R[APRSXZ]\d+$"),
        ("sra-study", "insdc.sra", r"^[SED]R[APRSXZ]\d+$"),
        ("taxonomy", "taxonomy", r"^\d+$"),
        ("uniparc", "uniparc", r"^UPI[A-F0-9]{10}$"),
        (
            "uniprot",
            "uniprot",
            r"^([A-N,R-Z][0-9]([A-Z][A-Z, 0-9][A-Z, 0-9][0-9]){1,2})"
            r"|([O,P,Q][0-9][A-Z, 0-9][A-Z, 0-9][A-Z, 0-9][0-9])"
            r"(\.\d+)?(-\d+)?(#PRO_\d+)?$",
        ),
    ]
}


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
