"""Every answer starts with `status`: "ok" when everything asked for is
answered, "partial" when part is missing (guidelines §5.2)."""

from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from mcp import Client

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.server import create_server

pytestmark = pytest.mark.anyio

FakeEBI = Callable[..., EBISearchClient]


async def status_of(client: EBISearchClient, tool: str, arguments: dict) -> Any:
    async with Client(create_server(Settings(), client=client)) as mcp_client:
        result = await mcp_client.call_tool(tool, arguments)
    assert result.is_error is False
    assert next(iter(result.structured_content)) == "status"
    return result.structured_content["status"]


async def test_every_tool_declares_its_status(fake_ebi: FakeEBI) -> None:
    async with Client(create_server(Settings(), client=fake_ebi())) as client:
        tools = (await client.list_tools()).tools

    for tool in tools:
        status = tool.output_schema["properties"]["status"]
        assert status["enum"] == ["ok", "partial"], tool.name
        assert status["description"].startswith("'ok' when"), tool.name


@pytest.mark.parametrize(
    ("tool", "arguments", "expected"),
    [
        (
            "ebi_ebisearch_get_matching_entries",
            {"query": "brca1", "domains": ["uniprot"]},
            "ok",
        ),
        # One domain is unknown, the other answers.
        (
            "ebi_ebisearch_get_matching_entries",
            {"query": "brca1", "domains": ["uniprot", "uniprotkb"]},
            "partial",
        ),
        (
            "ebi_ebisearch_get_entries_by_id",
            {"domain": "uniprot", "ids": ["P38398"]},
            "ok",
        ),
        (
            "ebi_ebisearch_get_entries_by_id",
            {"domain": "uniprot", "ids": ["P38398", "NOPE1"]},
            "partial",
        ),
        (
            "ebi_ebisearch_get_cross_references",
            {"domain": "uniprot", "ids": ["P38398"]},
            "ok",
        ),
    ],
)
async def test_status_says_whether_part_is_missing(
    fake_ebi: FakeEBI, tool: str, arguments: dict, expected: str
) -> None:
    assert await status_of(fake_ebi(), tool, arguments) == expected


async def test_global_search_is_partial_when_some_domains_were_not_counted(
    fake_ebi: FakeEBI, brca1_response: Any, p53_partial_response: Any
) -> None:
    def answer(response: Any) -> Callable[[httpx2.Request], httpx2.Response]:
        return lambda request: httpx2.Response(200, json=response)

    complete = await status_of(
        fake_ebi(answer(brca1_response)),
        "ebi_ebisearch_get_matching_domains",
        {"query": "brca1"},
    )
    partial = await status_of(
        fake_ebi(answer(p53_partial_response)),
        "ebi_ebisearch_get_matching_domains",
        {"query": "p53"},
    )

    assert (complete, partial) == ("ok", "partial")
