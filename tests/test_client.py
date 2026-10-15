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

FakeEBI = Callable[..., EBISearchClient]


class Recorder:
    """Answers searches with a fixed response and remembers each request."""

    def __init__(self, response: httpx2.Response) -> None:
        self.response = response
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.response


# ---------- Global search ----------


async def test_sends_the_query_and_returns_the_result(
    fake_ebi: FakeEBI, brca1_response: Any
) -> None:
    recorder = Recorder(httpx2.Response(200, json=brca1_response))

    async with fake_ebi(recorder) as client:
        result = await client.global_search("  brca1 ")

    assert result.query == "brca1"
    assert result.domains_with_hits > 0
    [request] = recorder.requests
    assert request.url.path == "/ebisearch/ws/rest/"
    assert request.url.params["query"] == "brca1"
    assert request.url.params["format"] == "json"


async def test_global_search_includes_domain_names(fake_ebi: FakeEBI) -> None:
    async with fake_ebi() as client:
        result = await client.global_search("brca1")

    uniprot = next(d for d in result.domains if d.id == "uniprot")
    assert uniprot.name == "UniProtKB"
    assert uniprot.category == "Protein sequences"


async def test_global_search_still_works_without_the_catalogue(
    fake_ebi: FakeEBI,
) -> None:
    async with fake_ebi(catalogue=False) as client:
        result = await client.global_search("brca1")

    assert result.domains_with_hits > 0
    assert all(domain.name is None for domain in result.domains)


def test_identifies_itself_to_ebi_search() -> None:
    client = EBISearchClient(Settings())
    assert client._http.headers["User-Agent"].startswith("ebisearch-mcp/")


@pytest.mark.parametrize("query", ["", "   "])
async def test_empty_search_is_rejected_without_calling_ebi(
    fake_ebi: FakeEBI, query: str
) -> None:
    recorder = Recorder(httpx2.Response(200))

    async with fake_ebi(recorder) as client:
        with pytest.raises(InvalidQueryError, match="empty"):
            await client.global_search(query)

    assert recorder.requests == []


async def test_too_long_search_is_rejected(fake_ebi: FakeEBI) -> None:
    async with fake_ebi() as client:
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
    fake_ebi: FakeEBI, response: httpx2.Response, error: type[Exception]
) -> None:
    async with fake_ebi(Recorder(response)) as client:
        with pytest.raises(error):
            await client.global_search("brca1")


async def test_ebi_search_explanations_are_passed_on(fake_ebi: FakeEBI) -> None:
    explanation = {"diagnostics": {"message": "Invalid query syntax"}}

    async with fake_ebi(Recorder(httpx2.Response(400, json=explanation))) as client:
        with pytest.raises(InvalidQueryError, match="Invalid query syntax"):
            await client.global_search("brca1 AND (")


