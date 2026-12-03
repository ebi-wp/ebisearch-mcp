"""The ebi_ebisearch_get_instructions tool: how to use the tools (guidelines §4.3).

The same guidance as the server's instructions, and more, as a tool: some AI
apps ignore server instructions, but any can call a tool (WG meeting, 19 October
2026). With a domain, it also gives that domain's search fields, so field names
need not be guessed. It reads only what the server already has: no call goes to
EBI Search, except to load the list of domains if it is not loaded yet.
"""

from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, ToolAnnotations
from pydantic import Field

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.exceptions import EBISearchError
from ebisearch_mcp.models.instructions import InstructionsResult
from ebisearch_mcp.models.source import EBI_SEARCH_CITATION, with_timing
from ebisearch_mcp.observability import log_tool_call
from ebisearch_mcp.tools.errors import tool_error
from ebisearch_mcp.tools.limits import with_limits

TOOL_NAME = "ebi_ebisearch_get_instructions"

DESCRIPTION = """\
How to use the EBI Search tools: which to call first, how to write searches, how
to get more results, what the answers and errors mean, and how to cite.

Call this when unsure how to use the tools. With `domain`, it also lists the
fields that domain can be searched by (e.g. TAXONOMY:9606), with what each means,
so field names need not be guessed."""

UNAVAILABLE_NOTE = (
    "EBI Search's list of domains is unavailable right now, so the domain's fields "
    "cannot be listed. Try again later."
)


def guide(settings: Settings) -> str:
    """The guide, with the server's own limits."""
    rate = (
        f"\n- At most {settings.rate_limit_per_minute} tool calls a minute; above "
        "that, a call is refused with the number of seconds to wait."
        if settings.rate_limit_per_minute
        else ""
    )
    return f"""\
1. Find where results are: ebi_ebisearch_get_matching_domains with the user's
   words. It lists the EBI Search domains (databases) that have results, with how
   many and what each domain contains.
2. Get entries: ebi_ebisearch_get_matching_entries on the few domains relevant to
   the question (usually 1-5), chosen by what they contain, not by how many
   results they have.
3. Read whole entries: ebi_ebisearch_get_entries_by_id, for the entries needed to
   answer, or when the question gives an entry ID.
4. Follow links between databases: ebi_ebisearch_get_cross_references, e.g. a
   protein's structures or domains.

Writing searches
- Words as typed: brca1. A phrase in double quotes: "green fluorescent protein".
- AND, OR and NOT in capitals: insulin AND human.
- A field and a value narrow the search: TAXONOMY:9606 (human). Field names differ
  between domains and are case-sensitive: call ebi_ebisearch_get_instructions with
  `domain` to see them.
- Search even when the text looks misspelt or meaningless: it may be a name or ID
  only EBI Search knows. Ask what the user meant only after searching.

Getting more
- ebi_ebisearch_get_matching_entries and ebi_ebisearch_get_cross_references
  return one page: `next_start` gets the next.
- ebi_ebisearch_get_matching_entries shortens long text (`fields_shortened`);
  ebi_ebisearch_get_entries_by_id gives it in full. Very long entries come in
  parts (`not_included`, `fields_continued`).

Entry IDs
- As the domain lists them (P42212) or with its prefix (uniprot:P42212). Answers
  give both (`id`, `curie`) and links: `database_url` opens the entry at its
  own database (e.g. UniProt), `url` in EBI Search.

Reading answers
- `status` is "ok", or "partial" when part is missing: see `failures`,
  `not_found`, `unavailable_domains` or `not_sent`.
- A long answer leaves entries out to stay readable, and says so in `notes`;
  `next_start` gets the rest.
- A search with no results is not an error: say nothing was found. Results that
  could not be fetched are not evidence that nothing exists.
- Errors say what happened and what to do, with a code in `_meta` under
  `ebisearch-mcp/code`, e.g. not_found, all_failed, rate_limited,
  ebi_search_timeout.

Answering
- Answer only from these tools' results, not from prior knowledge.
- Name the domain and entry IDs used, with their links exactly as given
  (`database_url`, or else `url`), e.g. UniProt P42212; never build links.
- To cite EBI Search: {EBI_SEARCH_CITATION}.
- Each database's own citation and licence: answers give its release and home
  page (`release`, `target_release`), not its paper or licence. Point to the
  home page; do not state them from memory.

Limits
- Each tool's limits are at the end of its description.{rate}"""


def register(server: MCPServer, settings: Settings) -> None:
    """Add the tool to the server."""

    @server.tool(
        name=TOOL_NAME,
        description=with_limits(DESCRIPTION, settings),
        title="EBI Search: how to use these tools",
        annotations=ToolAnnotations(
            read_only_hint=True, idempotent_hint=True, open_world_hint=False
        ),
    )
    async def ebi_ebisearch_get_instructions(
        ctx: Context,
        domain: Annotated[
            str | None,
            Field(
                description="A domain ID, e.g. 'uniprot', to also list the fields "
                "it can be searched by. Leave out for the guide only."
            ),
        ] = None,
    ) -> Annotated[CallToolResult, InstructionsResult]:
        """Answer the call; what the tool does is in DESCRIPTION."""
        client: EBISearchClient = ctx.request_context.lifespan_context

        with log_tool_call(TOOL_NAME, domain=domain) as details:
            result = InstructionsResult(guide=guide(settings), domain=domain)
            if domain is not None:
                try:
                    result.domain_help = await client.domain_help(domain)
                except EBISearchError as exc:
                    return tool_error(exc, details, what="request")
                if result.domain_help is None:
                    result.notes.append(UNAVAILABLE_NOTE)
            return with_timing(result)
