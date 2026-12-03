"""The ebi_ebisearch_get_matching_entries tool: entries found by a search, in
chosen EBI Search domains."""

from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, ToolAnnotations
from pydantic import Field

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.exceptions import EBISearchError
from ebisearch_mcp.models.answer_size import fit_multi_search
from ebisearch_mcp.models.multi_search import EBI_MAX_RETRIEVABLE, MultiSearchResult
from ebisearch_mcp.models.source import with_timing
from ebisearch_mcp.observability import log_tool_call, outcome_of
from ebisearch_mcp.tools.errors import tool_error
from ebisearch_mcp.tools.limits import answer_limit, query_limit, with_limits

TOOL_NAME = "ebi_ebisearch_get_matching_entries"

DESCRIPTION = """\
Get entries from chosen EMBL-EBI databases ("domains"), in parallel.

Use ebi_ebisearch_get_matching_domains first to see which domains have results,
then choose the domains relevant to the question by what they contain,
not by how many hits they have. Entries are returned best match first,
each with an ID, the domain's own fields and a link for citing. What
each field means is in that domain's `field_descriptions`. Long text is
shortened; `fields_shortened` lists which fields, and
ebi_ebisearch_get_entries_by_id returns the full text.

Results are partial: `total_hits` is how many entries match and
`returned` how many are included. If the answer is not in the returned
entries, narrow the search, ask for more with `next_start`, or try
another domain; do not conclude that nothing exists. Domains that
could not be searched are listed in `failures` with the reason.

When answering from these entries, name the domain and entry IDs used
(e.g. UniProt P42212), with their links.
"""


def register(server: MCPServer, settings: Settings) -> None:
    """Add the tool to the server."""

    @server.tool(
        name=TOOL_NAME,
        description=with_limits(
            DESCRIPTION,
            settings,
            f"up to {settings.multi_search_max_domains} domains",
            f"{settings.multi_search_default_entries} entries per domain by "
            f"default, at most {settings.multi_search_max_entries} (and at most "
            f"{settings.multi_search_max_total_entries} in all, shared between the "
            "domains)",
            f"long text cut to {settings.text_max_chars} characters",
            answer_limit(settings),
            f"`start` up to {EBI_MAX_RETRIEVABLE:,}",
            query_limit(settings),
        ),
        title="EBI Search: get entries from chosen domains",
        annotations=ToolAnnotations(
            read_only_hint=True, idempotent_hint=True, open_world_hint=True
        ),
    )
    async def ebi_ebisearch_get_matching_entries(
        query: Annotated[
            str,
            Field(
                description="Search text as typed into EBI Search, e.g. 'brca1'. "
                "Field searches narrow results, e.g. 'hemoglobin AND "
                "TAXONOMY:9606' (human) in pdbe. Field names differ between "
                "domains and are case-sensitive; a domain without a field the "
                "search names is listed in `failures`."
            ),
        ],
        domains: Annotated[
            list[str],
            Field(
                min_length=1,
                max_length=settings.multi_search_max_domains,
                description="IDs of the domains to search, as listed by "
                "ebi_ebisearch_get_matching_domains, e.g. ['uniprot', 'ensembl_gene']. "
                "Choose the few most relevant to the question, usually 1-5 (at "
                f"most {settings.multi_search_max_domains}).",
            ),
        ],
        ctx: Context,
        entries_per_domain: Annotated[
            int | None,
            Field(
                ge=1,
                le=settings.multi_search_max_entries,
                description=f"Entries to return from each domain "
                f"(default {settings.multi_search_default_entries}, at most "
                f"{settings.multi_search_max_entries}). Ask for more only when the "
                "question needs it.",
            ),
        ] = None,
        start: Annotated[
            int,
            Field(
                ge=0,
                description="Position of the first entry, for getting more "
                "entries: use a domain's `next_start`, with only that domain.",
            ),
        ] = 0,
    ) -> Annotated[CallToolResult, MultiSearchResult]:
        """Answer the call; what the tool does is in DESCRIPTION."""
        client: EBISearchClient = ctx.request_context.lifespan_context

        with log_tool_call(
            TOOL_NAME,
            query=query,
            domains=domains,
            entries_per_domain=entries_per_domain,
            start=start,
        ) as details:
            try:
                result = await client.multi_search(
                    query, domains, entries_per_domain, start
                )
            except EBISearchError as exc:
                return tool_error(exc, details, what="search")

            details["entries_returned"] = sum(r.returned for r in result.results)
            details["domains_searched"] = len(result.results)
            details["domains_failed"] = len(result.failures)
            details["outcome"] = outcome_of(len(result.results), len(result.failures))
            return with_timing(fit_multi_search(result, settings.answer_max_chars))
