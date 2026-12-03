# Outcomes: no results, missing records, partial and failed calls

The EMBL-EBI MCP guidelines (§6) ask every server to document how it reports
missing records and partial failures, so that callers can tell usable data from
failed work, and know what to do next. This page is that description for the
ebi-search server.

## The rules

- **No matches is not an error.** A search that worked but matched nothing is a
  normal answer with an empty list.
- **Asking for records that do not exist is an error.** When none of the IDs asked
  for exist, the call is an error with the code `not_found`.
- **Partly worked is not an error.** When some parts worked (some domains, some
  IDs), the answer has the data, and lists what failed or was not found next to it.
- **Nothing worked is an error.** When every part failed, the call is an error with
  the code `all_failed`, so an empty answer never looks like a success.
- **Every answer starts with `status`:** `"ok"` when everything asked for is
  answered, `"partial"` when part is missing from the answer (the rows marked
  *partial* below). Getting more results with `next_start`, or reading on in a long
  field, is normal paging and does not make an answer partial.
- **Every error has a code and a cause**, in the result's `_meta`:
  `ebisearch-mcp/code` says what went wrong, `ebisearch-mcp/cause` whose fault it
  was (`request`, `ebi_search`, `server` or `busy`). The README lists every code.
  "Error" means the MCP result has `isError: true`, with a message saying what
  happened and what to do.

## Per tool

### `ebi_ebisearch_get_matching_domains`

| Situation | What you get | Error? | What to do |
|---|---|---|---|
| Matches found | `domains`, with hit counts | No | — |
| Nothing matches | `domains: []`, `total_hits: 0` | No | Try other words |
| So many domains that the answer would be too long for apps | Every domain still listed, with shorter descriptions, and a note | No | `ebi_ebisearch_get_instructions` with a domain describes it in full |
| EBI Search could not count some domains | Those domains in `unavailable_domains` | No, *partial* | They may still have results: search them with `ebi_ebisearch_get_matching_entries` |
| EBI Search could not count at all, or this server is busy | `counts_available: false`, every domain in `unavailable_domains`, and a note saying why | No, *partial* | Choose domains by their descriptions and search them |
| EBI Search is down and the domain list is not available either | Code `ebi_search_unavailable` or `ebi_search_timeout` | Yes | Try again in a moment |
| Empty or too long search text | Code `invalid_request` | Yes | Fix the search text |

### `ebi_ebisearch_get_matching_entries`

| Situation | What you get | Error? | What to do |
|---|---|---|---|
| Entries found | `results`, one per domain, with `total_hits` and `returned` | No | More with `next_start` |
| A domain has no matches | That domain in `results` with `returned: 0` | No | — |
| More entries than fit in an answer apps can read (`ANSWER_MAX_CHARS`) | Fewer entries, a note saying how many were left out, and `next_start` at the first one left out | No | Get the rest with `next_start` |
| Some domains failed (unknown domain, a field the domain does not have, EBI Search failed) | The other domains in `results`; each failed one in `failures`, with its `reason` and `cause` | No, *partial* | Fix the domain or field, or try that domain again |
| **Every** domain failed | Code `all_failed`, with each domain's reason | Yes | Fix the request, or try again if EBI Search failed |
| Empty search text, or no domains | Code `invalid_request` | Yes | Fix the request |

### `ebi_ebisearch_get_entries_by_id`

| Situation | What you get | Error? | What to do |
|---|---|---|---|
| All IDs found | `entries` | No | — |
| Some IDs do not exist | The others in `entries`; the missing ones in `not_found`, with a note when a prefix explains why | No, *partial* | Check those IDs |
| **None** of the IDs exist | Code `not_found`, listing them | Yes | Check the IDs and the domain |
| The answer would be too long | `not_included` lists the entries left out; `fields_continued` the text that continues | No, *partial* | Ask for them in another call, or read on with `field` and `start` |
| Unknown domain, or no IDs | Code `invalid_request` | Yes | Fix the request |

### `ebi_ebisearch_get_cross_references`

| Situation | What you get | Error? | What to do |
|---|---|---|---|
| Links found | `results`, one per ID | No | More with `next_start` |
| An entry has no links into the target domain | `mentioned_in`: entries there that mention its ID, with a note | No | Check them before relying on them |
| EBI Search lists a linked entry more than once (e.g. once per PDBe chain) | Each entry once; `repeats_removed` says how many repeats were dropped | No | — |
| EBI Search counted more linked entries than it sent, with no next page | `not_sent`: how many are missing | No, *partial* | Ask again later |
| More linked entries than fit in an answer apps can read | Fewer entries, a note, and `next_start` at the first one left out | No | Get the rest with `next_start` |
| Some IDs do not exist, or some entries' links could not be fetched | The others in `results`; missing IDs in `not_found`, failed ones in `failures` | No, *partial* | Check those IDs, or try them again |
| **None** of the IDs exist | Code `not_found`, listing them | Yes | Check the IDs and the domain |
| **Every** entry's links failed | Code `all_failed`, with each entry's reason (and any IDs not found) | Yes | Try again if EBI Search failed |
| Unknown domain or target domain | Code `invalid_request` | Yes | Fix the request |

## Any tool

| Situation | Code | What to do |
|---|---|---|
| Arguments that do not fit the tool, e.g. a missing `query`, or more IDs or domains than allowed | `invalid_arguments` | Fix the arguments |
| A tool name that does not exist | `unknown_tool` | Use a tool from the list in the message |
| Too many requests waiting for EBI Search (`ebi_ebisearch_get_matching_domains` instead answers without counts) | `server_busy` | Try again in a moment |
| Too many calls from this caller in the last minute ([docs/rate-limits.md](rate-limits.md)) | `rate_limited` | Wait the seconds in `ebisearch-mcp/retry_after_seconds` |
| EBI Search answered "too many requests" | `ebi_search_rate_limited` | Wait the seconds in `ebisearch-mcp/retry_after_seconds`, if given |
