"""Tests for the MCP server itself: startup, identity and the health check."""

import httpx2
import pytest
from mcp import Client

from ebisearch_mcp.config import Settings
from ebisearch_mcp.observability import VERSION
from ebisearch_mcp.server import SERVER_NAME, create_server

pytestmark = pytest.mark.anyio


async def test_health_endpoint_reports_status_version_and_environment() -> None:
    server = create_server(Settings(environment="test"))
    app = server.streamable_http_app(stateless_http=True, json_response=True)

    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "version": VERSION,
        "environment": "test",
    }


async def test_mcp_clients_can_connect() -> None:
    server = create_server(Settings())

    async with Client(server) as client:
        tools = await client.list_tools()

    assert server.name == SERVER_NAME
    assert tools.tools == []


def test_each_call_creates_an_independent_server() -> None:
    assert create_server(Settings()) is not create_server(Settings())
