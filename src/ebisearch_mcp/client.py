"""Client for the EBI Search REST API.

Contains no MCP code, so it can be used and tested on its own, for example by a
future multi-search tool. All protection for EBI Search lives here: input
checks, a timeout, a response size limit, a limit on simultaneous requests and
a short-lived cache.
"""

import asyncio
import json
import time
from collections import OrderedDict
from types import TracebackType
from typing import Any, Self

import httpx2

from ebisearch_mcp.config import Settings
from ebisearch_mcp.exceptions import (
    EBISearchTimeoutError,
    EBISearchUnavailableError,
    InvalidQueryError,
    UnexpectedResponseError,
)
from ebisearch_mcp.models.global_search import GlobalSearchResult
from ebisearch_mcp.observability import VERSION

# Upper bound on cached answers, so memory use stays small.
_CACHE_MAX_ENTRIES = 500


class EBISearchClient:
    """Talks to EBI Search. Create one per server and share it."""

    def __init__(self, settings: Settings, http: httpx2.AsyncClient | None = None):
        self._settings = settings
        self._http = http or httpx2.AsyncClient(
            base_url=str(settings.ebisearch_base_url),
            timeout=settings.http_timeout_seconds,
            headers={"User-Agent": f"ebisearch-mcp/{VERSION}"},
        )
        self._limit = asyncio.Semaphore(settings.max_concurrent_requests)
        self._cache: OrderedDict[str, tuple[float, GlobalSearchResult]] = OrderedDict()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the connection to EBI Search."""
        await self._http.aclose()

    async def global_search(self, query: str) -> GlobalSearchResult:
        """Find which EBI Search domains have results for the query, and how many."""
        query = self._check_query(query)

        cached = self._cache_get(query)
        if cached is not None:
            return cached

        data = await self._get_json("", params={"query": query, "format": "json"})
        result = GlobalSearchResult.from_ebi_response(query, data)
        self._cache_put(query, result)
        return result

    def _check_query(self, query: str) -> str:
        query = query.strip()
        if not query:
            raise InvalidQueryError("The search text is empty.")
        if len(query) > self._settings.max_query_length:
            raise InvalidQueryError(
                f"The search text is too long ({len(query)} characters, "
                f"maximum {self._settings.max_query_length})."
            )
        return query

    async def _get_json(self, path: str, params: dict[str, str]) -> Any:
        """GET a JSON answer from EBI Search, within all the limits."""
        async with self._limit:
            try:
                async with self._http.stream("GET", path, params=params) as response:
                    if response.status_code == 400:
                        raise InvalidQueryError(
                            "EBI Search could not understand the search text."
                        )
                    if response.status_code >= 500:
                        raise EBISearchUnavailableError(
                            f"EBI Search had a server error ({response.status_code})."
                        )
                    if response.status_code != 200:
                        raise UnexpectedResponseError(
                            f"EBI Search answered with status {response.status_code}."
                        )
                    body = await self._read_limited(response)
            except httpx2.TimeoutException as exc:
                raise EBISearchTimeoutError(
                    "EBI Search did not answer in time."
                ) from exc
            except httpx2.TransportError as exc:
                raise EBISearchUnavailableError(
                    "EBI Search could not be reached."
                ) from exc

        try:
            return json.loads(body)
        except ValueError as exc:
            raise UnexpectedResponseError(
                "EBI Search's answer was not valid JSON."
            ) from exc

    async def _read_limited(self, response: httpx2.Response) -> bytes:
        """Read the answer, stopping if it is larger than allowed."""
        limit = self._settings.max_response_bytes
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > limit:
                raise UnexpectedResponseError(
                    f"EBI Search's answer was larger than the {limit}-byte limit."
                )
        return bytes(body)

    def _cache_get(self, query: str) -> GlobalSearchResult | None:
        entry = self._cache.get(query)
        if entry is None:
            return None
        stored_at, result = entry
        if time.monotonic() - stored_at > self._settings.cache_ttl_seconds:
            del self._cache[query]
            return None
        return result

    def _cache_put(self, query: str, result: GlobalSearchResult) -> None:
        # Incomplete answers are not kept, so a retry can get the full picture.
        if self._settings.cache_ttl_seconds == 0 or result.unavailable_domains:
            return
        self._cache[query] = (time.monotonic(), result)
        self._cache.move_to_end(query)
        while len(self._cache) > _CACHE_MAX_ENTRIES:
            self._cache.popitem(last=False)
