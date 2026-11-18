"""The ebisearch_get_entries tool: whole entries from one domain, by ID."""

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
from ebisearch_mcp.models.get_entries import GetEntriesResult
from ebisearch_mcp.models.source import with_timing
from ebisearch_mcp.observability import log_tool_call

TOOL_NAME = "ebisearch_get_entries"


def register(server: MCPServer, settings: Settings) -> None:
    """Add the tool to the server."""

    @server.tool(
        name=TOOL_NAME,
        title="EBI Search: get whole entries by ID",
        annotations=ToolAnnotations(
            read_only_hint=True, idempotent_hint=True, open_world_hint=True
        ),
    )
    async def ebisearch_get_entries(
        domain: Annotated[
            str,
            Field(description="ID of the domain the entries are in, e.g. 'uniprot'."),
        ],
        ids: Annotated[
            list[str],
            Field(
                min_length=1,
                max_length=settings.get_entries_max_ids,
                description="Entry IDs (accessions) from that domain, e.g. "
                "['P38398', 'P04637'].",
            ),
        ],
        ctx: Context,
        field: Annotated[
            str | None,
            Field(
                description="Only to read on in a long field: the field ID from "
                "an entry's `fields_continued`, with that entry's ID as the only "
                "ID."
            ),
        ] = None,
        start: Annotated[
            int,
            Field(
                ge=0,
                description="Only with `field`: the position to read on from, as "
                "given in `fields_continued`.",
            ),
        ] = 0,
    ) -> GetEntriesResult:
        """Get whole entries from one EMBL-EBI database ("domain") by their IDs.

        Use this for the few entries needed to answer the question: when
        ebisearch_multi_search shortened their text (`fields_shortened`), or
        when the question gives an entry ID. Text is never shortened.

        Very long answers come in parts. Entries that did not fit are listed in
        `not_included`: ask for them in another call. A field whose text
        continues is listed in the entry's `fields_continued`: to read on, call
        again with that entry's ID only, `field` and `start`. IDs that do not
        exist in the domain are listed in `not_found`. Cross-references to
        other databases are not included: ebisearch_get_cross_references
        follows them.

        When answering from these entries, name the domain and entry IDs used
        (e.g. UniProt P42212), with their links.
        """
        client: EBISearchClient = ctx.request_context.lifespan_context

        with log_tool_call(
            TOOL_NAME, domain=domain, ids=ids, field=field, start=start
        ) as details:
            try:
                result = await client.get_entries(domain, ids, field, start)
            except InvalidQueryError as exc:
                raise ToolError(
                    f"{exc} Please adjust the request and try again."
                ) from exc
            except EBISearchUnavailableError as exc:
                raise ToolError(
                    f"{exc} EBI Search may be busy; try again in a moment."
                ) from exc
            except UnexpectedResponseError as exc:
                raise ToolError(
                    f"{exc} This is a problem on the server side, not with the request."
                ) from exc

            details["entries_returned"] = len(result.entries)
            details["not_found"] = len(result.not_found)
            details["not_included"] = len(result.not_included)
            details["chars_returned"] = sum(
                len(text) for entry in result.entries for text in entry.fields.values()
            )
            return with_timing(result)
