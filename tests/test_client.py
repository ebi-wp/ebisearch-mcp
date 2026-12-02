"""Tests for EBISearchClient, with a fake EBI Search (no network)."""

import asyncio
import json
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import unquote

import httpx2
import pytest

import ebisearch_mcp.client as client_module
from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.exceptions import (
    AllFailedError,
    EBISearchTimeoutError,
    EBISearchUnavailableError,
    InvalidQueryError,
    ServerBusyError,
    UnexpectedResponseError,
)
from ebisearch_mcp.models.cross_references import MENTIONS_NOTE, ONE_WAY_NOTE
from ebisearch_mcp.observability import CallTiming, call_timing, log_tool_call

pytestmark = pytest.mark.anyio

FakeEBI = Callable[..., EBISearchClient]


class Recorder:
    """Answers searches with a fixed response, or one made for each request by
    a function, and remembers each request."""

    def __init__(
        self,
        response: httpx2.Response | Callable[[httpx2.Request], httpx2.Response],
    ) -> None:
        self.response = response
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if callable(self.response):
            return self.response(request)
        return self.response


def found(request: httpx2.Request) -> httpx2.Response:
    """EBI Search's answer for an entry request: every ID asked for exists."""
    # The raw path, so IDs containing "/" or "," are split correctly.
    last = request.url.raw_path.decode().split("?")[0].rsplit("/", 1)[-1]
    ids = [unquote(i) for i in last.split(",")]
    return httpx2.Response(200, json={"entries": [{"id": i} for i in ids]})


def one_link(request: httpx2.Request) -> httpx2.Response:
    """EBI Search's answer for links into a domain: the entry has one link."""
    entry = {"referenceCount": 1, "references": [{"id": "1ABC"}]}
    return httpx2.Response(200, json={"entries": [entry]})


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


async def test_global_search_notes_fields_that_only_some_domains_have(
    fake_ebi: FakeEBI,
) -> None:
    async with fake_ebi() as client:
        result = await client.global_search(
            'brca1 AND organism_scientific_name:"Homo sapiens"'
        )

    assert "'organism_scientific_name' is a field only in" in result.notes[0]


async def test_global_search_still_works_without_the_catalogue(
    fake_ebi: FakeEBI, brca1_response: Any
) -> None:
    recorder = Recorder(httpx2.Response(200, json=brca1_response))

    async with fake_ebi(recorder, catalogue=False) as client:
        result = await client.global_search("brca1")
        await client.global_search("brca1")

    assert result.domains_with_hits > 0
    assert all(domain.name is None for domain in result.domains)
    assert len(recorder.requests) == 2  # not cached without domain names


async def test_tests_cannot_reach_the_real_ebi_search() -> None:
    async with EBISearchClient(Settings()) as client:
        with pytest.raises(RuntimeError, match="must not call the real network"):
            await client.global_search("brca1")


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


async def test_busy_ebi_search_is_retried_once(
    fake_ebi: FakeEBI, brca1_response: Any
) -> None:
    answers = [httpx2.Response(503), httpx2.Response(200, json=brca1_response)]

    async with fake_ebi(lambda request: answers.pop(0)) as client:
        result = await client.global_search("brca1")

    assert result.domains_with_hits > 0
    assert answers == []