async def test_timeouts_and_network_failures_become_named_errors(
    fake_ebi: FakeEBI,
) -> None:
    def timeout(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("too slow", request=request)

    def unreachable(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no route", request=request)

    async with fake_ebi(timeout) as client:
        with pytest.raises(EBISearchTimeoutError):
            await client.global_search("brca1")
    async with fake_ebi(unreachable) as client:
        with pytest.raises(EBISearchUnavailableError):
            await client.global_search("brca1")


async def test_oversized_answers_are_refused(
    fake_ebi: FakeEBI, brca1_response: Any
) -> None:
    body = json.dumps(brca1_response).encode()

    async with fake_ebi(
        Recorder(httpx2.Response(200, content=body)),
        max_response_bytes=len(body) - 1,
    ) as client:
        with pytest.raises(UnexpectedResponseError, match="limit"):
            await client.global_search("brca1")


async def test_repeated_searches_use_the_cache(
    fake_ebi: FakeEBI, brca1_response: Any
) -> None:
    recorder = Recorder(httpx2.Response(200, json=brca1_response))

    async with fake_ebi(recorder) as client:
        first = await client.global_search("brca1")
        second = await client.global_search("brca1")

    assert len(recorder.requests) == 1
    assert second == first


async def test_cache_can_be_turned_off(fake_ebi: FakeEBI, brca1_response: Any) -> None:
    recorder = Recorder(httpx2.Response(200, json=brca1_response))

    async with fake_ebi(recorder, cache_ttl_seconds=0) as client:
        await client.global_search("brca1")
        await client.global_search("brca1")

    assert len(recorder.requests) == 2


async def test_incomplete_answers_are_not_cached(
    fake_ebi: FakeEBI, p53_partial_response: Any
) -> None:
    recorder = Recorder(httpx2.Response(200, json=p53_partial_response))

    async with fake_ebi(recorder) as client:
        await client.global_search("p53")
        await client.global_search("p53")

    assert len(recorder.requests) == 2


async def test_simultaneous_requests_are_limited(
    fake_ebi: FakeEBI, brca1_response: Any
) -> None:
    in_flight = 0
    most_at_once = 0

    async def slow(request: httpx2.Request) -> httpx2.Response:
        nonlocal in_flight, most_at_once
        in_flight += 1
        most_at_once = max(most_at_once, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return httpx2.Response(200, json=brca1_response)

    async with fake_ebi(slow, max_concurrent_requests=2) as client:
        await client.catalogue()
        await asyncio.gather(*(client.global_search(f"query {n}") for n in range(6)))

    assert most_at_once == 2


# ---------- Domain catalogue ----------


async def test_catalogue_is_loaded_once_and_reused(fake_ebi: FakeEBI) -> None:
    async with fake_ebi() as client:
        first = await client.catalogue()
        second = await client.catalogue()

    assert first is not None
    assert second is first


async def test_unavailable_catalogue_is_not_retried_immediately(
    catalogue_response: Any,
) -> None:
    catalogue_requests = 0

    def answer(request: httpx2.Request) -> httpx2.Response:
        nonlocal catalogue_requests
        catalogue_requests += 1
        return httpx2.Response(503)

    settings = Settings()
    http = httpx2.AsyncClient(
        base_url=str(settings.ebisearch_base_url),
        transport=httpx2.MockTransport(answer),
    )
    async with EBISearchClient(settings, http=http) as client:
        assert await client.catalogue() is None
        assert await client.catalogue() is None

    assert catalogue_requests == 1


async def test_catalogue_gets_its_own_size_limit(fake_ebi: FakeEBI) -> None:
    # The catalogue (about 500 KB here) is far over the search answer limit, but
    # within its own; it is refused only when its own limit is too small.
    async with fake_ebi(max_response_bytes=1000) as client:
        assert await client.catalogue() is not None
    async with fake_ebi(catalogue_max_bytes=1000) as client:
        assert await client.catalogue() is None


# ---------- Multi-search ----------


async def test_searches_each_domain_and_keeps_the_requested_order(
    fake_ebi: FakeEBI,
) -> None:
    async with fake_ebi() as client:
        result = await client.multi_search("brca1", ["hgnc", "uniprot", "pdbe"])

    assert [r.domain for r in result.results] == ["hgnc", "uniprot", "pdbe"]
    assert result.results[1].domain_name == "UniProtKB"
    assert result.results[1].records[0].id == "P38398"
    assert result.failures == []
    assert result.records_per_domain == 10


async def test_asks_each_domain_for_its_own_fields_by_relevance(
    fake_ebi: FakeEBI, domain_responses: dict[str, Any]
) -> None:
    requests: list[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        domain = request.url.path.rsplit("/", 1)[-1]
        return httpx2.Response(200, json=domain_responses[domain])

    async with fake_ebi(answer) as client:
        await client.multi_search("brca1", ["uniprot", "europepmc"], start=10)

    params = {r.url.path.rsplit("/", 1)[-1]: r.url.params for r in requests}
    assert "descRecName" in params["uniprot"]["fields"].split(",")
    assert "pmcid" in params["europepmc"]["fields"].split(",")
    assert params["uniprot"]["sort"] == "_relevance"
    assert params["europepmc"]["sort"] == "_relevance"
    assert params["europepmc"]["start"] == "10"
    assert params["europepmc"]["size"] == "10"


async def test_unknown_names_and_groups_are_explained_and_others_still_searched(
    fake_ebi: FakeEBI,
) -> None:
    async with fake_ebi() as client:
        result = await client.multi_search("brca1", ["uniprotkb", "uniref", "pdbe"])

    assert [r.domain for r in result.results] == ["pdbe"]
    reasons = {f.domain: f.reason for f in result.failures}
    assert "Did you mean" in reasons["uniprotkb"]
    assert "uniprot" in reasons["uniprotkb"]
    assert "uniref100, uniref90, uniref50" in reasons["uniref"]


async def test_one_failing_domain_does_not_fail_the_others(
    fake_ebi: FakeEBI, domain_responses: dict[str, Any]
) -> None:
    def answer(request: httpx2.Request) -> httpx2.Response:
        domain = request.url.path.rsplit("/", 1)[-1]
        if domain == "pdbe":
            return httpx2.Response(503)
        return httpx2.Response(200, json=domain_responses[domain])

    async with fake_ebi(answer) as client:
        result = await client.multi_search("brca1", ["uniprot", "pdbe"])

    assert [r.domain for r in result.results] == ["uniprot"]
    [failure] = result.failures
    assert failure.domain == "pdbe"
    assert "server error" in failure.reason


async def test_without_the_catalogue_every_name_is_tried(fake_ebi: FakeEBI) -> None:
    async with fake_ebi(catalogue=False) as client:
        result = await client.multi_search("brca1", ["uniprot", "made-up"])

    assert [r.domain for r in result.results] == ["uniprot", "made-up"]
    assert result.results[0].domain_name is None


async def test_without_the_catalogue_common_fields_are_requested(
    fake_ebi: FakeEBI, domain_responses: dict[str, Any]
) -> None:
    requests: list[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, json=domain_responses["pdbe"])

    async with fake_ebi(answer, catalogue=False) as client:
        result = await client.multi_search("brca1", ["pdbe"])

    domain_request = next(r for r in requests if r.url.path.endswith("/pdbe"))
    assert domain_request.url.params["fields"] == "name,description"
    assert result.results[0].records[0].fields["name"]


@pytest.mark.parametrize(
    ("domains", "options", "message"),
    [
        ([], {}, "at least one domain"),
        ([" "], {}, "at least one domain"),
        ([f"db{n}" for n in range(11)], {}, "at most 10"),
        (["uniprot"], {"records_per_domain": 51}, "between 1 and 50"),
        (["uniprot"], {"records_per_domain": 0}, "between 1 and 50"),
        (["uniprot"], {"start": -1}, "start must be"),
        (["uniprot"], {"start": 99_995}, "start must be"),
    ],
)
async def test_invalid_requests_are_rejected_without_calling_ebi(
    fake_ebi: FakeEBI, domains: list[str], options: dict[str, Any], message: str
) -> None:
    recorder = Recorder(httpx2.Response(200))

    async with fake_ebi(recorder) as client:
        with pytest.raises(InvalidQueryError, match=message):
            await client.multi_search("brca1", domains, **options)

    assert recorder.requests == []


async def test_duplicate_domains_are_searched_once(fake_ebi: FakeEBI) -> None:
    async with fake_ebi() as client:
        result = await client.multi_search("brca1", ["hgnc", "hgnc", " hgnc "])

    assert [r.domain for r in result.results] == ["hgnc"]


async def test_total_records_per_call_are_capped(fake_ebi: FakeEBI) -> None:
    async with fake_ebi(multi_search_max_total_records=30) as client:
        result = await client.multi_search(
            "brca1", ["uniprot", "hgnc", "pdbe", "europepmc"], records_per_domain=20
        )

    assert result.records_per_domain == 7
    assert "reduced to 7" in result.notes[0]


async def test_domain_searches_are_cached(
    fake_ebi: FakeEBI, domain_responses: dict[str, Any]
) -> None:
    requests: list[str] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        domain = request.url.path.rsplit("/", 1)[-1]
        requests.append(domain)
        return httpx2.Response(200, json=domain_responses[domain])

    async with fake_ebi(answer) as client:
        await client.multi_search("brca1", ["uniprot", "hgnc"])
        await client.multi_search("brca1", ["uniprot"])
        await client.multi_search("brca1", ["uniprot"], start=10)

    assert sorted(requests) == ["hgnc", "uniprot", "uniprot"]
