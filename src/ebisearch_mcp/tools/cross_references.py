"""The ebi_ebisearch_get_cross_references tool: links from entries to other domains."""

from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, ToolAnnotations
from pydantic import Field

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.exceptions import EBISearchError
from ebisearch_mcp.models.answer_size import fit_cross_references
from ebisearch_mcp.models.cross_references import CrossReferencesResult
from ebisearch_mcp.models.source import with_timing
from ebisearch_mcp.observability import log_tool_call, outcome_of
from ebisearch_mcp.tools.errors import tool_error
from ebisearch_mcp.tools.limits import answer_limit, with_limits

TOOL_NAME = "ebi_ebisearch_get_cross_references"

DESCRIPTION = """\
Follow links from EMBL-EBI entries to related entries in other domains.

Use this for questions about how entries are connected across
databases, e.g. a protein's InterPro domains, AlphaFold model or the
same protein in other species. Without `target_domain`, it lists the
domains each entry links to, with counts; call again with one of them
as `target_domain` to get the linked entries, each with an ID, the
domain's own fields and a link for citing. Long text is shortened;
ebi_ebisearch_get_entries_by_id returns the full text.

Links are stored in one direction only, so a domain that is not
listed may still have entries linking to these ones. When an entry
has no links to `target_domain`, entries there that mention its ID
are returned in `mentioned_in` instead: likely related, but not
confirmed links. Do not conclude that nothing is related. IDs that do
not exist are listed in `not_found`.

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
            f"up to {settings.cross_references_max_ids} IDs",
            f"with target_domain, {settings.cross_references_default_entries} "
            "linked entries per entry by default, at most "
            f"{settings.cross_references_max_entries} (and at most "
            f"{settings.cross_references_max_total_entries} in all)",
            answer_limit(settings),
        ),
        title="EBI Search: follow links to other domains",
        annotations=ToolAnnotations(
            read_only_hint=True, idempotent_hint=True, open_world_hint=True
        ),
    )
    async def ebi_ebisearch_get_cross_references(
        domain: Annotated[
            str,
            Field(description="Domain ID the entries are in, e.g. 'uniprot'."),
        ],
        ids: Annotated[
            list[str],
            Field(
                min_length=1,
                max_length=settings.cross_references_max_ids,
                description="Entry IDs in that domain, e.g. ['P38398'], at most "
                f"{settings.cross_references_max_ids}. Prefixed IDs for the domain "
                "work too, e.g. 'uniprot:P38398'.",
            ),
        ],
        ctx: Context,
        target_domain: Annotated[
            str | None,
            Field(
                description="Domain to follow the links into, e.g. "
                "'interpro7_domain'. Leave out to see which domains the entries "
                "link to, and how many entries in each."
            ),
        ] = None,
        entries_per_page: Annotated[
            int | None,
            Field(
                ge=1,
                le=settings.cross_references_max_entries,
                description=f"With target_domain: linked entries to return per "
                f"entry (default {settings.cross_references_default_entries}, at "
                f"most {settings.cross_references_max_entries}).",
            ),
        ] = None,
        start: Annotated[
            int,
            Field(
                ge=0,
                description="With target_domain: position of the first linked "
                "entry, for getting more: use `next_start`, with only that ID.",
            ),
        ] = 0,
    ) -> Annotated[CallToolResult, CrossReferencesResult]:
        """Answer the call; what the tool does is in DESCRIPTION."""
        client: EBISearchClient = ctx.request_context.lifespan_context

        with log_tool_call(
            TOOL_NAME,
            domain=domain,
            ids=ids,
            target_domain=target_domain,
            entries_per_page=entries_per_page,
            start=start,
        ) as details:
            try:
                result = await client.get_cross_references(
                    domain, ids, target_domain, entries_per_page, start
                )
            except EBISearchError as exc:
                return tool_error(exc, details, what="request")

            targets = [r.target for r in result.results if r.target is not None]
            details["entries_found"] = len(result.results)
            details["not_found"] = len(result.not_found)
            details["entries_failed"] = len(result.failures)
            details["linked_entries_returned"] = sum(t.returned for t in targets)
            details["mentions_returned"] = sum(len(t.mentioned_in) for t in targets)
            details["outcome"] = outcome_of(
                len(result.results) + len(result.not_found), len(result.failures)
            )
            return with_timing(fit_cross_references(result, settings.answer_max_chars))
