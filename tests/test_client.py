"""Tests for EBISearchClient, with a fake EBI Search (no network)."""

import asyncio
import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.exceptions import (
    EBISearchTimeoutError,
    EBISearchUnavailableError,
    InvalidQueryError,
    UnexpectedResponseError,
)

pytestmark = pytest.mark.anyio

Handler = Callable[[httpx2.Request], Any]


def make_client(handler: Handler, **settings: Any) -> EBISearchClient:
    """A client whose requests go to `handler` instead of the real EBI Search."""
    config = Settings(**settings)
    http = httpx2.AsyncClient(
        base_url=str(config.ebisearch_base_url),
        transport=httpx2.MockTransport(handler),
    )
    return EBISearchClient(config, http=http)


async def test_sends_the_query_and_returns_the_result(brca1_response: Any) -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, json=brca1_response)

    async with make_client(handler) as client:
        result = await client.global_search("  brca1 ")

    assert result.query == "brca1"
    assert result.domains_with_hits > 0
    [request] = requests
    assert request.url.path == "/ebisearch/ws/rest/"
    assert request.url.params["query"] == "brca1"
    assert request.url.params["format"] == "json"


def test_identifies_itself_to_ebi_search() -> None:
    client = EBISearchClient(Settings())
    assert client._http.headers["User-Agent"].startswith("ebisearch-mcp/")


@pytest.mark.parametrize("query", ["", "   "])
async def test_empty_search_is_rejected_without_calling_ebi(query: str) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError("EBI Search must not be called")

    async with make_client(handler) as client:
        with pytest.raises(InvalidQueryError, match="empty"):
            await client.global_search(query)


async def test_too_long_search_is_rejected() -> None:
    async with make_client(lambda request: httpx2.Response(200)) as client:
        with pytest.raises(InvalidQueryError, match="too long"):
            await client.global_search("x" * 501)


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx2.Response(400), InvalidQueryError),
        (httpx2.Response(503), EBISearchUnavailableError),
        (httpx2.Response(404), UnexpectedResponseError),
        (httpx2.Response(200, text="<html>not json</html>"), UnexpectedResponseError),
        (httpx2.Response(200, json={"unexpected": True}), UnexpectedResponseError),
    ],
)
async def test_bad_answers_become_named_errors(
    response: httpx2.Response, error: type[Exception]
) -> None:
    async with make_client(lambda request: response) as client:
        with pytest.raises(error):
            await client.global_search("brca1")


async def test_timeouts_and_network_failures_become_named_errors() -> None:
    def timeout(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("too slow", request=request)

    def unreachable(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no route", request=request)

    async with make_client(timeout) as client:
        with pytest.raises(EBISearchTimeoutError):
            await client.global_search("brca1")
    async with make_client(unreachable) as client:
        with pytest.raises(EBISearchUnavailableError):
            await client.global_search("brca1")


async def test_oversized_answers_are_refused(brca1_response: Any) -> None:
    body = json.dumps(brca1_response).encode()

    async with make_client(
        lambda request: httpx2.Response(200, content=body),
        max_response_bytes=len(body) - 1,
    ) as client:
        with pytest.raises(UnexpectedResponseError, match="limit"):
            await client.global_search("brca1")


async def test_repeated_searches_use_the_cache(brca1_response: Any) -> None:
    calls = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(200, json=brca1_response)

    async with make_client(handler) as client:
        first = await client.global_search("brca1")
        second = await client.global_search("brca1")

    assert calls == 1
    assert second == first


async def test_cache_can_be_turned_off(brca1_response: Any) -> None:
    calls = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(200, json=brca1_response)

    async with make_client(handler, cache_ttl_seconds=0) as client:
        await client.global_search("brca1")
        await client.global_search("brca1")

    assert calls == 2


async def test_incomplete_answers_are_not_cached(p53_partial_response: Any) -> None:
    calls = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(200, json=p53_partial_response)

    async with make_client(handler) as client:
        await client.global_search("p53")
        await client.global_search("p53")

    assert calls == 2


async def test_simultaneous_requests_are_limited(brca1_response: Any) -> None:
    in_flight = 0
    most_at_once = 0

    async def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal in_flight, most_at_once
        in_flight += 1
        most_at_once = max(most_at_once, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return httpx2.Response(200, json=brca1_response)

    async with make_client(handler, max_concurrent_requests=2) as client:
        await asyncio.gather(*(client.global_search(f"query {n}") for n in range(6)))

    assert most_at_once == 2