@pytest.mark.parametrize(
    "problem",
    [
        httpx2.Response(503),
        httpx2.Response(429),
        httpx2.ReadTimeout("too slow"),
    ],
    ids=["server error", "too many requests", "timeout"],
)
async def test_retries_stop_after_the_configured_number(
    fake_ebi: FakeEBI, problem: Any
) -> None:
    calls = 0

    def answer(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        if isinstance(problem, Exception):
            raise problem
        return problem

    async with fake_ebi(answer, http_retries=2) as client:
        with pytest.raises(EBISearchUnavailableError):
            await client.global_search("brca1")

    assert calls == 3


@pytest.mark.parametrize(
    "response", [httpx2.Response(400), httpx2.Response(404)], ids=["400", "404"]
)
async def test_mistakes_are_not_retried(
    fake_ebi: FakeEBI, response: httpx2.Response
) -> None:
    recorder = Recorder(response)

    async with fake_ebi(recorder) as client:
        with pytest.raises((InvalidQueryError, UnexpectedResponseError)):
            await client.global_search("brca1")

    assert len(recorder.requests) == 1


async def test_global_search_falls_back_to_the_domain_list_when_ebi_cannot_count(
    fake_ebi: FakeEBI, brca1_response: Any
) -> None:
    recorder = Recorder(httpx2.Response(503))

    async with fake_ebi(recorder) as client:
        await client.catalogue()
        first = await client.global_search("brca1")
        recorder.response = httpx2.Response(200, json=brca1_response)
        second = await client.global_search("brca1")

    assert first.counts_available is False
    assert len(first.unavailable_domains) > 100
    assert "server error" in first.notes[0]
    assert second.counts_available is True  # the fallback was not cached
    assert second.domains_with_hits > 0


async def test_global_search_waits_longer_than_other_requests(
    fake_ebi: FakeEBI, brca1_response: Any
) -> None:
    recorder = Recorder(httpx2.Response(200, json=brca1_response))

    async with fake_ebi(recorder) as client:
        await client.global_search("brca1")
        # A global search's answer does not fit a domain search: only the
        # request's timeout matters here.
        with pytest.raises(AllFailedError):
            await client.multi_search("brca1", ["uniprot"])

    global_request, domain_request = recorder.requests
    assert global_request.extensions["timeout"]["read"] == 24
    assert domain_request.extensions["timeout"]["read"] == 20


async def slow_answer(request: httpx2.Request) -> httpx2.Response:
    await asyncio.sleep(5)
    return httpx2.Response(200, json={"hitCount": 0, "entries": []})


async def test_every_tool_call_answers_within_the_time_limit(
    fake_ebi: FakeEBI,
) -> None:
    async with fake_ebi(slow_answer, tool_time_limit_seconds=0.2) as client:
        started = asyncio.get_running_loop().time()
        with pytest.raises(EBISearchTimeoutError):
            await client.global_search("brca1")
        with pytest.raises(EBISearchTimeoutError):
            await client.get_entries("uniprot", ["P38398"])
        elapsed = asyncio.get_running_loop().time() - started

    assert elapsed < 1


async def test_a_slow_domain_fails_in_time_and_the_others_still_answer(
    fake_ebi: FakeEBI, domain_responses: dict[str, Any]
) -> None:
    async def answer(request: httpx2.Request) -> httpx2.Response:
        domain = request.url.path.rsplit("/", 1)[-1]
        if domain == "europepmc":
            return await slow_answer(request)
        return httpx2.Response(200, json=domain_responses[domain])

    async with fake_ebi(answer, tool_time_limit_seconds=0.2) as client:
        result = await client.multi_search("brca1", ["uniprot", "europepmc"])

    assert [r.domain for r in result.results] == ["uniprot"]
    [failure] = result.failures
    assert failure.domain == "europepmc"
    assert "did not answer in time" in failure.reason


async def test_no_retry_is_started_without_enough_time_left(
    fake_ebi: FakeEBI,
) -> None:
    recorder = Recorder(httpx2.Response(503))

    async with fake_ebi(recorder, tool_time_limit_seconds=3) as client:
        with pytest.raises(EBISearchUnavailableError):
            await client.global_search("brca1")

    assert len(recorder.requests) == 1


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


class InFlight:
    """A slow fake EBI Search that counts the most requests it had at once,
    separately for global searches and for everything else. Global searches
    get `global_response`; entry requests find the IDs asked for."""

    def __init__(self, global_response: Any = None, seconds: float = 0.01) -> None:
        self.global_response = global_response
        self.seconds = seconds
        self.now = {"global": 0, "other": 0}
        self.most = {"global": 0, "other": 0}
        self.requests = 0

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        kind = "global" if request.url.path.rstrip("/").endswith("rest") else "other"
        self.requests += 1
        self.now[kind] += 1
        self.most[kind] = max(self.most[kind], self.now[kind])
        try:
            await asyncio.sleep(self.seconds)
        finally:
            self.now[kind] -= 1
        if kind == "global":
            return httpx2.Response(200, json=self.global_response)
        return found(request)


async def test_simultaneous_requests_are_limited(fake_ebi: FakeEBI) -> None:
    ebi = InFlight()

    async with fake_ebi(ebi, max_concurrent_requests=2) as client:
        await asyncio.gather(
            *(client.get_entries("uniprot", [f"P{n}"]) for n in range(6))
        )

    assert ebi.most["other"] == 2


async def test_global_searches_have_their_own_lower_limit(
    fake_ebi: FakeEBI, brca1_response: Any
) -> None:
    ebi = InFlight(brca1_response)

    async with fake_ebi(
        ebi, max_concurrent_requests=10, max_concurrent_global_searches=2
    ) as client:
        await client.catalogue()
        await asyncio.gather(*(client.global_search(f"query {n}") for n in range(6)))

    assert ebi.most["global"] == 2


async def test_global_searches_do_not_hold_up_other_requests(
    fake_ebi: FakeEBI, brca1_response: Any
) -> None:
    # One slow global search fills its own limit; an entry request still goes
    # at once, through the other limit.
    ebi = InFlight(brca1_response, seconds=0.2)

    async with fake_ebi(ebi, max_concurrent_global_searches=1) as client:
        await client.catalogue()
        searching = asyncio.ensure_future(client.global_search("brca1"))
        await asyncio.sleep(0.01)
        started = time.monotonic()
        await client.get_entries("uniprot", ["P38398"])
        waited = time.monotonic() - started
        await searching

    assert waited < 0.3
    assert ebi.most == {"global": 1, "other": 1}


async def test_a_request_that_would_wait_too_long_is_answered_busy_at_once(
    fake_ebi: FakeEBI,
) -> None:
    ebi = InFlight(seconds=0.5)

    async with fake_ebi(
        ebi, max_concurrent_requests=1, max_queue_wait_seconds=0.05
    ) as client:
        first = asyncio.ensure_future(client.get_entries("uniprot", ["P1"]))
        await asyncio.sleep(0.01)
        started = time.monotonic()
        with pytest.raises(ServerBusyError, match="not sent"):
            await client.get_entries("uniprot", ["P2"])
        waited = time.monotonic() - started
        await first

    assert waited < 0.2
    # Not sent, and not retried: retrying would only queue again.
    assert ebi.requests == 1


async def test_a_busy_global_search_lists_every_domain_without_counts(
    fake_ebi: FakeEBI, brca1_response: Any
) -> None:
    ebi = InFlight(brca1_response, seconds=0.5)

    async with fake_ebi(
        ebi, max_concurrent_global_searches=1, max_queue_wait_seconds=0.05
    ) as client:
        await client.catalogue()
        first = asyncio.ensure_future(client.global_search("brca1"))
        await asyncio.sleep(0.01)
        busy = await client.global_search("tp53")
        await first

    # As when EBI Search itself cannot count: the AI can still choose domains.
    assert busy.counts_available is False
    assert ebi.requests == 1


async def test_global_search_counts_are_kept_longer_than_other_answers(
    fake_ebi: FakeEBI, brca1_response: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    ebi = InFlight(brca1_response, seconds=0)
    clock = [1000.0]
    monkeypatch.setattr(client_module.time, "monotonic", lambda: clock[0])

    async with fake_ebi(
        ebi, cache_ttl_seconds=60, global_search_cache_ttl_seconds=21_600
    ) as client:
        await client.catalogue()
        await client.global_search("brca1")
        await client.get_entries("uniprot", ["P38398"])
        clock[0] += 3600  # an hour later
        await client.global_search("brca1")
        await client.get_entries("uniprot", ["P38398"])

    # The count came from the cache; the entry was asked for again.
    assert ebi.requests == 3


async def test_waiting_for_a_turn_is_timed_apart_from_ebi_search(
    fake_ebi: FakeEBI, brca1_response: Any
) -> None:
    # One request at a time: the second search must wait for the first.
    async def slow(request: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(0.05)
        return httpx2.Response(200, json=brca1_response)

    async def timed_search(client: EBISearchClient, query: str) -> CallTiming:
        with log_tool_call("some_tool"):
            await client.global_search(query)
            return call_timing()

    async with fake_ebi(slow, max_concurrent_global_searches=1) as client:
        await client.catalogue()
        first, second = await asyncio.gather(
            timed_search(client, "brca1"), timed_search(client, "tp53")
        )

    assert first.queue_ms < 20
    assert 40 <= second.queue_ms < 100
    # The busy server shows up as queueing, not as a slow EBI Search.
    assert 50 <= second.ebi_search_ms < 100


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

    settings = Settings(http_retries=0)
    http = httpx2.AsyncClient(
        base_url=str(settings.ebisearch_base_url),
        transport=httpx2.MockTransport(answer),
    )
    async with EBISearchClient(settings, http=http) as client:
        assert await client.catalogue() is None
        assert await client.catalogue() is None

    assert catalogue_requests == 1


async def test_a_call_waits_for_the_domain_list_only_within_its_time_limit(
    fake_ebi: FakeEBI, catalogue_response: Any, domain_responses: dict[str, Any]
) -> None:
    catalogue_ready = asyncio.Event()

    async def answer(request: httpx2.Request) -> httpx2.Response:
        if "query" not in request.url.params:
            await catalogue_ready.wait()
            return httpx2.Response(200, json=catalogue_response)
        return httpx2.Response(200, json=domain_responses["pdbe"])

    settings = Settings(tool_time_limit_seconds=0.2)
    http = httpx2.AsyncClient(
        base_url=str(settings.ebisearch_base_url),
        transport=httpx2.MockTransport(answer),
    )
    async with EBISearchClient(settings, http=http) as client:
        first = await client.multi_search("brca1", ["pdbe"])
        catalogue_ready.set()
        await asyncio.sleep(0.05)
        second = await client.multi_search("brca1", ["pdbe"])

    assert any("only the common fields" in note for note in first.notes)
    assert first.results[0].domain_name is None
    assert second.notes == []
    assert second.results[0].domain_name == "PDBe"


async def test_an_out_of_date_domain_list_is_used_while_a_new_one_loads(
    fake_ebi: FakeEBI,
) -> None:
    async with fake_ebi(catalogue_ttl_seconds=0) as client:
        first = await client.catalogue()
        second = await client.catalogue()

    assert first is not None
    assert second is first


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
    assert result.results[1].entries[0].id == "P38398"
    assert result.failures == []
    assert result.entries_per_domain == 10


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


async def test_a_domain_without_a_field_in_the_search_is_not_searched(
    fake_ebi: FakeEBI,
) -> None:
    async with fake_ebi() as client:
        result = await client.multi_search(
            'hemoglobin AND organism_scientific_name:"Homo sapiens"',
            ["pdbe", "uniprot"],
        )

    assert [r.domain for r in result.results] == ["uniprot"]
    [failure] = result.failures
    assert failure.domain == "pdbe"
    assert "TAXONOMY:9606" in failure.reason


async def test_multi_search_says_how_to_cite_with_an_entry_found(
    fake_ebi: FakeEBI,
) -> None:
    async with fake_ebi() as client:
        result = await client.multi_search("brca1", ["uniprot"])

    assert result.cite is not None
    assert "e.g. UniProtKB P38398 (" in result.cite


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
    assert not any("No entries were retrieved" in note for note in result.notes)


async def test_when_every_domain_fails_it_is_an_error(fake_ebi: FakeEBI) -> None:
    # Nothing worked, so the answer must not look like an empty success
    # (guidelines §6).
    def answer(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(503)

    async with fake_ebi(answer) as client:
        with pytest.raises(AllFailedError) as caught:
            await client.multi_search("brca1", ["uniprot", "pdbe"])

    assert str(caught.value) == (
        "No domain could be searched: uniprot: EBI Search had a server error "
        "(503); pdbe: EBI Search had a server error (503)."
    )
    assert caught.value.cause == "ebi_search"


async def test_when_every_domain_is_unknown_it_is_the_requests_fault(
    fake_ebi: FakeEBI,
) -> None:
    async with fake_ebi() as client:
        with pytest.raises(AllFailedError) as caught:
            await client.multi_search("brca1", ["uniprotkb"])

    assert caught.value.cause == "request"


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
    assert result.results[0].entries[0].fields["name"]


async def test_without_the_catalogue_multi_search_says_fields_may_be_missing(
    fake_ebi: FakeEBI,
) -> None:
    async with fake_ebi(catalogue=False) as client:
        result = await client.multi_search("brca1", ["pdbe"])

    assert any("only the common fields" in note for note in result.notes)


@pytest.mark.parametrize(
    ("domains", "options", "message"),
    [
        ([], {}, "at least one domain"),
        ([" "], {}, "at least one domain"),
        ([f"db{n}" for n in range(11)], {}, "at most 10"),
        (["uniprot"], {"entries_per_domain": 51}, "between 1 and 50"),
        (["uniprot"], {"entries_per_domain": 0}, "between 1 and 50"),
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


async def test_total_entries_per_call_are_capped(fake_ebi: FakeEBI) -> None:
    async with fake_ebi(multi_search_max_total_entries=30) as client:
        result = await client.multi_search(
            "brca1", ["uniprot", "hgnc", "pdbe", "europepmc"], entries_per_domain=20
        )

    assert result.entries_per_domain == 7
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


# ---------- Get entries ----------


async def test_get_entries_returns_whole_entries_and_lists_missing_ids(
    fake_ebi: FakeEBI,
) -> None:
    async with fake_ebi() as client:
        result = await client.get_entries("uniprot", ["P38398", "NOTREAL1"])

    assert result.domain_name == "UniProtKB"
    assert [entry.id for entry in result.entries] == ["P38398"]
    assert result.entries[0].fields_continued == {}
    assert result.not_found == ["NOTREAL1"]


async def test_get_entries_asks_for_the_domains_fields_by_id(
    fake_ebi: FakeEBI,
) -> None:
    recorder = Recorder(found)

    async with fake_ebi(recorder) as client:
        await client.get_entries("uniprot", [" P38398 ", "P04637", "P38398"])

    [request] = recorder.requests
    assert request.url.path.endswith("/uniprot/entry/P38398,P04637")
    assert "descRecName" in request.url.params["fields"].split(",")


async def test_get_entries_encodes_ids_safely(fake_ebi: FakeEBI) -> None:
    recorder = Recorder(found)

    async with fake_ebi(recorder) as client:
        await client.get_entries("uniprot", ["A/B", "C,D"])

    [request] = recorder.requests
    path = request.url.raw_path.decode().split("?")[0]
    assert path.endswith("/uniprot/entry/A%2FB,C%2CD")


@pytest.mark.parametrize(
    ("domain", "ids", "message"),
    [
        (" ", ["P38398"], "Give the domain"),
        ("uniprot", [], "at least one entry ID"),
        ("uniprot", [" "], "at least one entry ID"),
        ("uniprot", [f"P{n}" for n in range(21)], "at most 20"),
        ("uniprot", ["X" * 101], "at most 100 characters"),
        ("uniprotkb", ["P38398"], "Did you mean"),
        ("uniref", ["P38398"], "group of domains"),
    ],
)
async def test_invalid_get_entries_requests_are_rejected_without_calling_ebi(
    fake_ebi: FakeEBI, domain: str, ids: list[str], message: str
) -> None:
    recorder = Recorder(httpx2.Response(200))

    async with fake_ebi(recorder) as client:
        with pytest.raises(InvalidQueryError, match=message):
            await client.get_entries(domain, ids)

    assert recorder.requests == []


@pytest.mark.parametrize(
    ("ids", "options", "message"),
    [
        (["P38398"], {"start": -1}, "cannot be negative"),
        (["P38398"], {"start": 10}, "only used together with field"),
        (["P38398", "P04637"], {"field": "descRecName"}, "exactly one entry ID"),
        (["P38398"], {"field": "nope"}, "not a field of uniprot"),
    ],
)
async def test_invalid_read_on_requests_are_rejected_without_calling_ebi(
    fake_ebi: FakeEBI, ids: list[str], options: dict[str, Any], message: str
) -> None:
    recorder = Recorder(httpx2.Response(200))

    async with fake_ebi(recorder) as client:
        with pytest.raises(InvalidQueryError, match=message):
            await client.get_entries("uniprot", ids, **options)

    assert recorder.requests == []


async def test_get_entries_are_cached(fake_ebi: FakeEBI) -> None:
    recorder = Recorder(found)

    async with fake_ebi(recorder) as client:
        await client.get_entries("uniprot", ["P38398"])
        await client.get_entries("uniprot", ["P38398"])

    assert len(recorder.requests) == 1


async def test_reading_on_in_a_long_entry_does_not_download_it_again(
    fake_ebi: FakeEBI, domain_responses: dict[str, Any]
) -> None:
    paper = next(
        e for e in domain_responses["europepmc"]["entries"] if e["id"] == "27325824"
    )
    recorder = Recorder(httpx2.Response(200, json={"entries": [paper]}))

    async with fake_ebi(recorder, get_entries_max_chars=1_000) as client:
        first = await client.get_entries("europepmc", ["27325824"])
        parts = [first.entries[0].fields["description"]]
        start = first.entries[0].fields_continued.get("description")
        while start is not None:
            more = await client.get_entries(
                "europepmc", ["27325824"], field="description", start=start
            )
            parts.append(more.entries[0].fields["description"])
            start = more.entries[0].fields_continued.get("description")

    assert len(parts) > 1
    assert len(recorder.requests) == 1


async def test_reading_on_asks_ebi_for_only_that_field(fake_ebi: FakeEBI) -> None:
    recorder = Recorder(found)

    async with fake_ebi(recorder) as client:
        await client.get_entries("uniprot", ["P38398"], field="descRecName")

    [request] = recorder.requests
    assert request.url.params["fields"] == "descRecName"


async def test_get_entries_accepts_answers_larger_than_search_answers(
    fake_ebi: FakeEBI, domain_responses: dict[str, Any]
) -> None:
    body = json.dumps({"entries": domain_responses["europepmc"]["entries"]})

    async with fake_ebi(
        Recorder(httpx2.Response(200, content=body.encode())),
        max_response_bytes=1_000,
    ) as client:
        result = await client.get_entries("europepmc", ["27325824"])

    assert [entry.id for entry in result.entries] == ["27325824"]


async def test_without_the_catalogue_get_entries_says_fields_may_be_missing(
    fake_ebi: FakeEBI,
) -> None:
    recorder = Recorder(found)

    async with fake_ebi(recorder, catalogue=False) as client:
        result = await client.get_entries("pdbe", ["1jm7"])

    assert any("only the common fields" in note for note in result.notes)


# ---------- Cross-references ----------


async def test_cross_references_list_linked_domains_most_links_first(
    fake_ebi: FakeEBI,
) -> None:
    async with fake_ebi() as client:
        result = await client.get_cross_references("uniprot", ["P38398"])

    [links] = result.results
    assert links.id == "P38398"
    assert links.target is None
    assert links.linked_domains[0].domain == "interpro7_domain"
    assert links.linked_domains[0].linked_entries == 14
    assert ONE_WAY_NOTE in result.notes
    assert result.not_found == []


async def test_cross_references_into_a_target_return_linked_entries(
    fake_ebi: FakeEBI,
) -> None:
    async with fake_ebi() as client:
        result = await client.get_cross_references("pdbe", ["1jm7"], "uniprot")

    [links] = result.results
    assert links.linked_domains == []
    assert links.target is not None
    assert [e.id for e in links.target.linked_entries] == ["P38398", "Q99728"]
    assert links.target.mentioned_in == []
    assert result.target_domain_name == "UniProtKB"
    assert "gene_primary_name" in result.field_descriptions
    assert ONE_WAY_NOTE not in result.notes


async def test_cross_references_say_how_to_cite(fake_ebi: FakeEBI) -> None:
    async with fake_ebi() as client:
        listed = await client.get_cross_references("uniprot", ["P38398"])
        linked = await client.get_cross_references("pdbe", ["1jm7"], "uniprot")

    # Without a target only the entry asked about is an example; with one, a
    # linked entry is.
    assert "e.g. UniProtKB P38398 (" in (listed.cite or "")
    assert "e.g. UniProtKB P38398 (" in (linked.cite or "")


async def test_with_no_links_the_target_is_searched_for_the_id(
    fake_ebi: FakeEBI, link_responses: dict[str, Any], domain_responses: dict[str, Any]
) -> None:
    searches: list[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        if "/xref" in request.url.path:
            return httpx2.Response(200, json=link_responses["xref_uniprot_P38398_pdbe"])
        searches.append(request)
        return httpx2.Response(200, json=domain_responses["pdbe"])

    async with fake_ebi(answer) as client:
        result = await client.get_cross_references("uniprot", ["P38398"], "pdbe")

    target = result.results[0].target
    assert target is not None
    assert target.total_linked == 0
    assert target.mentioned_in[0].id == "1jm7"
    assert target.mentions_total == domain_responses["pdbe"]["hitCount"]
    assert ONE_WAY_NOTE in result.notes
    assert MENTIONS_NOTE in result.notes
    [search] = searches
    assert search.url.path.endswith("/pdbe")
    assert search.url.params["query"] == '"P38398"'


async def test_an_entry_is_not_listed_as_mentioning_itself(
    fake_ebi: FakeEBI, domain_responses: dict[str, Any]
) -> None:
    no_links = {"entries": [{"id": "P38398", "referenceCount": 0, "references": []}]}

    def answer(request: httpx2.Request) -> httpx2.Response:
        if "/xref" in request.url.path:
            return httpx2.Response(200, json=no_links)
        return httpx2.Response(200, json=domain_responses["uniprot"])

    async with fake_ebi(answer) as client:
        result = await client.get_cross_references("uniprot", ["P38398"], "uniprot")

    target = result.results[0].target
    assert target is not None
    ids = [entry.id for entry in target.mentioned_in]
    assert "P38398" not in ids
    assert target.mentions_total == domain_responses["uniprot"]["hitCount"] - 1


@pytest.mark.parametrize("target", [None, "pdbe"])
async def test_ids_that_do_not_exist_are_listed(
    fake_ebi: FakeEBI, target: str | None
) -> None:
    async with fake_ebi() as client:
        result = await client.get_cross_references(
            "uniprot", ["P38398", "NOTREAL1"], target
        )

    assert [links.id for links in result.results] == ["P38398"]
    assert result.not_found == ["NOTREAL1"]


async def test_an_entry_whose_links_fail_is_reported_alongside_the_others(
    fake_ebi: FakeEBI, link_responses: dict[str, Any]
) -> None:
    def answer(request: httpx2.Request) -> httpx2.Response:
        if "P04637" in request.url.path:
            return httpx2.Response(503)
        return httpx2.Response(200, json=link_responses["xref_uniprot_P38398"])

    async with fake_ebi(answer) as client:
        result = await client.get_cross_references("uniprot", ["P38398", "P04637"])

    assert [links.id for links in result.results] == ["P38398"]
    [failure] = result.failures
    assert failure.id == "P04637"
    assert "server error" in failure.reason


async def test_cross_references_ask_for_the_target_fields_and_page(
    fake_ebi: FakeEBI,
) -> None:
    recorder = Recorder(one_link)

    async with fake_ebi(recorder) as client:
        await client.get_cross_references(
            "uniprot", ["A/B"], "pdbe", entries_per_page=5, start=10
        )

    [request] = recorder.requests
    path = request.url.raw_path.decode().split("?")[0]
    assert path.endswith("/uniprot/entry/A%2FB/xref/pdbe")
    assert (request.url.params["size"], request.url.params["start"]) == ("5", "10")
    assert "resolution" in request.url.params["fields"].split(",")


@pytest.mark.parametrize(
    ("domain", "ids", "options", "message"),
    [
        (" ", ["P38398"], {}, "Give the domain"),
        ("uniprot", [" "], {}, "at least one entry ID"),
        ("uniprot", [f"P{n}" for n in range(11)], {}, "at most 10"),
        ("uniprot", ["X" * 101], {}, "at most 100 characters"),
        ("uniprot", ["P38398"], {"start": 10}, "only used together with target"),
        ("uniprot", ["P38398"], {"entries_per_page": 5}, "only used together"),
        ("uniprot", ["P1", "P2"], {"target_domain": "pdbe", "start": 10}, "one entry"),
        (
            "uniprot",
            ["P38398"],
            {"target_domain": "pdbe", "entries_per_page": 51},
            "between 1 and 50",
        ),
        (
            "uniprot",
            ["P38398"],
            {"target_domain": "pdbe", "start": -1},
            "start must be",
        ),
        ("uniprotkb", ["P38398"], {}, "Did you mean"),
        ("uniprot", ["P38398"], {"target_domain": "pdb"}, "Target domain: Unknown"),
        ("uniprot", ["P38398"], {"target_domain": "uniref"}, "group of domains"),
    ],
)
async def test_invalid_cross_reference_requests_are_rejected_without_calling_ebi(
    fake_ebi: FakeEBI,
    domain: str,
    ids: list[str],
    options: dict[str, Any],
    message: str,
) -> None:
    recorder = Recorder(httpx2.Response(200))

    async with fake_ebi(recorder) as client:
        with pytest.raises(InvalidQueryError, match=message):
            await client.get_cross_references(domain, ids, **options)

    assert recorder.requests == []


async def test_linked_entries_per_call_are_capped(fake_ebi: FakeEBI) -> None:
    recorder = Recorder(one_link)
    ids = [f"P{n}" for n in range(10)]

    async with fake_ebi(recorder) as client:
        result = await client.get_cross_references(
            "uniprot", ids, "pdbe", entries_per_page=50
        )

    assert {request.url.params["size"] for request in recorder.requests} == {"20"}
    assert any("reduced to 20" in note for note in result.notes)


async def test_cross_references_are_cached(
    fake_ebi: FakeEBI, link_responses: dict[str, Any]
) -> None:
    recorder = Recorder(
        httpx2.Response(200, json=link_responses["xref_uniprot_P38398"])
    )

    async with fake_ebi(recorder) as client:
        await client.get_cross_references("uniprot", ["P38398"])
        await client.get_cross_references("uniprot", ["P38398"])

    assert len(recorder.requests) == 1


async def test_without_the_catalogue_an_unknown_domain_is_an_error_from_ebi(
    fake_ebi: FakeEBI,
) -> None:
    rejected = {"diagnostics": {"message": "Invalid domain parameter"}}

    def answer(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(400, json=rejected)

    async with fake_ebi(answer, catalogue=False) as client:
        with pytest.raises(InvalidQueryError, match="Invalid domain parameter"):
            await client.get_cross_references("not_a_domain", ["P42212", "P38398"])


async def test_without_the_catalogue_cross_references_say_fields_may_be_missing(
    fake_ebi: FakeEBI,
) -> None:
    async with fake_ebi(catalogue=False) as client:
        result = await client.get_cross_references("pdbe", ["1jm7"], "uniprot")

    assert result.results[0].target is not None
    assert result.target_domain_name is None
    assert any("only the common fields" in note for note in result.notes)


# ---------- Answers too large with every field ----------


def huge_unless_common_fields(small: Any) -> Callable[[httpx2.Request], Any]:
    """Answers too large for the limit, unless only name and description are asked."""

    def answer(request: httpx2.Request) -> httpx2.Response:
        if request.url.params.get("fields") == "name,description":
            return httpx2.Response(200, json=small)
        return httpx2.Response(200, content=b"x" * 5_000)

    return answer


async def test_a_search_answer_too_large_is_retried_with_the_common_fields(
    fake_ebi: FakeEBI,
) -> None:
    small = {"hitCount": 1, "entries": [{"id": "IPR1", "fields": {"name": ["BRCT"]}}]}

    async with fake_ebi(
        huge_unless_common_fields(small), max_response_bytes=2_000
    ) as client:
        result = await client.multi_search("brca1", ["pdbe"])

    assert result.results[0].entries[0].fields == {"name": "BRCT"}
    assert result.failures == []
    assert any("too large for pdbe" in note for note in result.notes)


async def test_linked_entries_too_large_are_retried_with_the_common_fields(
    fake_ebi: FakeEBI,
) -> None:
    small = {
        "entries": [
            {
                "referenceCount": 1,
                "references": [{"id": "IPR1", "fields": {"name": ["BRCT"]}}],
            }
        ]
    }

    async with fake_ebi(
        huge_unless_common_fields(small), max_response_bytes=2_000
    ) as client:
        result = await client.get_cross_references("uniprot", ["P38398"], "pdbe")

    target = result.results[0].target
    assert target is not None
    assert target.linked_entries[0].fields == {"name": "BRCT"}
    assert any("too large for pdbe" in note for note in result.notes)


async def test_an_answer_still_too_large_is_reported_as_a_failure(
    fake_ebi: FakeEBI,
) -> None:
    recorder = Recorder(httpx2.Response(200, content=b"x" * 5_000))

    async with fake_ebi(recorder, max_response_bytes=2_000) as client:
        with pytest.raises(AllFailedError, match="larger than"):
            await client.multi_search("brca1", ["pdbe"])

    assert len(recorder.requests) == 2


async def test_entries_mentioning_an_id_are_listed_once(
    fake_ebi: FakeEBI, link_responses: dict[str, Any]
) -> None:
    rows = [{"id": "3pxb"}, {"id": "3pxb"}, {"id": "1t15"}, {"id": "3pxb"}]

    def answer(request: httpx2.Request) -> httpx2.Response:
        if "/xref" in request.url.path:
            return httpx2.Response(200, json=link_responses["xref_uniprot_P38398_pdbe"])
        return httpx2.Response(200, json={"hitCount": 4, "entries": rows})

    async with fake_ebi(answer) as client:
        result = await client.get_cross_references("uniprot", ["P38398"], "pdbe")

    target = result.results[0].target
    assert target is not None
    assert [entry.id for entry in target.mentioned_in] == ["3pxb", "1t15"]
    assert target.mentions_total == 2


async def test_a_domain_too_large_once_gets_the_common_fields_straight_away(
    fake_ebi: FakeEBI, link_responses: dict[str, Any]
) -> None:
    small = {"hitCount": 1, "entries": [{"id": "IPR1", "fields": {"name": ["BRCT"]}}]}
    answer = huge_unless_common_fields(small)
    requests: list[httpx2.Request] = []

    def recorded(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if "/xref" in request.url.path:
            return httpx2.Response(200, json=link_responses["xref_pdbe_1jm7_uniprot"])
        return answer(request)

    async with fake_ebi(recorded, max_response_bytes=2_000) as client:
        await client.multi_search("brca1", ["pdbe"])
        later = await client.multi_search("bard1", ["pdbe"])
        links = await client.get_cross_references("uniprot", ["P38398"], "pdbe")

    assert [r.url.params["fields"] for r in requests[2:]] == [
        "name,description",
        "name,description",
    ]
    assert any("too large for pdbe" in note for note in later.notes)
    assert any("too large for pdbe" in note for note in links.notes)


async def test_a_domain_too_large_is_tried_with_every_field_again_later(
    fake_ebi: FakeEBI, monkeypatch: pytest.MonkeyPatch
) -> None:
    small = {"hitCount": 1, "entries": [{"id": "IPR1", "fields": {"name": ["BRCT"]}}]}
    answer = huge_unless_common_fields(small)
    requests: list[httpx2.Request] = []

    def recorded(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return answer(request)

    monkeypatch.setattr("ebisearch_mcp.client._TOO_LARGE_REMEMBERED_SECONDS", 0)
    async with fake_ebi(recorded, max_response_bytes=2_000) as client:
        await client.multi_search("brca1", ["pdbe"])
        await client.multi_search("bard1", ["pdbe"])

    assert len(requests) == 4
