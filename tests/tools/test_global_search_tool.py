"""Tests for the ebisearch_global_search tool, as an AI client sees it."""

import logging
from typing import Any

import httpx2
import pytest
from mcp import Client

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.server import create_server
from ebisearch_mcp.tools.global_search import TOOL_NAME

pytestmark = pytest.mark.anyio


def server_with_fake_ebi(response: httpx2.Response) -> Any:
    """A server whose EBI Search client always gets `response`."""
    settings = Settings()
    http = httpx2.AsyncClient(
        base_url=str(settings.ebisearch_base_url),
        transport=httpx2.MockTransport(lambda request: response),
    )
    return create_server(settings, client=EBISearchClient(settings, http=http))


async def test_tool_is_listed_as_read_only_with_typed_output(
    brca1_response: Any,
) -> None:
    server = server_with_fake_ebi(httpx2.Response(200, json=brca1_response))

    async with Client(server) as client:
        [tool] = (await client.list_tools()).tools

    assert tool.name == TOOL_NAME
    assert tool.annotations.read_only_hint is True
    assert "not listed have no results" in tool.description
    assert tool.input_schema["required"] == ["query"]
    assert "domains" in tool.output_schema["properties"]


async def test_returns_databases_with_hits(brca1_response: Any) -> None:
    server = server_with_fake_ebi(httpx2.Response(200, json=brca1_response))

    async with Client(server) as client:
        result = await client.call_tool(TOOL_NAME, {"query": "brca1"})

    assert result.is_error is False
    data = result.structured_content
    assert data["query"] == "brca1"
    assert data["domains_with_hits"] == len(data["domains"]) > 0
    assert set(data["domains"][0]) == {"id", "hit_count", "category"}
    assert data["unavailable_domains"] == []


async def test_reports_databases_ebi_could_not_count(
    p53_partial_response: Any,
) -> None:
    server = server_with_fake_ebi(httpx2.Response(200, json=p53_partial_response))

    async with Client(server) as client:
        result = await client.call_tool(TOOL_NAME, {"query": "p53"})

    data = result.structured_content
    assert data["total_hits"] > 0
    assert {d["id"] for d in data["unavailable_domains"]} >= {"interpro7_family"}


@pytest.mark.parametrize(
    ("query", "response", "message"),
    [
        ("", httpx2.Response(200), "search text is empty"),
        ("brca1", httpx2.Response(503), "try again in a moment"),
        ("brca1", httpx2.Response(200, text="not json"), "server side"),
    ],
)
async def test_problems_are_explained_to_the_ai(
    query: str, response: httpx2.Response, message: str
) -> None:
    server = server_with_fake_ebi(response)

    async with Client(server) as client:
        result = await client.call_tool(TOOL_NAME, {"query": query})

    assert result.is_error is True
    assert message in result.content[0].text


async def test_every_call_is_logged(
    brca1_response: Any, caplog: pytest.LogCaptureFixture
) -> None:
    server = server_with_fake_ebi(httpx2.Response(200, json=brca1_response))

    with caplog.at_level(logging.INFO, logger="ebisearch_mcp"):
        async with Client(server) as client:
            await client.call_tool(TOOL_NAME, {"query": "brca1"})

    [record] = [r for r in caplog.records if r.getMessage() == "tool call"]
    assert record.tool == TOOL_NAME
    assert record.arguments == {"query": "brca1"}
    assert record.outcome == "success"
    assert record.domains_with_hits > 0
