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
| `curie` | The ID with its database's prefix (a CURIE), as registered at [identifiers.org](https://identifiers.org/) (for 5 domains, only at [Bioregistry](https://bioregistry.io/)); `null` when there is none | `uniprot:P42212` |
| `url` | A link to the entry in EBI Search, for citing | `https://www.ebi.ac.uk/ebisearch/search?query=P42212&db=uniprot` |

`https://identifiers.org/<curie>` opens the entry at its home database, e.g.
<https://identifiers.org/uniprot:P42212>. `https://bioregistry.io/<curie>` opens
every CURIE we give, including the 5 that identifiers.org does not have yet.

### When an entry gets a CURIE

Only for the domains below, and only when the ID matches the pattern the registry
gives for that prefix, so an unexpected ID never gets a wrong CURIE. Some IDs already
contain their prefix (e.g. `CHEBI:15377`, `GO:0008150`); they are returned as they are.

The prefixes come from identifiers.org (copied on 10 and 16 November and 3 December
2026), which the guidelines prefer. Where identifiers.org has none, we looked in
Bioregistry, as the guidelines ask: the 5 prefixes used from there are listed,
with why, in "Prefixes from Bioregistry" below.

All 187 EBI Search domains were checked on 3 December 2026: five or more real IDs
from each were tested against every identifiers.org prefix. Every domain not in
the table below has `curie: null`, for one of these reasons:

- **No prefix fits:** identifiers.org has no prefix for the database's IDs, e.g.
  AlphaFold DB (`AF-V6M9D6-F1`), IPD-KIR (`KIR00001`), IPD-MHC (`NHP00001`) and
  CancerModels.org (`SIDM00995_CMP`); nor has Bioregistry. These were reported to
  identifiers.org (see "Gaps reported to identifiers.org", below).
- **The prefix does not cover every ID form:** e.g. MGnify analysis IDs, which
  carry a pipeline version (`MGYA00484974_4.1`). In `emblcon`, scaffold IDs such as
  `ALWZ05S0379616` get no CURIE, while its other IDs do.
- **A prefix fits, but means something else:** e.g. PaxDb IDs fit a prefix for a
  protein, not a dataset; IMGT/HLA IDs fit one for an allele name, not an accession;
  Single Cell Expression Atlas genes fit the prefix for the (bulk) Expression Atlas,
  which opens a different site.
- **The IDs are not the database's own:** e.g. Reactome's IDs in EBI Search;
  Europe PMC's, which are PubMed IDs only for some articles; PDBe-KB's and
  VarSite's, which are UniProt accessions; IntAct's and Open Targets', which join
  two IDs; and the EXPOSE mappings, which mix other databases' IDs.
- **Not database records:** e.g. the EBI website's pages, people and training.

### Domains with an identifiers.org CURIE (102)

| Domain | identifiers.org prefix |
|---|---|
| `atlas-experiments` | `gxa.expt` |
| `atlas-genes` | `gxa.gene` |
| `atlas-genes-differential` | `gxa.gene` |
| `bioimages` | `biostudies` |
| `biomodels` | `biomodels.db` |
| `biomodels_autogen` | `biomodels.db` |
| `biosamples` | `biosample` |
| `biosamples-covid19` | `biosample` |
| `biostudies-arrayexpress` | `arrayexpress` |
| `biostudies-literature` | `biostudies` |
| `biostudies-other` | `biostudies` |
| `biotools` | `biotools` |
| `cellosaurus` | `cellosaurus` |
| `chebi` | `chebi` |
| `chembl-assay` | `chembl` |
| `chembl-document` | `chembl` |
| `chembl-molecule` | `chembl.compound` |
| `chembl-target` | `chembl.target` |
| `coding_con` | `ena.embl` |
| `coding_std` | `ena.embl` |
| `coding_tls` | `ena.embl` |
| `coding_tsa` | `ena.embl` |
| `coding_wgs_1` | `ena.embl` |
| `coding_wgs_2` | `ena.embl` |
| `coding_wgs_3` | `ena.embl` |
| `complex-portal` | `complexportal` |
| `dbgap` | `dbgap` |
| `dome-registry` | `dome` |
| `earlycause-molecular-sequences` | `bioproject` |
| `efo` | `efo` |
| `ega` | `ega.dataset` |
| `ega-bycovid` | `ega.dataset` |
| `embl-covid19` | `insdc` |
| `embl-pathogen` | `insdc` |
| `emblcon` | `insdc` |
| `emblstandard` | `insdc` |
| `emdb` | `emdb` |
| `empiar` | `empiar` |
| `ensembl_gene` | `ensembl` |
| `eva` | `bioproject` |
| `eva_studies` | `bioproject` |
| `genome_assembly` | `insdc.gca` |
| `geo` | `geo` |
| `geo_datasets` | `geo` |
| `gnps` | `massive` |
| `go` | `go` |
| `gpcrdb` | `gpcrdb` |
| `gpmdb` | `gpmdb` |
| `gwas_catalog` | `gcst` |
| `hgnc` | `hgnc` |
| `hpa-covid19` | `hpa` |
| `intenz` | `ec-code` |
| `interpro7_active-site` | `interpro` |
| `interpro7_binding-site` | `interpro` |
| `interpro7_coiled_coil` | `pfam` |
| `interpro7_conserved-site` | `interpro` |
| `interpro7_disordered` | `pfam` |
| `interpro7_domain` | `interpro` |
| `interpro7_family` | `panther.family` |
| `interpro7_ptm` | `interpro` |
| `interpro7_repeat` | `interpro` |
| `iprox` | `px` |
| `jpost` | `px` |
| `lincs` | `lincs.data` |
| `lrg` | `lrg` |
| `massive` | `massive` |
| `merops_family` | `merops.family` |
| `merops_id` | `merops` |
| `mesh` | `mesh` |
| `metabolights` | `metabolights` |
| `metabolights_dataset` | `metabolights` |
| `metabolomics_workbench` | `mw.study` |
| `metagenomics_projects` | `mgnify.proj` |
| `omim` | `mim` |
| `panorama` | `px` |
| `pdbe` | `pdb` |
| `pdbechem` | `pdb-ccd` |
| `pfam_entries` | `pfam` |
| `pride` | `pride.project` |
| `project` | `bioproject` |
| `rfam` | `rfam` |
| `rhea` | `rhea` |
| `rnacentral` | `rnacentral` |
| `sc-experiments` | `gxa.expt` |
| `sra-analysis` | `insdc.sra` |
| `sra-analysis-covid19` | `insdc.sra` |
| `sra-analysis-mpox` | `insdc.sra` |
| `sra-experiment` | `insdc.sra` |
| `sra-run` | `insdc.sra` |
| `sra-sample` | `biosample` |
| `sra-study` | `insdc.sra` |
| `sra-submission` | `insdc.sra` |
| `taxonomy` | `taxonomy` |
| `tls_masters` | `insdc` |
| `tsa_masters` | `insdc` |
| `uniparc` | `uniparc` |
| `uniprot` | `uniprot` |
| `uniprot-covid19` | `uniprot` |
| `uniref100` | `uniref` |
| `uniref50` | `uniref` |
| `uniref90` | `uniref` |
| `wgs_masters` | `insdc` |

