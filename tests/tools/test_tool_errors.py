"""Every failure says whose fault it was, machine-readably, so the benchmarks
never blame this server for EBI Search being down or slow."""

from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from mcp import Client

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.exceptions import ServerBusyError
from ebisearch_mcp.server import create_server
from ebisearch_mcp.tools.errors import CAUSE_KEY, tool_error

pytestmark = pytest.mark.anyio

FakeEBI = Callable[..., EBISearchClient]


async def call(client: EBISearchClient, tool: str, arguments: dict[str, Any]) -> Any:
    async with Client(create_server(Settings(), client=client)) as mcp_client:
        return await mcp_client.call_tool(tool, arguments)


def down(request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(503)


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("ebisearch_global_search", {"query": "brca1"}),
        ("ebisearch_get_entries", {"domain": "uniprot", "ids": ["P38398"]}),
    ],
)
async def test_ebi_search_being_down_is_tagged_as_its_fault(
    fake_ebi: FakeEBI, tool: str, arguments: dict[str, Any]
) -> None:
    # No domain list either, so global search cannot fall back to listing them.
    result = await call(fake_ebi(down, catalogue=False), tool, arguments)

    assert result.is_error is True
    assert result.meta[CAUSE_KEY] == "ebi_search"
    assert "try again in a moment" in result.content[0].text


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("ebisearch_global_search", {"query": " "}),
        ("ebisearch_get_entries", {"domain": "uniprotkb", "ids": ["P38398"]}),
        ("ebisearch_multi_search", {"query": "", "domains": ["uniprot"]}),
    ],
)
async def test_an_invalid_request_is_tagged_as_the_requests_fault(
    fake_ebi: FakeEBI, tool: str, arguments: dict[str, Any]
) -> None:
    result = await call(fake_ebi(), tool, arguments)

    assert result.is_error is True
    assert result.meta[CAUSE_KEY] == "request"


async def test_each_failed_domain_says_whose_fault_it_was(fake_ebi: FakeEBI) -> None:
    def uniprot_down(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.rstrip("/").endswith("uniprot"):
            return httpx2.Response(503)
        return httpx2.Response(200, json={"hitCount": 0, "entries": []})

    result = await call(
        fake_ebi(uniprot_down),
        "ebisearch_multi_search",
        {"query": "brca1", "domains": ["uniprot", "pdbe", "not_a_domain"]},
    )

    causes = {f["domain"]: f["cause"] for f in result.structured_content["failures"]}
    assert causes == {"uniprot": "ebi_search", "not_a_domain": "request"}


def test_the_server_answers_well_within_30_seconds() -> None:
    # Calls through www.ebi.ac.uk that took about 30 seconds got no reply in
    # the Nov 2026 runs; answering sooner keeps the server's cause visible.
    settings = Settings()

    assert settings.tool_time_limit_seconds < 30
    assert settings.global_search_timeout_seconds <= settings.tool_time_limit_seconds


def test_a_busy_answer_is_tagged_as_busy_not_as_ebi_searchs_fault() -> None:
    # The server turned the request away to protect EBI Search: the load test
    # counts this separately, never as EBI Search failing.
    details: dict[str, Any] = {}
    result = tool_error(ServerBusyError("Too many requests are waiting."), details)
    assert result.is_error
    assert result.meta == {CAUSE_KEY: "busy"}
    assert details["cause"] == "busy"
    assert "Try again in a moment." in result.content[0].text
