# Identifiers: what the tools accept and return

The EMBL-EBI MCP guidelines (§10.1) ask every server to document which identifier
forms it accepts and which it returns. This page is that list for the ebi-search
server. A test (`tests/models/test_curies_model.py`) fails if it and the code disagree.

## What you send

| Argument | Form | Example |
|---|---|---|
| `domains`, `domain`, `target_domain` | An EBI Search domain ID, as listed by `ebi_ebisearch_get_matching_domains` (its `id`) | `uniprot`, `ensembl_gene` |
| `ids` | Entry IDs in that domain's own form, as EBI Search lists them, or with the domain's prefix | `P42212` or `uniprot:P42212` in `uniprot`; `1JM7` or `pdb:1JM7` in `pdbe`; `CHEBI:15377` in `chebi` |
| `query` | Free text, EBI Search's query syntax | `brca1`, `hemoglobin AND TAXONOMY:9606` |

**Prefixed IDs (CURIEs) in `ids`:**

- **The domain's own prefix** (listed in the table below), in any case, e.g.
  `uniprot:P42212` or `UniProt:P42212` in `uniprot`: the ID is looked up without it.
  The answer gives it in its usual form, `P42212`, with `curie: uniprot:P42212`.
- **Another database's prefix**, e.g. `pdb:1JM7` in `uniprot`: the ID is not found,
  and a note says which domain it belongs to (`pdbe`).
- **A prefix this server does not know**, e.g. `mystery:P42212`: the ID is not
  found, and a note says to give it without the prefix.

Only the prefix is judged: the database is never guessed from the rest of an ID.

## What you get back

Every entry in an answer has:

| Field | What it is | Example |
|---|---|---|
| `domain` | The domain the entry is in | `uniprot` |
| `id` | The entry's ID in that domain's own form, always present | `P42212` |
| `curie` | The ID with its database's prefix (a CURIE), as registered at [identifiers.org](https://identifiers.org/); `null` when there is none | `uniprot:P42212` |
| `url` | A link to the entry in EBI Search, for citing | `https://www.ebi.ac.uk/ebisearch/search?query=P42212&db=uniprot` |

`https://identifiers.org/<curie>` opens the entry at its home database, e.g.
<https://identifiers.org/uniprot:P42212>.

### When an entry gets a CURIE

Only for the domains below, and only when the ID matches the pattern identifiers.org
gives for that prefix, so an unexpected ID never gets a wrong CURIE. Some IDs already
contain their prefix (e.g. `CHEBI:15377`, `GO:0008150`); they are returned as they are.

The prefixes come from identifiers.org only (copied on 10 and 16 November 2026),
which the guidelines prefer. No other registry (e.g. Bioregistry) is used, so there
are no exceptions to document.

Every other domain has `curie: null`, for one of these reasons:

- **No prefix fits:** identifiers.org has no prefix for the domain's IDs, e.g. PRIDE
  and IntEnz.
- **A prefix fits, but means something else:** e.g. PaxDb IDs fit a prefix for a
  protein, not a dataset; IMGT/HLA IDs fit one for an allele name, not an accession.
- **The IDs are not the database's own:** e.g. Reactome's IDs in EBI Search, and
  Europe PMC's, which are PubMed IDs only for some articles.
- **Not checked yet:** a domain is listed only after its IDs were checked against
  real EBI Search entries.

### Domains with a CURIE (64)

| Domain | identifiers.org prefix |
|---|---|
| `atlas-experiments` | `gxa.expt` |
| `atlas-genes` | `gxa.gene` |
| `biomodels` | `biomodels.db` |
| `biosamples` | `biosample` |
| `biosamples-covid19` | `biosample` |
| `biostudies-arrayexpress` | `arrayexpress` |
| `biostudies-literature` | `biostudies` |
| `biostudies-other` | `biostudies` |
| `biotools` | `biotools` |
| `cellosaurus` | `cellosaurus` |
| `chebi` | `chebi` |
| `chembl-molecule` | `chembl.compound` |
| `chembl-target` | `chembl.target` |
| `coding_std` | `insdc.cds` |
| `complex-portal` | `complexportal` |
| `dbgap` | `dbgap` |
| `efo` | `efo` |
| `emblstandard` | `insdc` |
| `emdb` | `emdb` |
| `empiar` | `empiar` |
| `ensembl_gene` | `ensembl` |
| `eva_studies` | `bioproject` |
| `genome_assembly` | `insdc.gca` |
| `geo` | `geo` |
| `geo_datasets` | `geo` |
| `go` | `go` |
| `gpcrdb` | `gpcrdb` |
| `gpmdb` | `gpmdb` |
| `hgnc` | `hgnc` |
| `interpro7_active-site` | `interpro` |
| `interpro7_binding-site` | `interpro` |
| `interpro7_conserved-site` | `interpro` |
| `interpro7_domain` | `interpro` |
| `interpro7_ptm` | `interpro` |
| `interpro7_repeat` | `interpro` |
| `lincs` | `lincs.data` |
| `lrg` | `lrg` |
| `massive` | `massive` |
| `merops_family` | `merops.family` |
| `merops_id` | `merops` |
| `mesh` | `mesh` |
| `metabolights` | `metabolights` |
| `metabolights_dataset` | `metabolights` |
| `metagenomics_projects` | `mgnify.proj` |
| `omim` | `mim` |
| `pdbe` | `pdb` |
| `pdbechem` | `pdb-ccd` |
| `pfam_entries` | `pfam` |
| `project` | `bioproject` |
| `rfam` | `rfam` |
| `rhea` | `rhea` |
| `rnacentral` | `rnacentral` |
| `sc-experiments` | `gxa.expt` |
| `sra-analysis` | `insdc.sra` |
| `sra-experiment` | `insdc.sra` |
| `sra-run` | `insdc.sra` |
| `sra-study` | `insdc.sra` |
| `taxonomy` | `taxonomy` |
| `uniparc` | `uniparc` |
| `uniprot` | `uniprot` |
| `uniprot-covid19` | `uniprot` |
| `uniref100` | `uniref` |
| `uniref50` | `uniref` |
| `uniref90` | `uniref` |