### Prefixes from Bioregistry (5)

For these domains identifiers.org has no prefix, so Bioregistry's is used
(copied on 3 December 2026), as the guidelines allow (§10.1). In each case the
ID is the database's own accession, the prefix means the same thing, and 100 real
IDs from EBI Search were checked against it. `https://bioregistry.io/<curie>`
opens them; `https://identifiers.org/<curie>` does not yet. Each was reported to
identifiers.org (below); once it adds the prefix, it replaces this one.

| Domain | Bioregistry prefix | What the ID is | ID form | Opens at |
|---|---|---|---|---|
| `g2p` | `g2p` | Gene2Phenotype record (a gene–disease link) | `G2P00001` | `https://www.ebi.ac.uk/gene2phenotype/lgd/<id>` |
| `human_diseases` | `uniprot.disease` | UniProt disease | `DI-04240` | `https://www.uniprot.org/diseases/<id>` |
| `interpro7_region` | `antifam` | AntiFam family (spurious protein families) | `ANF00001` | `https://www.ebi.ac.uk/interpro/entry/antifam/<id>` |
| `merops_clan` | `merops.clan` | MEROPS peptidase clan | `AA` | `https://www.ebi.ac.uk/merops/cgi-bin/clansum?clan=<id>` |
| `proteomes` | `uniprot.proteome` | UniProt proteome | `UP000240834` | `https://www.uniprot.org/proteomes/<id>` |

MEROPS clans have no ID pattern in Bioregistry: we accept two capital letters
(e.g. `AA`), which leaves out the placeholders for peptidases in no clan (e.g.
`A-`), so they get no CURIE.

### Gaps reported to identifiers.org

The guidelines ask teams to report the gaps they find back to identifiers.org
(§10.1). On 3 December 2026 we sent its maintainers this list, each with a real
EBI Search ID:

- **No prefix in identifiers.org or Bioregistry:** AlphaFold DB (`AF-V6M9D6-F1`),
  IPD-KIR (`KIR00001`), IPD-MHC (`NHP00001`), IPD-IMGT/HLA accessions
  (`HLA00001`), CancerModels.org (`SIDM00995_CMP`), Single Cell Expression Atlas
  genes (`ENSG00000286106`), PeptideAtlas experiments (`PAe000360`) and DGVa
  (`essv22130467`).
- **Prefixes whose pattern misses real IDs:** `insdc` and `ena.embl` (WGS scaffold
  IDs, `ALWZ05S0379616`), `insdc.cds` (current ENA protein IDs, `NRP60194`,
  `MBG7273021`), `mgnify.analysis` (versioned IDs, `MGYA00484974_4.1`) and
  `cath.superfamily` (Gene3D's form, `G3DSA:1.20.5.70`).
- **In Bioregistry but not identifiers.org:** `uniprot.proteome`,
  `uniprot.disease`, `g2p`, `antifam` and `merops.clan` (the 5 above).

When identifiers.org adds or fixes any of these, the domains concerned get a
CURIE here.
