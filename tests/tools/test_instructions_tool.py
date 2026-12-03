"""Tests for the ebi_ebisearch_get_instructions tool (guidelines §4.3)."""

from collections.abc import Callable
from typing import Any

import pytest
from mcp import Client

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.server import create_server
from ebisearch_mcp.tools.errors import CODE_KEY
from ebisearch_mcp.tools.instructions import TOOL_NAME

pytestmark = pytest.mark.anyio

FakeEBI = Callable[..., EBISearchClient]


async def call(client: EBISearchClient, arguments: dict[str, Any]) -> Any:
    async with Client(create_server(Settings(), client=client)) as mcp_client:
        return await mcp_client.call_tool(TOOL_NAME, arguments)


async def test_the_guide_covers_order_searches_answers_and_citing(
    fake_ebi: FakeEBI,
) -> None:
    result = await call(fake_ebi(), {})

    data = result.structured_content
    guide = data["guide"]
    assert result.is_error is False
    assert data["status"] == "ok"
    assert data["domain_help"] is None
    for expected in (
        "ebi_ebisearch_get_matching_domains",
        "ebi_ebisearch_get_matching_entries",
        "ebi_ebisearch_get_entries_by_id",
        "ebi_ebisearch_get_cross_references",
        "TAXONOMY:9606",
        "next_start",
        "uniprot:P42212",
        "rate_limited",
        "doi:10.1093/nar/gkaf359",
        "At most 30 tool calls a minute",
    ):
        assert expected in guide, expected


async def test_a_domain_gets_its_search_fields(fake_ebi: FakeEBI) -> None:
    result = await call(fake_ebi(), {"domain": "pdbe"})

    help_ = result.structured_content["domain_help"]
    assert help_["domain_name"] == "PDBe"
    assert "description" in help_["search_fields"]
    assert "TAXONOMY" not in help_["search_fields"]
    assert "GO" in help_["cross_reference_fields"]
    assert help_["entry_fields"]


async def test_an_unknown_domain_is_an_error_with_suggestions(
    fake_ebi: FakeEBI,
) -> None:
    result = await call(fake_ebi(), {"domain": "uniprotkb"})

    assert result.is_error is True
    assert result.meta[CODE_KEY] == "invalid_request"
    assert "Did you mean" in result.content[0].text


async def test_without_the_domain_list_the_answer_is_partial(
    fake_ebi: FakeEBI,
) -> None:
    result = await call(fake_ebi(catalogue=False), {"domain": "uniprot"})

    data = result.structured_content
    assert result.is_error is False
    assert data["status"] == "partial"
    assert data["domain_help"] is None
    assert "unavailable" in data["notes"][0]


async def test_the_server_instructions_point_to_the_tool(fake_ebi: FakeEBI) -> None:
    server = create_server(Settings(), client=fake_ebi())

    assert "ebi_ebisearch_get_instructions" in server.instructions


async def test_links_citations_and_licences_come_from_the_answers(
    fake_ebi: FakeEBI,
) -> None:
    # In testing, the AI built links itself and stated a database's licence
    # from memory (December 2026).
    server = create_server(Settings(), client=fake_ebi())
    async with Client(server) as client:
        guide = (await client.call_tool(TOOL_NAME, {})).structured_content["guide"]

    assert "never links\nyou build yourself" in server.instructions
    assert "home\npage" in server.instructions
    assert "`database_url`" in guide
    assert "do not state them from memory" in guide
