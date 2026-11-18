"""The ebisearch_global_search tool: where do results exist across EBI?"""

from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.exceptions import (
    EBISearchUnavailableError,
    InvalidQueryError,
    UnexpectedResponseError,
)
from ebisearch_mcp.models.global_search import GlobalSearchResult
from ebisearch_mcp.models.source import with_timing
from ebisearch_mcp.observability import log_tool_call, outcome_of

TOOL_NAME = "ebisearch_global_search"


def register(server: MCPServer, settings: Settings) -> None:
    """Add the tool to the server."""

    @server.tool(
        name=TOOL_NAME,
        title="EBI Search: where are the results?",
        annotations=ToolAnnotations(
            read_only_hint=True, idempotent_hint=True, open_world_hint=True
        ),
    )
    async def ebisearch_global_search(
        query: Annotated[
            str,
            Field(
                description="Search text as typed into EBI Search, e.g. 'brca1' "
                "or 'insulin AND human'."
            ),
        ],
        ctx: Context,
    ) -> GlobalSearchResult:
        """Find which EMBL-EBI databases ("domains") have results, and how many.

        Search even when the text looks misspelt, unusual or meaningless: it
        may be a name or ID you do not know, and only EBI Search can tell
        whether it exists.

        Use this first, to see where data exists across EMBL-EBI resources
        (e.g. UniProt, Europe PMC, PDBe, Ensembl) before searching specific
        domains with ebisearch_multi_search. It returns hit counts per
        domain, with each domain's name, description and category, not the
        entries themselves. Domains that are not listed have no results,
        except those in `unavailable_domains`, which EBI Search could not count
        this time and may have results. Each domain's `id` is the name to use
        when searching that domain.

        If EBI Search cannot count hits this time, `counts_available` is false,
        the counts are null and `unavailable_domains` lists every domain. That
        does not mean there are no results, and searching domains usually
        still works: choose the relevant domains by their descriptions and
        search them with ebisearch_multi_search.
        """
        client: EBISearchClient = ctx.request_context.lifespan_context

        with log_tool_call(TOOL_NAME, query=query) as details:
            try:
                result = await client.global_search(query)
            except InvalidQueryError as exc:
                raise ToolError(
                    f"{exc} Please adjust the search and try again."
                ) from exc
            except EBISearchUnavailableError as exc:
                raise ToolError(
                    f"{exc} EBI Search may be busy; try again in a moment."
                ) from exc
            except UnexpectedResponseError as exc:
                raise ToolError(
                    f"{exc} This is a problem on the server side, not with the search."
                ) from exc

            details["total_hits"] = result.total_hits
            details["domains_with_hits"] = result.domains_with_hits
            details["unavailable_domains"] = len(result.unavailable_domains)
            details["counts_available"] = result.counts_available
            details["outcome"] = outcome_of(
                len(result.domains), len(result.unavailable_domains)
            )
            return with_timing(result)
