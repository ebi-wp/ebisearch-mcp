# Changelog

All notable changes to the ebi-search MCP server, newest first. Versions follow
[Semantic Versioning](https://semver.org/): see "Branches, commits and versions" in
the [README](README.md) for how each version number is chosen, and how to add to
this file.

Each version lists what changed under **Added**, **Changed**, **Deprecated**,
**Removed**, **Fixed** and **Security**. Anything listed under Deprecated keeps
working for at least 3 months, until the date given (see "Breaking changes" in the
README). Changes to tools are what clients and AI apps notice; changes to
benchmarks, CI and deployment are listed too, for the team.

## Unreleased

### Changed
- docs/dependencies.md: the EBI Search API's lack of a rate limit is stated as the
  service's deliberate position (never needed, none planned), not as a gap to close;
  this server gives no access beyond the public API and limits its own callers.
- The README says the server is live, with a list of its resources (server,
  dashboard, docs, registries); the settings table uses the current tool names.

- **Answers are reused for 6 hours** (was 1 minute), as global search counts
  already were: EBI Search's data changes about once a day, so repeated questions,
  from anyone, no longer reach EBI Search again. At most 500 answers are kept per
  server copy; its memory limit is raised to 384 MiB to make room.

### Added
- The page shown to browsers at the server's address links to the code and
  documentation, and to the benchmark dashboard.

## 0.31.1 — 2026-12-03

### Added
- docs/dependencies.md says why callers do not log in: every operation is public
  and read-only, and none uses significant computing, so under the WG guidelines
  (§9.2) login and accounting records are not required while the rate limit and
  abuse controls are in place.
- `server.json`, describing the hosted server for the official MCP Registry
  (`io.github.ebi-wp/ebisearch-mcp`), checked against the registry's schema.

## 0.31.0 — 2026-12-03

### Added
- Every entry links to its page at its own database (`database_url`, e.g.
  https://identifiers.org/uniprot:P42212), through its prefixed ID; the citation
  hint uses it. In testing, the AI built such links itself.
- Cross-references say how many repeated entries were removed
  (`repeats_removed`) and how many linked entries EBI Search counted but did not
  send (`not_sent`; the answer is then `partial`).

### Changed
- **Answers stay readable for MCP apps**: no tool answer is longer than 30,000
  characters (`ANSWER_MAX_CHARS`). In testing, 25 PRIDE entries made a
  62,000-character answer that one app could not take in. Above the limit,
  entries are left out from the end and `next_start` continues from the first
  one left out; the list of domains keeps every domain, with shorter
  descriptions. `GET_ENTRIES_MAX_CHARS` is now 25,000 (was 40,000) so that a
  whole entry fits too.
- Cross-references show each linked entry once: EBI Search can list an entry
  once per part (e.g. UniProt P38398 → PDBe: 50 links, 30 structures), and
  `total_linked` is exact when the whole list is in the answer.
- The instructions ask the AI to use the links given, never to build its own,
  and to point to a database's home page for its citation and licence rather
  than state them from memory.

## 0.30.0 — 2026-12-03

### Added
- Prefixed IDs (CURIEs) for 43 more EBI Search domains, 107 in all, e.g.
  `pride.project:PXD077433` (PRIDE), `ec-code:1.1.1.1` (IntEnz),
  `ega.dataset:EGAD00001003698` (EGA), `gcst:GCST90238578` (GWAS Catalog),
  `px:PXD041499` (jPOST, iProX, PanoramaPublic), `panther.family:PTHR33790`
  (InterPro's PANTHER families) and `ena.embl:MBG7273021` (ENA protein IDs, which
  now all get one). For 5 domains identifiers.org has no prefix, so Bioregistry's
  is used, e.g. `uniprot.proteome:UP000240834`; docs/identifiers.md lists them,
  with why, and `https://bioregistry.io/<curie>` opens every CURIE. The gaps found
  were reported to identifiers.org, and docs/identifiers.md lists them (WG
  guidelines §10.1). All 187 domains were checked
  against identifiers.org with real IDs; docs/identifiers.md says why each other
  domain has none (WG guidelines §10.1). An ID that does not fit its prefix still
  gets no CURIE.

### Fixed
- Rhea entries get their CURIE (e.g. `rhea:10000`). They never had one: EBI
  Search shows them as `RHEA:10000`, which the prefix's pattern does not accept,
  so the plain ID is now tried as well.

## 0.29.1 — 2026-12-03

### Added
- The code is public on GitHub, https://github.com/ebi-wp/ebisearch-mcp, a
  read-only mirror of GitLab updated after every merge (WG guidelines checklist:
  public repository, published on GitHub). The README, CONTRIBUTING.md and
  CITATION.cff give its address.

## 0.29.0 — 2026-12-03

### Changed
- **Three tools are renamed** so that every name starts with a verb, as the WG
  guidelines ask (§4.1, `verb_object`), and the names say what each tool takes:
  `ebi_ebisearch_global_search` is now `ebi_ebisearch_get_matching_domains`,
  `ebi_ebisearch_multi_search` is now `ebi_ebisearch_get_matching_entries` (both
  take a search), and `ebi_ebisearch_get_entries` is now
  `ebi_ebisearch_get_entries_by_id` (takes IDs). The old names are not kept: the
  server is not yet in use outside this project. The settings keep their names.
  The benchmark questions, speed and load tests use the new names, and the
  dashboard shows results saved under any earlier name under the new one, so each
  tool keeps one history.
- A note in CONTRIBUTING.md: the GitHub copy is a read-only mirror of GitLab, and
  how to contribute.

## 0.28.2 — 2026-12-03

### Fixed
- The rate limit exempts EBI's GitLab network (`10.42.0.0/16`), not one address:
  a GitLab machine's address changes between jobs.

## 0.28.1 — 2026-12-03

### Changed
- EBI's GitLab machines (`10.42.28.188`, as the server sees them) are exempt from
  the rate limit on test and prod, so our scheduled tests are never refused.
- The manual CI job `check_caller_address` prints the address that both dev and
  prod see.

## 0.28.0 — 2026-12-03

### Added
- Benchmark results record what the WG asks of a benchmark report (guidelines §3.5):
  the agent benchmark its success over every scheduled answer, completeness (the
  share of expected IDs named), time, tokens per correct answer, tool calls, retries,
  tool errors and calls reaching EBI Search; the speed and load tests the calls
  reaching EBI Search and rate-limit refusals; all three their run conditions
  (protocol and library versions, time limits, retries, cache) and what is not
  measured (`unavailable`).
- The code is open source, under the Apache License 2.0 (`LICENSE`) (WG guidelines
  checklist: OSI-approved licence).
- README: how to connect any MCP app, with the live address and the usual JSON
  config block, instead of one app's commands; and `CITATION.cff`, saying how to cite
  this server and EBI Search (WG guidelines checklist).
- `ebi_ebisearch_get_instructions`: how to use the tools, as a tool, for AI apps that
  ignore the server's instructions; with a domain, also the fields it can be
  searched by and what each means (WG guidelines §4.3).
- [docs/dependencies.md](docs/dependencies.md): what the server depends on and who
  runs each part, and how EBI Search is protected, including the gap: calls straight
  to the EBI Search API are not limited (WG guidelines §9.3, §9.5).
- A limit of 30 tool calls a minute for each caller (internet address); the next
  call gets the error `rate_limited` saying how many seconds to wait. Our own test
  machines can be exempted, and dev has no limit. Every call from one address goes
  to the same copy of the server, so the limit is exact however many copies run. Why 30: [docs/rate-limits.md](docs/rate-limits.md)
  (WG guidelines §9.3).
- When EBI Search answers "too many requests", the error says how long it asked
  to wait (code `ebi_search_rate_limited`, `ebisearch-mcp/retry_after_seconds`).
- The health page (`/health`) shows the address the limit counts the caller as.
- Answers say which release of each database's data was searched, when it was
  last updated, and the database's home page (for its licence and citation), as
  EBI Search publishes them (`release`, `target_release`); and the `source` block
  gives the publication to cite for EBI Search (WG guidelines §5.3).
- Every answer starts with `status`: `"ok"` when everything asked for is answered,
  `"partial"` when part is missing (a domain failed, IDs not found, domains not
  counted), so callers need not check each list (WG guidelines §5.2).
- Every tool error carries a stable code, e.g. `invalid_arguments` or
  `ebi_search_timeout`, in `_meta` under `ebisearch-mcp/code` (WG guidelines §6).
  The README lists all of them.
- A policy for breaking changes: announced in this changelog, the old form kept
  working for at least 3 months, then removed in a new major version (README,
  "Breaking changes").
- [docs/outcomes.md](docs/outcomes.md): what each tool returns when nothing
  matches, when IDs do not exist, and when part or all of a call fails.
- [docs/identifiers.md](docs/identifiers.md): which ID forms the tools accept and
  return, and which of the 64 domains get a prefixed ID (CURIE) (WG guidelines §10.1).

### Changed
- **The tools are renamed** to the guidelines' Institute_Service_Tool pattern:
  `ebi_ebisearch_global_search`, `ebi_ebisearch_multi_search`,
  `ebi_ebisearch_get_entries`, `ebi_ebisearch_get_cross_references` and
  `ebi_ebisearch_get_instructions` (WG guidelines §4.2). The old names are not kept:
  the server is not yet in use outside this project, so this is its first naming,
  not a change for users. The benchmark question set and tests use the new names;
  the dashboard shows saved results under either.
- docs/dependencies.md: the EBI Search API has no rate limit (confirmed by the EBI
  Search team and EBI's front door rules), how one could be added at the front
  door, and which front door and cluster the server uses.
- Every tool's description ends with its limits (most domains, IDs and entries,
  default and largest page sizes, text cut-off, the rate limit), and each input
  says its default and maximum; the server's instructions give the rate limit. The
  numbers come from the settings (WG guidelines §4.4, §5.4, §9.3).
- The server's logs no longer contain the search text, which can include people's
  names: each call's log line has only its length and the search fields it names,
  and the HTTP library no longer logs the address of each request to EBI Search
  (which contains the search text) (WG guidelines §9.4).
- **Calls where nothing worked are now errors**, not empty answers (WG guidelines
  §6): `ebi_ebisearch_multi_search` when every domain failed, and
  `ebi_ebisearch_get_cross_references` when every entry failed (code `all_failed`);
  `ebi_ebisearch_get_entries` and `ebi_ebisearch_get_cross_references` when none of the IDs
  exist (code `not_found`). Calls that partly worked are unchanged.
- `ebi_ebisearch_get_entries` and `ebi_ebisearch_get_cross_references` accept prefixed IDs
  for the domain, e.g. `uniprot:P42212`, as well as `P42212`. A prefixed ID that is
  not found gets a note saying which domain it belongs to, or to give it without
  an unknown prefix (WG guidelines §10.1).
- Calls with wrong arguments, or to a tool that does not exist, get a short, clear
  message naming the argument (or listing the tools), instead of the MCP library's
  raw text. These calls are now logged like any other.

### Fixed
- The speed and load tests, and the agent benchmark, count a call refused by a rate
  limit as such, never as the server's tools failing.

## 0.27.0 — 2026-12-02

### Fixed
- The server tells clients it offers only tools. It used to claim prompts, resources
  and change notifications that it does not have (WG guidelines §8.1).

### Added
- Load test: a "real" level, the busiest hour seen in EBI Search's logs, which can
  be run from GitLab instead of a laptop. The load test fails when too many global
  searches come back without hit counts.

### Security
- Updated semver (used only by the agent benchmark tool) to fix a known weakness.

## 0.26.0 — 2026-11-30

### Added
- Protection for EBI Search when the server is busy: at most 3 global searches at
  once per server copy, a 10-second wait at most, then a quick "busy" answer.
  Global search answers are kept for 6 hours. Work stops when the caller hangs up.

## 0.25.3 — 2026-11-24

### Changed
- Dashboard: every section is clearer for a reader, and only the weekly speed runs
  are shown.

## 0.25.2 — 2026-11-24

### Fixed
- Dashboard: built on the Debian nginx image, which runs on our cluster.

## 0.25.1 — 2026-11-24

### Added
- A benchmark dashboard, built from every saved result and hosted next to the
  server at /ebisearch/mcp/benchmarks/dashboard. It keeps EBI Search's failures
  apart from the server's own.

### Changed
- The three benchmark levels moved to benchmarks/levels, and each result is kept in
  one place only.

## 0.25.0 — 2026-11-23

### Added
- Opening the server's address in a browser shows a page about the server, instead
  of a stream of messages meant for AI apps.

## 0.24.1 — 2026-11-20

### Fixed
- The load test stops by itself once 100 requests have failed.

## 0.24.0 — 2026-11-19

### Added
- A load test of the server, timing the server's own queue apart from EBI Search.

## 0.23.2 — 2026-11-18

### Fixed
- Scheduled CI jobs keep running, and a benchmark result can be saved again.

## 0.23.1 — 2026-11-18

### Fixed
- Benchmark results are saved as the pipeline's user.

## 0.23.0 — 2026-11-18

### Added
- Conformance results from prod are saved after each release.

## 0.22.0 — 2026-11-18

### Added
- A speed test measuring how fast each tool answers.

## 0.21.0 — 2026-11-18

### Added
- The first official agent benchmark runs (for v0.20.0).

## 0.20.0 — 2026-11-18

### Changed
- Agent benchmark answers are marked by code checks first, and by a stronger AI
  judge only where code cannot decide.

## 0.19.0 — 2026-11-18

### Added
- 82 more benchmark questions, taken from real EBI Search searches.

## 0.18.0 — 2026-11-17

### Changed
- Tool answers ask the AI to cite the entry IDs it uses.

## 0.17.0 — 2026-11-17

### Added
- A warning when a search uses a field the database does not have.

## 0.16.0 — 2026-11-17

### Added
- Official benchmarks run against the deployed server.

## 0.15.0 — 2026-11-17

### Changed
- Releases are deployed to prod automatically after test.

## 0.14.0 — 2026-11-16

### Added
- Prefixed IDs (CURIEs) for 48 more EBI Search domains.

## 0.13.0 — 2026-11-16

### Changed
- The public address moved to /ebisearch/mcp.

## 0.12.0 — 2026-11-13

### Added
- Every release is deployed to dev and test, and to prod on request.

## 0.11.0 — 2026-11-13

### Security
- The GitLab deployment agent may only deploy into our own namespaces.

## 0.10.0 — 2026-11-13

### Added
- GitLab deployment agent configuration, and a list of every setting.

## 0.9.0 — 2026-11-12

### Added
- Every entry names the domain it comes from.

## 0.8.0 — 2026-11-11

### Added
- Tool answers say where the data came from (source, data terms) and give prefixed
  IDs (CURIEs), e.g. `uniprot:P42212`.

## 0.7.1 — 2026-11-09

### Fixed
- Cross-references return an error when EBI Search rejects the domain.
- Tool answers are harder for the AI to misread.

## 0.7.0 — 2026-11-09

### Added
- An agent-level benchmark, run with Inspect AI.

## 0.6.2 — 2026-11-09

### Fixed
- Global search falls back correctly when EBI Search cannot count hits, and asks
  the AI to cite entry IDs.
- The pipeline no longer fails when EBI Search is down.

## 0.6.1 — 2026-11-06

### Fixed
- The CI environment is kept out of the project folder.

## 0.6.0 — 2026-11-06

### Added
- The official MCP conformance test, plus a check of each tool over HTTP, run in CI.

## 0.5.0 — 2026-11-05

### Added
- The benchmark question set.

## 0.4.0 — 2026-11-04

### Added
- `ebisearch_get_cross_references`: follow links from entries to other domains.

### Security
- Updated opentelemetry-api to fix a known weakness.

## 0.3.0 — 2026-10-16

### Added
- `ebisearch_get_entries`: whole entries by ID.

## 0.2.0 — 2026-10-15

### Added
- `ebisearch_multi_search`: entries from chosen domains, searched in parallel.

## 0.1.1 — 2026-10-12

### Added
- `ebisearch_global_search`: which domains have results, and how many.

### Security
- OS security updates in the image, and PyJWT updated to fix known weaknesses.

## 0.1.0 — 2026-09-29

### Added
- The project: settings, logging, the server, the Docker image, tests, the CI
  pipeline with checks, security scans and versions, and the Helm chart for dev,
  test and prod.
