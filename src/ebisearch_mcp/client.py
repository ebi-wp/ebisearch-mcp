"""Client for the EBI Search REST API.

Contains no MCP code, so it can be used and tested on its own. All protection
for EBI Search lives here: input checks, a timeout, response size limits, a
limit on simultaneous requests and a short-lived cache.
"""

import asyncio
import json
import logging
import time
from collections import OrderedDict
from collections.abc import Hashable
from types import TracebackType
from typing import Any, Self

import httpx2

from ebisearch_mcp.config import Settings
from ebisearch_mcp.exceptions import (
    EBISearchError,
    EBISearchTimeoutError,
    EBISearchUnavailableError,
    InvalidQueryError,
    UnexpectedResponseError,
)
from ebisearch_mcp.models.catalogue import Catalogue
from ebisearch_mcp.models.global_search import GlobalSearchResult
from ebisearch_mcp.models.multi_search import (
    EBI_MAX_RETRIEVABLE,
    DomainFailure,
    DomainResult,
    MultiSearchResult,
    domain_result_from_ebi,
)
from ebisearch_mcp.observability import VERSION

logger = logging.getLogger(__name__)

# Upper bound on cached answers, so memory use stays small.
_CACHE_MAX_ENTRIES = 500
# Domain descriptions in global search results are cut to this length.
_DOMAIN_DESCRIPTION_MAX_CHARS = 120
# After a failed attempt to load the catalogue, wait this long before retrying.
_CATALOGUE_RETRY_SECONDS = 60
# Fields to ask for when the catalogue is unavailable; most domains have them.
_FALLBACK_FIELDS = {"name": "Name", "description": "Description"}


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
        self._cache: OrderedDict[Hashable, tuple[float, Any]] = OrderedDict()
        self._catalogue: Catalogue | None = None
        self._catalogue_loaded_at = 0.0
        self._catalogue_retry_at = 0.0
        self._catalogue_lock = asyncio.Lock()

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

    # ---------- Global search ----------

    async def global_search(self, query: str) -> GlobalSearchResult:
        """Find which EBI Search domains have results for the query, and how many."""
        query = self._check_query(query)

        key = ("global", query)
        cached = self._cache_get(key)
        if cached is not None:
            return cached

        data = await self._get_json("", params={"query": query, "format": "json"})
        result = GlobalSearchResult.from_ebi_response(
            query,
            data,
            catalogue=await self.catalogue(),
            description_max_chars=_DOMAIN_DESCRIPTION_MAX_CHARS,
        )
        # Incomplete answers are not kept, so a retry can get the full picture.
        if not result.unavailable_domains:
            self._cache_put(key, result)
        return result

    # ---------- Multi-search ----------

    async def multi_search(
        self,
        query: str,
        domains: list[str],
        records_per_domain: int | None = None,
        start: int = 0,
    ) -> MultiSearchResult:
        """Get records for the query from each of the given domains, in parallel.

        A domain that cannot be searched is reported in `failures`; the
        others' results are still returned.
        """
        settings = self._settings
        query = self._check_query(query)
        domains = list(dict.fromkeys(name.strip() for name in domains if name.strip()))
        if not domains:
            raise InvalidQueryError("Give at least one domain to search.")
        if len(domains) > settings.multi_search_max_domains:
            raise InvalidQueryError(
                f"Too many domains ({len(domains)}); search at most "
                f"{settings.multi_search_max_domains} at a time."
            )

        size = (
            settings.multi_search_default_records
            if records_per_domain is None
            else records_per_domain
        )
        if not 1 <= size <= settings.multi_search_max_records:
            raise InvalidQueryError(
                f"records_per_domain must be between 1 and "
                f"{settings.multi_search_max_records}."
            )
        if start < 0 or start + size > EBI_MAX_RETRIEVABLE:
            raise InvalidQueryError(
                f"start must be between 0 and {EBI_MAX_RETRIEVABLE - size}."
            )

        notes: list[str] = []
        total_cap = settings.multi_search_max_total_records
        if size * len(domains) > total_cap:
            size = max(1, total_cap // len(domains))
            notes.append(
                f"records_per_domain was reduced to {size} to stay within "
                f"{total_cap} records per call."
            )

        catalogue = await self.catalogue()
        failures: list[DomainFailure] = []
        valid: list[str] = []
        for domain in domains:
            problem = self._check_domain(domain, catalogue)
            if problem:
                failures.append(DomainFailure(domain=domain, reason=problem))
            else:
                valid.append(domain)

        outcomes = await asyncio.gather(
            *(
                self._search_domain(domain, query, size, start, catalogue)
                for domain in valid
            ),
            return_exceptions=True,
        )
        results: list[DomainResult] = []
        for domain, outcome in zip(valid, outcomes, strict=True):
            if isinstance(outcome, DomainResult):
                results.append(outcome)
            elif isinstance(outcome, EBISearchError):
                failures.append(DomainFailure(domain=domain, reason=str(outcome)))
            else:
                raise outcome

        return MultiSearchResult(
            query=query,
            records_per_domain=size,
            results=results,
            failures=failures,
            notes=notes,
        )

    async def _search_domain(
        self,
        domain: str,
        query: str,
        size: int,
        start: int,
        catalogue: Catalogue | None,
    ) -> DomainResult:
        key = ("domain", domain, query, size, start)
        cached = self._cache_get(key)
        if cached is not None:
            return cached

        info = catalogue.get(domain) if catalogue else None
        fields = info.fields if info and info.fields else _FALLBACK_FIELDS
        params = {
            "query": query,
            "format": "json",
            "size": str(size),
            "start": str(start),
            "fields": ",".join(fields),
            # Some domains default to another order (e.g. Europe PMC: newest
            # first); the most relevant records should always come first.
            "sort": "_relevance",
        }
        data = await self._get_json(domain, params=params)

        result = domain_result_from_ebi(
            domain,
            info.name if info else None,
            fields,
            data,
            start=start,
            size=size,
            text_max_chars=self._settings.text_max_chars,
        )
        self._cache_put(key, result)
        return result

    @staticmethod
    def _check_domain(domain: str, catalogue: Catalogue | None) -> str | None:
        """Explain why a domain cannot be searched, or None if it can.

        Without the catalogue, every name is tried and EBI Search decides.
        """
        if catalogue is None:
            return None
        info = catalogue.get(domain)
        if info is None:
            suggestions = catalogue.suggest(domain)
            hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
            return f"Unknown domain '{domain}'.{hint}"
        if not info.is_searchable:
            inside = catalogue.domains_in(domain)
            shown = ", ".join(inside[:10]) + (", …" if len(inside) > 10 else "")
            return (
                f"'{domain}' is a group of domains, not a single domain. "
                f"Search the ones inside it instead: {shown}."
            )
        return None

    # ---------- Domain catalogue ----------

    async def catalogue(self) -> Catalogue | None:
        """Every EBI Search domain's name, description and fields, or None.

        Loaded once and reused for CATALOGUE_TTL_SECONDS. If it cannot be loaded,
        searches still work, just without names and descriptions, and with only
        the common fields (name, description) for each record.
        """
        if self._catalogue_is_usable() or time.monotonic() < self._catalogue_retry_at:
            return self._catalogue

        async with self._catalogue_lock:
            if (
                self._catalogue_is_usable()
                or time.monotonic() < self._catalogue_retry_at
            ):
                return self._catalogue
            try:
                data = await self._get_json(
                    "",
                    params={"format": "json"},
                    max_bytes=self._settings.catalogue_max_bytes,
                )
                self._catalogue = Catalogue.from_ebi_response(data)
                self._catalogue_loaded_at = time.monotonic()
            except EBISearchError as exc:
                self._catalogue_retry_at = time.monotonic() + _CATALOGUE_RETRY_SECONDS
                logger.warning(
                    "domain catalogue unavailable",
                    extra={"error_type": type(exc).__name__, "error": str(exc)},
                )
        return self._catalogue

    def _catalogue_is_usable(self) -> bool:
        age = time.monotonic() - self._catalogue_loaded_at
        return (
            self._catalogue is not None and age < self._settings.catalogue_ttl_seconds
        )

    # ---------- Talking to EBI Search ----------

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

    async def _get_json(
        self, path: str, params: dict[str, str], max_bytes: int | None = None
    ) -> Any:
        """GET a JSON answer from EBI Search, within all the limits."""
        async with self._limit:
            try:
                async with self._http.stream("GET", path, params=params) as response:
                    if response.status_code == 400:
                        raise InvalidQueryError(
                            await self._bad_request_reason(response)
                        )
                    if response.status_code >= 500:
                        raise EBISearchUnavailableError(
                            f"EBI Search had a server error ({response.status_code})."
                        )
                    if response.status_code != 200:
                        raise UnexpectedResponseError(
                            f"EBI Search answered with status {response.status_code}."
                        )
                    body = await self._read_limited(
                        response, max_bytes or self._settings.max_response_bytes
                    )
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

    @staticmethod
    async def _bad_request_reason(response: httpx2.Response) -> str:
        """EBI Search's own explanation of a rejected request, when it gives one."""
        default = "EBI Search could not understand the search text."
        try:
            body = await response.aread()
            message = json.loads(body[:10_000])["diagnostics"]["message"]
        except ValueError, KeyError, TypeError:
            return default
        return f"EBI Search rejected the request: {message}"

    async def _read_limited(self, response: httpx2.Response, limit: int) -> bytes:
        """Read the answer, stopping if it is larger than allowed."""
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > limit:
                raise UnexpectedResponseError(
                    f"EBI Search's answer was larger than the {limit}-byte limit."
                )
        return bytes(body)

    # ---------- Cache ----------

    def _cache_get(self, key: Hashable) -> Any:
        entry = self._cache.get(key)
        if entry is None:
            return None
        stored_at, value = entry
        if time.monotonic() - stored_at > self._settings.cache_ttl_seconds:
            del self._cache[key]
            return None
        return value

    def _cache_put(self, key: Hashable, value: Any) -> None:
        if self._settings.cache_ttl_seconds == 0:
            return
        self._cache[key] = (time.monotonic(), value)
        self._cache.move_to_end(key)
        while len(self._cache) > _CACHE_MAX_ENTRIES:
            self._cache.popitem(last=False)
