"""Tests for the MCP server itself: startup, identity, health check and HTTP app."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx2
import pytest
from mcp import Client
from starlette.types import Message

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.observability import VERSION
from ebisearch_mcp.server import (
    SERVER_NAME,
    browser_page,
    create_http_app,
    create_server,
    wants_web_page,
)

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
        response = await http.get("/mcp/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "version": VERSION,
        "environment": "test",
        "your_address": "127.0.0.1",
    }


async def test_health_shows_the_address_the_ingress_forwards(fake_ebi: FakeEBI) -> None:
    # Behind the ingress, the caller's real address is in X-Real-IP.
    async with http_client(Settings(), "localhost:8000", fake_ebi) as http:
        response = await http.get("/mcp/health", headers={"X-Real-IP": "192.0.2.7"})

    assert response.json()["your_address"] == "192.0.2.7"


def tool_call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """A tools/call request, as an MCP client sends it on the 2026 protocol."""
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": name,
            "arguments": arguments,
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {},
            },
        },
    }


async def call_from(
    http: httpx2.AsyncClient,
    address: str,
    name: str = "ebi_ebisearch_get_entries_by_id",
) -> dict[str, Any]:
    arguments = {"domain": "uniprot", "ids": ["P38398"]}
    headers = {
        **MCP_HEADERS,
        "MCP-Protocol-Version": "2026-07-28",
        "Mcp-Method": "tools/call",
        "Mcp-Name": name,
        "X-Real-IP": address,
    }
    response = await http.post("/mcp", json=tool_call(name, arguments), headers=headers)
    return response.json()["result"]


async def test_a_caller_over_the_limit_is_told_to_wait(fake_ebi: FakeEBI) -> None:
    settings = Settings(rate_limit_per_minute=2)
    async with http_client(settings, "localhost:8000", fake_ebi) as http:
        first = await call_from(http, "192.0.2.7")
        second = await call_from(http, "192.0.2.7")
        third = await call_from(http, "192.0.2.7")
        other_caller = await call_from(http, "198.51.100.1")

    assert not first["isError"] and not second["isError"]
    assert third["isError"] is True
    assert third["_meta"]["ebisearch-mcp/code"] == "rate_limited"
    assert 1 <= third["_meta"]["ebisearch-mcp/retry_after_seconds"] <= 60
    assert "at most 2 tool calls a minute" in third["content"][0]["text"]
    assert "Try again in" in third["content"][0]["text"]
    # Each caller has its own limit.
    assert not other_caller["isError"]


async def test_exempt_addresses_are_never_limited(fake_ebi: FakeEBI) -> None:
    settings = Settings(rate_limit_per_minute=1, rate_limit_exempt=["10.42.0.0/16"])
    async with http_client(settings, "localhost:8000", fake_ebi) as http:
        results = [await call_from(http, "10.42.28.188") for _ in range(3)]

    assert not any(result["isError"] for result in results)


# What Chrome, Firefox and Safari send when a person opens an address.
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"


async def test_browsers_get_a_page_about_the_server(fake_ebi: FakeEBI) -> None:
    settings = Settings(mcp_path="/ebisearch/mcp")

    async with http_client(settings, "www.ebi.ac.uk", fake_ebi) as http:
        response = await http.get("/ebisearch/mcp", headers={"Accept": BROWSER_ACCEPT})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "EBI Search MCP server" in response.text
    # The address to connect to: https, although the request arrived as http.
    assert "<pre>https://www.ebi.ac.uk/ebisearch/mcp</pre>" in response.text


async def test_ai_apps_still_reach_the_mcp_server_at_the_same_address(
    fake_ebi: FakeEBI,
) -> None:
    async with http_client(Settings(), "localhost:8000", fake_ebi) as http:
        response = await http.post("/mcp", json=PING, headers=MCP_HEADERS)

    assert response.status_code == 200
    assert response.json()["result"] == {}


def test_only_browsers_get_the_page() -> None:
    assert wants_web_page(BROWSER_ACCEPT)
    assert not wants_web_page(MCP_HEADERS["Accept"])
    assert not wants_web_page("text/event-stream")
    assert not wants_web_page("")


def test_the_page_links_to_the_code_and_the_dashboard() -> None:
    page = browser_page("https://www.ebi.ac.uk/ebisearch/mcp")

    assert 'href="https://github.com/ebi-wp/ebisearch-mcp"' in page
    assert 'href="https://www.ebi.ac.uk/ebisearch/mcp/benchmarks/dashboard/"' in page


def test_the_page_cannot_be_used_to_inject_html() -> None:
    # The address comes from the request's Host header, which anyone can set.
    page = browser_page("https://<script>alert(1)</script>/mcp")

    assert "<script>" not in page
    assert "&lt;script&gt;" in page


async def test_mcp_path_moves_health_and_mcp_endpoints(fake_ebi: FakeEBI) -> None:
    settings = Settings(mcp_path="/ebisearch/mcp")

    async with http_client(settings, "localhost:8000", fake_ebi) as http:
        health = await http.get("/ebisearch/mcp/health")
        old_health = await http.get("/mcp/health")
        mcp = await http.post("/ebisearch/mcp", json=PING, headers=MCP_HEADERS)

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
    assert "Choose domains from ebi_ebisearch_get_matching_domains" in instructions


async def test_tools_returning_entries_ask_for_citations(fake_ebi: FakeEBI) -> None:
    # Some apps never show the AI the server's instructions (Karenina does
    # not), so the tools that return entries repeat the request to cite them.
    async with Client(create_server(Settings(), client=fake_ebi())) as client:
        tools = await client.list_tools()

    descriptions = {tool.name: tool.description or "" for tool in tools.tools}
    for name in [
        "ebi_ebisearch_get_matching_entries",
        "ebi_ebisearch_get_entries_by_id",
        "ebi_ebisearch_get_cross_references",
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
        "ebi_ebisearch_get_matching_domains",
        "ebi_ebisearch_get_matching_entries",
        "ebi_ebisearch_get_entries_by_id",
        "ebi_ebisearch_get_cross_references",
        "ebi_ebisearch_get_instructions",
    ]


async def test_the_server_only_says_it_offers_tools(fake_ebi: FakeEBI) -> None:
    # The guidelines (§8.1) require accurate capabilities. The MCP library
    # switches on prompts, resources and change notifications for every
    # server; this server has none of them, and its tools never change.
    discover = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "server/discover",
        "params": {
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {},
            }
        },
    }
    headers = {
        **MCP_HEADERS,
        "MCP-Protocol-Version": "2026-07-28",
        "Mcp-Method": "server/discover",
    }
    async with http_client(Settings(), "localhost:8000", fake_ebi) as http:
        response = await http.post("/mcp", json=discover, headers=headers)

    assert response.json()["result"]["capabilities"] == {
        "tools": {"listChanged": False}
    }


def test_each_call_creates_an_independent_server() -> None:
    assert create_server(Settings()) is not create_server(Settings())


async def test_work_stops_when_the_caller_hangs_up(fake_ebi: FakeEBI) -> None:
    # Two domains, one request at a time: the second waits for the first.
    asked: list[str] = []
    first_asked = asyncio.Event()

    async def slow(request: httpx2.Request) -> httpx2.Response:
        asked.append(request.url.path)
        first_asked.set()
        await asyncio.sleep(5)
        return httpx2.Response(200, json={"hitCount": 0, "entries": []})

    settings = Settings(max_concurrent_requests=1)
    app = create_http_app(settings, client=fake_ebi(slow, max_concurrent_requests=1))
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "ebi_ebisearch_get_matching_entries",
            "arguments": {"query": "brca1", "domains": ["uniprot", "pdbe"]},
        },
    }
    to_read = [{"type": "http.request", "body": json.dumps(call).encode()}]
    hung_up = asyncio.Event()
    answer: list[Message] = []

    async def receive() -> Message:
        if to_read:
            return to_read.pop(0)
        await hung_up.wait()
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        answer.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/mcp",
        "raw_path": b"/mcp",
        "root_path": "",
        "query_string": b"",
        "headers": [
            (b"host", b"localhost:8000"),
            *((k.lower().encode(), v.encode()) for k, v in MCP_HEADERS.items()),
        ],
        "client": ("127.0.0.1", 50000),
        "server": ("localhost", 8000),
    }

    async with app.router.lifespan_context(app):
        request = asyncio.ensure_future(app(scope, receive, send))
        await asyncio.wait_for(first_asked.wait(), timeout=1)
        hung_up.set()
        # The request ends at once, instead of after the 5-second search.
        await asyncio.wait_for(request, timeout=1)
        await asyncio.sleep(0.1)

    # The second domain was never asked, and nobody was left to answer.
    assert len(asked) == 1
    assert answer == []
