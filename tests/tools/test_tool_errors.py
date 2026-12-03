"""Every failure says whose fault it was, machine-readably, so the benchmarks
never blame this server for EBI Search being down or slow."""

import logging
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from mcp import Client

from ebisearch_mcp import exceptions
from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.exceptions import EBISearchError, ServerBusyError
from ebisearch_mcp.server import create_server
from ebisearch_mcp.tools.errors import CAUSE_KEY, CODE_KEY, RETRY_AFTER_KEY, tool_error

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
        ("ebi_ebisearch_get_matching_domains", {"query": "brca1"}),
        ("ebi_ebisearch_get_entries_by_id", {"domain": "uniprot", "ids": ["P38398"]}),
    ],
)
async def test_ebi_search_being_down_is_tagged_as_its_fault(
    fake_ebi: FakeEBI, tool: str, arguments: dict[str, Any]
) -> None:
    # No domain list either, so global search cannot fall back to listing them.
    result = await call(fake_ebi(down, catalogue=False), tool, arguments)

    assert result.is_error is True
    assert result.meta[CAUSE_KEY] == "ebi_search"
    assert result.meta[CODE_KEY] == "ebi_search_unavailable"
    assert "try again in a moment" in result.content[0].text


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("ebi_ebisearch_get_matching_domains", {"query": " "}),
        ("ebi_ebisearch_get_entries_by_id", {"domain": "uniprotkb", "ids": ["P38398"]}),
        ("ebi_ebisearch_get_matching_entries", {"query": "", "domains": ["uniprot"]}),
    ],
)
async def test_an_invalid_request_is_tagged_as_the_requests_fault(
    fake_ebi: FakeEBI, tool: str, arguments: dict[str, Any]
) -> None:
    result = await call(fake_ebi(), tool, arguments)

    assert result.is_error is True
    assert result.meta[CAUSE_KEY] == "request"
    assert result.meta[CODE_KEY] == "invalid_request"


async def test_each_failed_domain_says_whose_fault_it_was(fake_ebi: FakeEBI) -> None:
    def uniprot_down(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.rstrip("/").endswith("uniprot"):
            return httpx2.Response(503)
        return httpx2.Response(200, json={"hitCount": 0, "entries": []})

    result = await call(
        fake_ebi(uniprot_down),
        "ebi_ebisearch_get_matching_entries",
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
    assert result.meta == {CAUSE_KEY: "busy", CODE_KEY: "server_busy"}
    assert details["cause"] == "busy"
    assert "Try again in a moment." in result.content[0].text


def test_every_kind_of_failure_has_its_own_stable_code() -> None:
    # The guidelines (§6) require a stable, machine-readable code on every
    # error. Clients may act on these codes, so renaming one is a breaking
    # change: this list makes any change deliberate.
    kinds = [
        value
        for value in vars(exceptions).values()
        if isinstance(value, type) and issubclass(value, EBISearchError)
    ]

    assert {kind.__name__: kind.code for kind in kinds} == {
        "EBISearchError": "server_error",
        "InvalidQueryError": "invalid_request",
        "InvalidArgumentsError": "invalid_arguments",
        "UnknownToolError": "unknown_tool",
        "EntriesNotFoundError": "not_found",
        "AllFailedError": "all_failed",
        "RateLimitedError": "rate_limited",
        "EBISearchRateLimitedError": "ebi_search_rate_limited",
        "EBISearchUnavailableError": "ebi_search_unavailable",
        "ServerBusyError": "server_busy",
        "EBISearchTimeoutError": "ebi_search_timeout",
        "UnexpectedResponseError": "unexpected_response",
        "ResponseTooLargeError": "response_too_large",
    }


@pytest.mark.parametrize(
    ("arguments", "field"),
    [
        (
            {"query": "gfp", "domains": ["uniprot"], "entries_per_domain": "lots"},
            "entries_per_domain",
        ),
        ({"domains": ["uniprot"]}, "query"),
    ],
)
async def test_wrong_input_gets_a_clear_error_with_a_code(
    fake_ebi: FakeEBI, arguments: dict[str, Any], field: str
) -> None:
    result = await call(fake_ebi(), "ebi_ebisearch_get_matching_entries", arguments)

    text = result.content[0].text
    assert result.is_error is True
    assert result.meta[CAUSE_KEY] == "request"
    assert result.meta[CODE_KEY] == "invalid_arguments"
    assert f"`{field}`" in text
    assert "Please adjust the request and try again." in text
    # Only what the caller needs: no library names or links.
    assert "pydantic" not in text
    assert "Arguments" not in text


async def test_an_unknown_tool_gets_an_error_with_a_code(fake_ebi: FakeEBI) -> None:
    result = await call(fake_ebi(), "ebisearch_no_such_tool", {})

    assert result.is_error is True
    assert result.meta[CAUSE_KEY] == "request"
    assert result.meta[CODE_KEY] == "unknown_tool"
    assert "ebi_ebisearch_get_matching_domains" in result.content[0].text


async def test_wrong_input_is_logged_without_the_search_text(
    fake_ebi: FakeEBI, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="ebisearch_mcp"):
        await call(
            fake_ebi(),
            "ebi_ebisearch_get_matching_entries",
            {"query": "Jane Example-Name", "domains": "europepmc"},
        )

    [record] = [r for r in caplog.records if r.getMessage() == "tool call"]
    assert record.arguments["query_length"] == 17
    assert "query" not in record.arguments


async def test_ebi_searchs_wait_hint_is_passed_on(fake_ebi: FakeEBI) -> None:
    # EBI Search said "too many requests, try again in 30 seconds" (guidelines §6).
    def too_many(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(429, headers={"Retry-After": "30"})

    result = await call(
        fake_ebi(too_many),
        "ebi_ebisearch_get_entries_by_id",
        {"domain": "uniprot", "ids": ["P1"]},
    )

    assert result.is_error is True
    assert result.meta[CODE_KEY] == "ebi_search_rate_limited"
    assert result.meta[CAUSE_KEY] == "ebi_search"
    assert result.meta[RETRY_AFTER_KEY] == 30
    assert result.content[0].text.endswith("Try again in 30 seconds.")
