"""Tests for the ebi_ebisearch_get_matching_domains tool, as an AI client sees it."""

import logging
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from mcp import Client

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.server import create_server
from ebisearch_mcp.tools.global_search import TOOL_NAME

pytestmark = pytest.mark.anyio

FakeEBI = Callable[..., EBISearchClient]


def answering(response: httpx2.Response) -> Callable[[httpx2.Request], Any]:
    return lambda request: response


async def test_tool_is_listed_as_read_only_with_typed_output(
    fake_ebi: FakeEBI,
) -> None:
    async with Client(create_server(Settings(), client=fake_ebi())) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}

    tool = tools[TOOL_NAME]
    assert tool.annotations.read_only_hint is True
    assert "not listed have no results" in tool.description
    assert tool.input_schema["required"] == ["query"]
    assert "domains" in tool.output_schema["properties"]


async def test_returns_domains_with_hits_and_their_names(fake_ebi: FakeEBI) -> None:
    async with Client(create_server(Settings(), client=fake_ebi())) as client:
        result = await client.call_tool(TOOL_NAME, {"query": "brca1"})

    assert result.is_error is False
    data = result.structured_content
    assert data["query"] == "brca1"
    assert data["domains_with_hits"] == len(data["domains"]) > 0
    assert set(data["domains"][0]) == {
        "id",
        "name",
        "description",
        "hit_count",
        "category",
    }
    assert data["unavailable_domains"] == []


async def test_reports_domains_ebi_could_not_count(
    fake_ebi: FakeEBI, p53_partial_response: Any
) -> None:
    client = fake_ebi(answering(httpx2.Response(200, json=p53_partial_response)))

    async with Client(create_server(Settings(), client=client)) as mcp_client:
        result = await mcp_client.call_tool(TOOL_NAME, {"query": "p53"})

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
    fake_ebi: FakeEBI, query: str, response: httpx2.Response, message: str
) -> None:
    client = fake_ebi(answering(response))

    async with Client(create_server(Settings(), client=client)) as mcp_client:
        result = await mcp_client.call_tool(TOOL_NAME, {"query": query})

    assert result.is_error is True
    assert message in result.content[0].text


async def test_the_ai_gets_every_domain_when_ebi_cannot_count(
    fake_ebi: FakeEBI, caplog: pytest.LogCaptureFixture
) -> None:
    client = fake_ebi(answering(httpx2.Response(503)))
    await client.catalogue()

    with caplog.at_level(logging.INFO, logger="ebisearch_mcp"):
        async with Client(create_server(Settings(), client=client)) as mcp_client:
            result = await mcp_client.call_tool(TOOL_NAME, {"query": "brca1"})

    data = result.structured_content
    assert result.is_error is False
    assert data["counts_available"] is False
    assert data["total_hits"] is None
    assert list(data).index("notes") < list(data).index("unavailable_domains")
    assert len(data["unavailable_domains"]) > 100
    assert "description" in data["unavailable_domains"][0]
    [record] = [r for r in caplog.records if r.getMessage() == "tool call"]
    assert record.counts_available is False


async def test_every_call_is_logged(
    fake_ebi: FakeEBI, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="ebisearch_mcp"):
        async with Client(create_server(Settings(), client=fake_ebi())) as client:
            await client.call_tool(TOOL_NAME, {"query": "brca1"})

    [record] = [r for r in caplog.records if r.getMessage() == "tool call"]
    assert record.tool == TOOL_NAME
    assert record.arguments == {"query_length": 5, "query_fields": []}
    assert record.outcome == "success"
    assert record.domains_with_hits > 0
