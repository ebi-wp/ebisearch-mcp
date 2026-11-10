"""Tests for the MCP server itself: startup, identity, health check and HTTP app."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import httpx2
import pytest
from mcp import Client

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.observability import VERSION
from ebisearch_mcp.server import SERVER_NAME, create_http_app, create_server

pytestmark = pytest.mark.anyio

FakeEBI = Callable[..., EBISearchClient]

# The headers every MCP client sends with a request.
MCP_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}
PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}


@asynccontextmanager
async def http_client(
    settings: Settings, host: str, fake_ebi: FakeEBI
) -> AsyncIterator[httpx2.AsyncClient]:
    """Serve the real HTTP app in memory, with a fake EBI Search behind it, and
    yield a client talking to it."""
    app = create_http_app(settings, client=fake_ebi())
    async with app.router.lifespan_context(app):
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(
            transport=transport, base_url=f"http://{host}"
        ) as client:
            yield client


async def test_health_endpoint_reports_status_version_and_environment(
    fake_ebi: FakeEBI,
) -> None:
    async with http_client(Settings(environment="test"), "test", fake_ebi) as http:
        response = await http.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "version": VERSION,
        "environment": "test",
    }


async def test_path_prefix_moves_health_and_mcp_endpoints(fake_ebi: FakeEBI) -> None:
    settings = Settings(path_prefix="/ebisearch-mcp")

    async with http_client(settings, "localhost:8000", fake_ebi) as http:
        health = await http.get("/ebisearch-mcp/health")
        old_health = await http.get("/health")
        mcp = await http.post("/ebisearch-mcp/mcp", json=PING, headers=MCP_HEADERS)

    assert health.status_code == 200
    assert old_health.status_code == 404
    assert mcp.status_code == 200


async def test_requests_for_unknown_hosts_are_rejected(fake_ebi: FakeEBI) -> None:
    settings = Settings(allowed_hosts=["www.ebi.ac.uk"])

    async with http_client(settings, "evil.example.com", fake_ebi) as http:
        response = await http.post("/mcp", json=PING, headers=MCP_HEADERS)

    assert response.status_code == 421


async def test_requests_for_allowed_hosts_are_accepted(fake_ebi: FakeEBI) -> None:
    settings = Settings(allowed_hosts=["www.ebi.ac.uk"])

    async with http_client(settings, "www.ebi.ac.uk", fake_ebi) as http:
        response = await http.post("/mcp", json=PING, headers=MCP_HEADERS)

    assert response.status_code == 200


def test_instructions_ask_for_answers_grounded_in_tool_results() -> None:
    instructions = create_server(Settings()).instructions or ""

    assert "only from these tools' results" in instructions
    assert "cite the domain and entry IDs" in instructions
    assert "Choose domains from ebisearch_global_search" in instructions


async def test_tools_returning_entries_ask_for_citations(fake_ebi: FakeEBI) -> None:
    # Some apps never show the AI the server's instructions (Karenina does
    # not), so the tools that return entries repeat the request to cite them.
    async with Client(create_server(Settings(), client=fake_ebi())) as client:
        tools = await client.list_tools()

    descriptions = {tool.name: tool.description or "" for tool in tools.tools}
    for name in [
        "ebisearch_multi_search",
        "ebisearch_get_entries",
        "ebisearch_get_cross_references",
    ]:
        assert "name the domain and entry IDs used" in descriptions[name], name


async def test_every_tool_says_where_its_answer_came_from(fake_ebi: FakeEBI) -> None:
    async with Client(create_server(Settings(), client=fake_ebi())) as client:
        tools = await client.list_tools()

    for tool in tools.tools:
        assert tool.output_schema is not None, tool.name
        assert "source" in tool.output_schema["properties"], tool.name


async def test_mcp_clients_can_connect(fake_ebi: FakeEBI) -> None:
    server = create_server(Settings(), client=fake_ebi())

    async with Client(server) as client:
        tools = await client.list_tools()

    assert server.name == SERVER_NAME
    assert [tool.name for tool in tools.tools] == [
        "ebisearch_global_search",
        "ebisearch_multi_search",
        "ebisearch_get_entries",
        "ebisearch_get_cross_references",
    ]


def test_each_call_creates_an_independent_server() -> None:
    assert create_server(Settings()) is not create_server(Settings())
