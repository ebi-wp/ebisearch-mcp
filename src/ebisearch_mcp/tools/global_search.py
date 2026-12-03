"""The ebi_ebisearch_get_matching_domains tool: where do results exist across EBI?"""

from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, ToolAnnotations
from pydantic import Field

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.exceptions import EBISearchError
from ebisearch_mcp.models.answer_size import fit_global_search
from ebisearch_mcp.models.global_search import GlobalSearchResult
from ebisearch_mcp.models.source import with_timing
from ebisearch_mcp.observability import log_tool_call, outcome_of
from ebisearch_mcp.tools.errors import tool_error
from ebisearch_mcp.tools.limits import query_limit, with_limits

TOOL_NAME = "ebi_ebisearch_get_matching_domains"

DESCRIPTION = """\
Find which EMBL-EBI databases ("domains") have results, and how many.

Search even when the text looks misspelt, unusual or meaningless: it
may be a name or ID you do not know, and only EBI Search can tell
whether it exists.

Use this first, to see where data exists across EMBL-EBI resources
(e.g. UniProt, Europe PMC, PDBe, Ensembl) before searching specific
domains with ebi_ebisearch_get_matching_entries. It returns hit counts per
domain, with each domain's name, description and category, not the
entries themselves. Domains that are not listed have no results,
except those in `unavailable_domains`, which EBI Search could not count
this time and may have results. Each domain's `id` is the name to use
when searching that domain.

If EBI Search cannot count hits this time, `counts_available` is false,
the counts are null and `unavailable_domains` lists every domain. That
does not mean there are no results, and searching domains may still
work: choose the relevant domains by their descriptions and
search them with ebi_ebisearch_get_matching_entries.
"""


def register(server: MCPServer, settings: Settings) -> None:
    """Add the tool to the server."""

    @server.tool(
        name=TOOL_NAME,
        description=with_limits(
            DESCRIPTION,
            settings,
            query_limit(settings),
            f"answers up to {settings.answer_max_chars:,} characters: when longer, "
            "domain descriptions are shortened (every domain is still listed)",
        ),
        title="EBI Search: where are the results?",
        annotations=ToolAnnotations(
            read_only_hint=True, idempotent_hint=True, open_world_hint=True
        ),
    )
    async def ebi_ebisearch_get_matching_domains(
        query: Annotated[
            str,
            Field(
                description="Search text as typed into EBI Search, e.g. 'brca1' "
                "or 'insulin AND human'."
            ),
        ],
        ctx: Context,
    ) -> Annotated[CallToolResult, GlobalSearchResult]:
        """Answer the call; what the tool does is in DESCRIPTION."""
        client: EBISearchClient = ctx.request_context.lifespan_context

        with log_tool_call(TOOL_NAME, query=query) as details:
            try:
                result = await client.global_search(query)
            except EBISearchError as exc:
                return tool_error(exc, details, what="search")

            details["total_hits"] = result.total_hits
            details["domains_with_hits"] = result.domains_with_hits
            details["unavailable_domains"] = len(result.unavailable_domains)
            details["counts_available"] = result.counts_available
            details["outcome"] = outcome_of(
                len(result.domains), len(result.unavailable_domains)
            )
            return with_timing(fit_global_search(result, settings.answer_max_chars))
