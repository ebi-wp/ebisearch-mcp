"""Client for the EBI Search REST API.

Contains no MCP code, so it can be used and tested on its own. All protection
for EBI Search lives here: input checks, timeouts, automatic retries, response
size limits, limits on simultaneous requests (with a "busy" answer when too
many are waiting) and a cache.
"""

import asyncio
import json
import logging
import time
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Hashable
from contextlib import asynccontextmanager
from types import TracebackType
from typing import Any, Self
from urllib.parse import quote

import httpx2

from ebisearch_mcp.config import Settings
from ebisearch_mcp.exceptions import (
    AllFailedError,
    EBISearchError,
    EBISearchRateLimitedError,
    EBISearchTimeoutError,
    EBISearchUnavailableError,
    EntriesNotFoundError,
    InvalidQueryError,
    ResponseTooLargeError,
    ServerBusyError,
    UnexpectedResponseError,
)
from ebisearch_mcp.helpers.query import query_fields
from ebisearch_mcp.models.catalogue import Catalogue
from ebisearch_mcp.models.cross_references import (
    MENTIONS_NOTE,
    ONE_WAY_NOTE,
    CrossReferencesResult,
    EntryFailure,
    EntryLinks,
    linked_domains_from_ebi,
    target_links_from_ebi,
)
from ebisearch_mcp.models.curies import prefix_hint, resolve_id
from ebisearch_mcp.models.entries import Entry, cite_note, describe_fields, entry_url
from ebisearch_mcp.models.get_entries import GetEntriesResult, entries_result_from_ebi
from ebisearch_mcp.models.global_search import GlobalSearchResult
from ebisearch_mcp.models.instructions import DomainHelp
from ebisearch_mcp.models.multi_search import (
    EBI_MAX_RETRIEVABLE,
    DomainFailure,
    DomainResult,
    MultiSearchResult,
    domain_result_from_ebi,
)
from ebisearch_mcp.models.source import DomainRelease
from ebisearch_mcp.observability import (
    VERSION,
    waiting_for_ebi_search,
    waiting_in_queue,
)

logger = logging.getLogger(__name__)

# Upper bound on cached answers, so memory use stays small.
_CACHE_MAX_ENTRIES = 500
# Domain descriptions in global search results are cut to this length.
_DOMAIN_DESCRIPTION_MAX_CHARS = 120
# After a failed attempt to load the catalogue, wait this long before retrying.
_CATALOGUE_RETRY_SECONDS = 60
# Fields to ask for when the catalogue is unavailable; most domains have them.
_FALLBACK_FIELDS = {"name": "Name", "description": "Description"}
_FALLBACK_NOTE = (
    "EBI Search's list of fields is unavailable right now, so only the common "
    "fields (name, description) were requested; entries may have more fields. "
    "Try again later for all fields."
)
# First note when no domain could be searched, so the AI does not answer as if
# its answer came from EBI data.
_TOO_LARGE_NOTE = (
    "EBI Search's answer with every field was too large for {}, so only the "
    "common fields (name, description) were requested there. "
    "ebi_ebisearch_get_entries_by_id returns every field of chosen entries."
)
# Longest entry ID accepted; real accessions are far shorter.
_MAX_ID_LENGTH = 100


def _retry_after(value: str | None) -> float | None:
    """Seconds from a Retry-After header; None if it is missing or a date."""
    try:
        seconds = float(value or "")
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


def _prefix_hints(domain: str, not_found: list[str]) -> list[str]:
    """A note for each ID not found whose prefix explains why (see prefix_hint)."""
    return [hint for i in not_found if (hint := prefix_hint(domain, i)) is not None]


# A retry is only worth starting with at least this much of the time limit left.
_MIN_RETRY_SECONDS = 5.0
# Entries too long for one answer are kept briefly, so reading on comes from
# memory instead of downloading the whole entry again for every part.
_LONG_ENTRIES_KEPT = 20
_LONG_ENTRY_MAX_CHARS = 2_000_000
# Said when a request waited too long for its turn and was not sent.
_BUSY_MESSAGE = (
    "Too many requests are waiting for EBI Search on this server right now, "
    "so this one was not sent."
)
# After a domain's answer with every field was too large, ask for the common
# fields only for this long, so each call needs one request instead of two.
_TOO_LARGE_REMEMBERED_SECONDS = 3600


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
        self._global_limit = asyncio.Semaphore(settings.max_concurrent_global_searches)
        self._cache: OrderedDict[Hashable, tuple[float, Any]] = OrderedDict()
        self._catalogue: Catalogue | None = None
        self._catalogue_loaded_at = 0.0
        self._catalogue_retry_at = 0.0
        self._catalogue_task: asyncio.Task[None] | None = None
        self._long_entries: OrderedDict[Hashable, tuple[float, Any]] = OrderedDict()
        self._too_large_at: dict[str, float] = {}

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
        """Stop any download in progress and close the connection to EBI Search."""
        if self._catalogue_task is not None:
            self._catalogue_task.cancel()
        await self._http.aclose()

    # ---------- Global search ----------

    async def global_search(self, query: str) -> GlobalSearchResult:
        """Find which EBI Search domains have results for the query, and how many."""
        query = self._check_query(query)

        key = ("global", query)
        cached = self._cache_get(key, self._settings.global_search_cache_ttl_seconds)
        if cached is not None:
            return cached

        deadline = self._deadline()
        try:
            data = await self._within(
                deadline,
                self._get_json(
                    "",
                    params={"query": query, "format": "json"},
                    wait_seconds=self._settings.global_search_timeout_seconds,
                    deadline=deadline,
                    heavy=True,
                ),
            )
        except EBISearchUnavailableError as exc:
            # Counting failed even after retrying: fall back to the saved domain
            # list, so domains are still chosen from EBI Search's own list. Not
            # cached, so the next call tries EBI Search again.
            if self._catalogue is None:
                raise
            logger.warning(
                "global search unavailable, listing every domain instead",
                extra={"error_type": type(exc).__name__, "error": str(exc)},
            )
            return GlobalSearchResult.without_counts(
                query,
                self._catalogue,
                reason=str(exc),
                description_max_chars=_DOMAIN_DESCRIPTION_MAX_CHARS,
            )
        catalogue = await self.catalogue(wait_until=deadline)
        result = GlobalSearchResult.from_ebi_response(
            query,
            data,
            catalogue=catalogue,
            description_max_chars=_DOMAIN_DESCRIPTION_MAX_CHARS,
        )
        note = catalogue.fields_note(query_fields(query)) if catalogue else None
        if note:
            result.notes.insert(0, note)
        # Incomplete answers, or answers without domain names, are not kept, so
        # a retry can get the full picture.
        if catalogue is not None and not result.unavailable_domains:
            self._cache_put(key, result)
        return result

    # ---------- Multi-search ----------

    async def multi_search(
        self,
        query: str,
        domains: list[str],
        entries_per_domain: int | None = None,
        start: int = 0,
    ) -> MultiSearchResult:
        """Get entries for the query from each of the given domains, in parallel.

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
            settings.multi_search_default_entries
            if entries_per_domain is None
            else entries_per_domain
        )
        if not 1 <= size <= settings.multi_search_max_entries:
            raise InvalidQueryError(
                f"entries_per_domain must be between 1 and "
                f"{settings.multi_search_max_entries}."
            )
        if start < 0 or start + size > EBI_MAX_RETRIEVABLE:
            raise InvalidQueryError(
                f"start must be between 0 and {EBI_MAX_RETRIEVABLE - size}."
            )

        notes: list[str] = []
        total_cap = settings.multi_search_max_total_entries
        if size * len(domains) > total_cap:
            size = max(1, total_cap // len(domains))
            notes.append(
                f"entries_per_domain was reduced to {size} to stay within "
                f"{total_cap} entries per call."
            )

        deadline = self._deadline()
        catalogue = await self.catalogue(wait_until=deadline)
        if catalogue is None:
            notes.append(_FALLBACK_NOTE)
        failures: list[DomainFailure] = []
        valid: list[str] = []
        fields = query_fields(query)
        for domain in domains:
            problem = self._check_domain(domain, catalogue)
            if problem is None and catalogue is not None and fields:
                problem = catalogue.field_problem(domain, fields)
            if problem:
                failures.append(
                    DomainFailure(domain=domain, reason=problem, cause="request")
                )
            else:
                valid.append(domain)

        # Each domain must answer within the time limit; a slow one becomes a
        # failure while the others' results are still returned.
        outcomes = await asyncio.gather(
            *(
                self._within(
                    deadline,
                    self._search_domain(
                        domain, query, size, start, catalogue, deadline
                    ),
                )
                for domain in valid
            ),
            return_exceptions=True,
        )
        results: list[DomainResult] = []
        reduced: list[str] = []
        for domain, outcome in zip(valid, outcomes, strict=True):
            if isinstance(outcome, tuple):
                result, fields_left_out = outcome
                results.append(result)
                if fields_left_out:
                    reduced.append(domain)
            elif isinstance(outcome, EBISearchError):
                failures.append(
                    DomainFailure(
                        domain=domain, reason=str(outcome), cause=outcome.cause
                    )
                )
            else:
                raise outcome
        if reduced:
            notes.append(_TOO_LARGE_NOTE.format(", ".join(reduced)))
        if not results:
            # Nothing worked, so this is an error, not an empty answer
            # (guidelines §6: the error flag and the data must agree).
            raise AllFailedError(
                "No domain could be searched: "
                + "; ".join(f"{f.domain}: {f.reason.rstrip('.')}" for f in failures)
                + ".",
                [f.cause for f in failures],
            )

        first = next((r for r in results if r.entries), None)
        return MultiSearchResult(
            cite=(
                cite_note(
                    first.domain_name or first.domain,
                    first.entries[0].id,
                    first.entries[0].url,
                    first.entries[0].database_url,
                )
                if first
                else None
            ),
            query=query,
            entries_per_domain=size,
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
        deadline: float,
    ) -> tuple[DomainResult, bool]:
        """One domain's entries, and whether fields were left out of them."""
        key = ("domain", domain, query, size, start)
        cached = self._cache_get(key)
        if cached is not None:
            return cached

        domain_name, fields = self._fields_for(domain, catalogue)
        params = {
            "query": query,
            "format": "json",
            "size": str(size),
            "start": str(start),
            # Some domains default to another order (e.g. Europe PMC: newest
            # first); the most relevant entries should always come first.
            "sort": "_relevance",
        }
        data, fields_left_out = await self._get_with_fields(
            domain, domain, params, fields, deadline
        )

        result = domain_result_from_ebi(
            domain,
            domain_name,
            fields,
            data,
            start=start,
            size=size,
            text_max_chars=self._settings.text_max_chars,
        )
        result.release = self._release_of(domain, catalogue)
        # Answers made without the domain list are not kept, so the next call
        # gets every field once the list is there.
        if catalogue is not None:
            self._cache_put(key, (result, fields_left_out))
        return result, fields_left_out

    async def _get_with_fields(
        self,
        domain: str,
        path: str,
        params: dict[str, str],
        fields: dict[str, str],
        deadline: float,
    ) -> tuple[Any, bool]:
        """Entries of a domain with the given fields, and whether fields were
        left out.

        A few fields hold huge lists (e.g. InterPro's genes: tens of thousands
        per entry), of which only the first value is shown. If the answer is
        too large, only the common fields (name, description) are asked for,
        and for that domain's next calls straight away.
        """
        common = {**params, "fields": ",".join(_FALLBACK_FIELDS)}
        if fields is not _FALLBACK_FIELDS and self._was_too_large(domain):
            return await self._get_json(path, common, deadline=deadline), True
        try:
            data = await self._get_json(
                path, {**params, "fields": ",".join(fields)}, deadline=deadline
            )
            return data, False
        except ResponseTooLargeError:
            if fields is _FALLBACK_FIELDS:
                raise
            logger.info(
                "answer too large, asking for the common fields only",
                extra={"domain": domain},
            )
            self._too_large_at[domain] = time.monotonic()
            return await self._get_json(path, common, deadline=deadline), True

    def _was_too_large(self, domain: str) -> bool:
        too_large_at = self._too_large_at.get(domain)
        return (
            too_large_at is not None
            and time.monotonic() - too_large_at < _TOO_LARGE_REMEMBERED_SECONDS
        )

    @staticmethod
    def _fields_for(
        domain: str, catalogue: Catalogue | None
    ) -> tuple[str | None, dict[str, str]]:
        """A domain's readable name and the fields to ask EBI Search for."""
        info = catalogue.get(domain) if catalogue else None
        fields = info.fields if info and info.fields else _FALLBACK_FIELDS
        return (info.name if info else None), fields

    @staticmethod
    def _release_of(domain: str, catalogue: Catalogue | None) -> DomainRelease | None:
        """Which release of a domain's data EBI Search has, if it says."""
        info = catalogue.get(domain) if catalogue else None
        return info.release if info else None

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

    # ---------- Instructions ----------

    async def domain_help(self, domain: str) -> DomainHelp | None:
        """How to search one domain, from the list of domains; None if the list
        is unavailable right now."""
        domain = domain.strip()
        if not domain:
            raise InvalidQueryError("Give a domain ID, or leave `domain` out.")
        catalogue = await self.catalogue(wait_until=self._deadline())
        if problem := self._check_domain(domain, catalogue):
            raise InvalidQueryError(problem)
        info = catalogue.get(domain) if catalogue else None
        if info is None:
            return None
        return DomainHelp(
            domain=info.id,
            domain_name=info.name,
            description=info.description,
            search_fields=info.search_field_descriptions,
            cross_reference_fields=info.search_xrefs,
            entry_fields=info.fields,
            release=info.release,
        )

    # ---------- Get entries ----------

    async def get_entries(
        self,
        domain: str,
        ids: list[str],
        field: str | None = None,
        start: int = 0,
    ) -> GetEntriesResult:
        """Get whole entries from one domain by their IDs.

        Text is never shortened: entries that do not fit in one answer are
        listed in `not_included`, and longer text says where it continues. To
        read on, pass one ID with `field` and `start`. IDs that do not exist in
        the domain are listed in `not_found`.
        """
        settings = self._settings
        domain = domain.strip()
        # A prefixed ID for this domain (uniprot:P42212) is looked up without it.
        ids = list(dict.fromkeys(resolve_id(domain, i.strip()) for i in ids))
        ids = [entry_id for entry_id in ids if entry_id]
        field = field.strip() if field else None
        if not domain:
            raise InvalidQueryError("Give the domain the entries are in.")
        if not ids:
            raise InvalidQueryError("Give at least one entry ID.")
        if len(ids) > settings.get_entries_max_ids:
            raise InvalidQueryError(
                f"Too many IDs ({len(ids)}); ask for at most "
                f"{settings.get_entries_max_ids} at a time."
            )
        if any(len(entry_id) > _MAX_ID_LENGTH for entry_id in ids):
            raise InvalidQueryError(
                f"Entry IDs can be at most {_MAX_ID_LENGTH} characters long."
            )
        if start < 0:
            raise InvalidQueryError("start cannot be negative.")
        if field is None and start:
            raise InvalidQueryError("start is only used together with field.")
        if field is not None and len(ids) != 1:
            raise InvalidQueryError("To read on in a field, give exactly one entry ID.")

        deadline = self._deadline()
        catalogue = await self.catalogue(wait_until=deadline)
        if problem := self._check_domain(domain, catalogue):
            raise InvalidQueryError(problem)
        domain_name, fields = self._fields_for(domain, catalogue)
        notes = [_FALLBACK_NOTE] if fields is _FALLBACK_FIELDS else []
        if field is not None and notes == [] and field not in fields:
            raise InvalidQueryError(
                f"'{field}' is not a field of {domain}. Its fields are: "
                f"{', '.join(fields)}."
            )

        key = ("entries", domain, tuple(ids), field, start)
        cached = self._cache_get(key)
        if cached is not None:
            return cached

        # Reading on in a long entry reuses the entry kept from an earlier part:
        # the whole entry, or just this field if only that was downloaded.
        data = None
        if field is not None:
            data = self._long_entry_get(
                ("long entry", domain, ids[0], None)
            ) or self._long_entry_get(("long entry", domain, ids[0], field))
        if data is None:
            path = (
                f"{quote(domain, safe='')}/entry/"
                f"{','.join(quote(entry_id, safe='') for entry_id in ids)}"
            )
            data = await self._within(
                deadline,
                self._get_json(
                    path,
                    params={"format": "json", "fields": field or ",".join(fields)},
                    max_bytes=settings.get_entries_max_response_bytes,
                    deadline=deadline,
                ),
            )
        result = entries_result_from_ebi(
            domain,
            domain_name,
            fields,
            ids,
            data,
            max_chars=settings.get_entries_max_chars,
            field=field,
            start=start,
            notes=notes,
        )
        result.release = self._release_of(domain, catalogue)
        hints = _prefix_hints(domain, result.not_found)
        if not result.entries and not result.not_included:
            # Asking for records that do not exist is a "not found" error
            # (guidelines §6), not an empty answer.
            raise EntriesNotFoundError(
                f"None of these IDs exist in {domain}: "
                f"{', '.join(result.not_found)}. {' '.join(hints)}".strip()
            )
        result.notes.extend(hints)
        if not notes:
            self._cache_put(key, result)
            if len(ids) == 1 and result.entries and result.entries[0].fields_continued:
                self._long_entry_put(("long entry", domain, ids[0], field), data)
        return result

    # ---------- Cross-references ----------

    async def get_cross_references(
        self,
        domain: str,
        ids: list[str],
        target_domain: str | None = None,
        entries_per_page: int | None = None,
        start: int = 0,
    ) -> CrossReferencesResult:
        """Follow entries' links to other domains, one entry ID per request.

        Without a target domain, each entry's linked domains are counted; with
        one, its linked entries there are returned. An entry with no links to
        the target domain gets the entries there that mention its ID instead.
        IDs that do not exist are listed in `not_found`; an entry whose links
        cannot be fetched is reported in `failures`, and the others are still
        returned.
        """
        settings = self._settings
        domain = domain.strip()
        target_domain = target_domain.strip() if target_domain else None
        # A prefixed ID for this domain (uniprot:P42212) is looked up without it.
        ids = list(dict.fromkeys(resolve_id(domain, i.strip()) for i in ids))
        ids = [entry_id for entry_id in ids if entry_id]
        if not domain:
            raise InvalidQueryError("Give the domain the entries are in.")
        if not ids:
            raise InvalidQueryError("Give at least one entry ID.")
        if len(ids) > settings.cross_references_max_ids:
            raise InvalidQueryError(
                f"Too many IDs ({len(ids)}); ask for at most "
                f"{settings.cross_references_max_ids} at a time."
            )
        if any(len(entry_id) > _MAX_ID_LENGTH for entry_id in ids):
            raise InvalidQueryError(
                f"Entry IDs can be at most {_MAX_ID_LENGTH} characters long."
            )
        if target_domain is None and (entries_per_page is not None or start):
            raise InvalidQueryError(
                "entries_per_page and start are only used together with target_domain."
            )
        if start and len(ids) != 1:
            raise InvalidQueryError(
                "To get more linked entries, give exactly one entry ID."
            )

        size = (
            settings.cross_references_default_entries
            if entries_per_page is None
            else entries_per_page
        )
        if not 1 <= size <= settings.cross_references_max_entries:
            raise InvalidQueryError(
                f"entries_per_page must be between 1 and "
                f"{settings.cross_references_max_entries}."
            )
        if start < 0 or start + size > EBI_MAX_RETRIEVABLE:
            raise InvalidQueryError(
                f"start must be between 0 and {EBI_MAX_RETRIEVABLE - size}."
            )

        notes: list[str] = []
        total_cap = settings.cross_references_max_total_entries
        if target_domain is not None and size * len(ids) > total_cap:
            size = max(1, total_cap // len(ids))
            notes.append(
                f"entries_per_page was reduced to {size} to stay within "
                f"{total_cap} entries per call."
            )

        deadline = self._deadline()
        catalogue = await self.catalogue(wait_until=deadline)
        if problem := self._check_domain(domain, catalogue):
            raise InvalidQueryError(problem)
        target_name, fields = None, {}
        if target_domain is not None:
            if problem := self._check_domain(target_domain, catalogue):
                raise InvalidQueryError(f"Target domain: {problem}")
            target_name, fields = self._fields_for(target_domain, catalogue)
            if catalogue is None:
                notes.append(_FALLBACK_NOTE)

        # Each entry must answer within the time limit; a slow one becomes a
        # failure while the others' links are still returned.
        outcomes = await asyncio.gather(
            *(
                self._within(
                    deadline,
                    self._links_of(
                        domain,
                        entry_id,
                        target_domain,
                        fields,
                        size,
                        start,
                        catalogue,
                        deadline,
                    ),
                )
                for entry_id in ids
            ),
            return_exceptions=True,
        )
        results: list[EntryLinks] = []
        not_found: list[str] = []
        failures: list[EntryFailure] = []
        reduced: list[str] = []
        for entry_id, outcome in zip(ids, outcomes, strict=True):
            if isinstance(outcome, tuple):
                links, fields_left_out = outcome
                results.append(links)
                if fields_left_out:
                    reduced.append(entry_id)
            elif outcome is None:
                not_found.append(entry_id)
            elif isinstance(outcome, InvalidQueryError):
                # EBI Search rejected the request itself (e.g. an unknown domain
                # when the catalogue is unavailable), which is the same for
                # every entry: an error to fix, not one entry's failure.
                raise outcome
            elif isinstance(outcome, EBISearchError):
                failures.append(
                    EntryFailure(id=entry_id, reason=str(outcome), cause=outcome.cause)
                )
            else:
                raise outcome

        hints = _prefix_hints(domain, not_found)
        if not results:
            # No entry's links could be given: an error, not an empty answer
            # (guidelines §6). Failures first, as trying again may help.
            missing = (
                f"These IDs do not exist in {domain}: {', '.join(not_found)}."
                if not_found
                else ""
            )
            if failures:
                reasons = "; ".join(f"{f.id}: {f.reason.rstrip('.')}" for f in failures)
                raise AllFailedError(
                    f"No entry's links could be fetched: {reasons}. {missing}".strip(),
                    [f.cause for f in failures],
                )
            raise EntriesNotFoundError(
                f"None of these IDs exist in {domain}: "
                f"{', '.join(not_found)}. {' '.join(hints)}".strip()
            )
        notes.extend(hints)
        targets = [r.target for r in results if r.target is not None]
        if target_domain is None or any(t.total_linked == 0 for t in targets):
            notes.append(ONE_WAY_NOTE)
        if any(t.mentioned_in for t in targets):
            notes.append(MENTIONS_NOTE)
        if reduced:
            notes.append(
                _TOO_LARGE_NOTE.format(f"{target_domain} (from {', '.join(reduced)})")
            )
        used = {
            name
            for t in targets
            for entry in (*t.linked_entries, *t.mentioned_in)
            for name in entry.fields
        }
        # The example is a linked entry if there is one, else an entry asked about.
        linked = next(
            (e for t in targets for e in (*t.linked_entries, *t.mentioned_in)), None
        )
        if linked is not None:
            cite = cite_note(
                target_name or linked.domain, linked.id, linked.url, linked.database_url
            )
        elif results:
            info = catalogue.get(domain) if catalogue else None
            cite = cite_note(
                info.name if info else domain,
                results[0].id,
                entry_url(domain, results[0].id),
            )
        else:
            cite = None
        return CrossReferencesResult(
            cite=cite,
            domain=domain,
            target_domain=target_domain,
            target_domain_name=target_name,
            target_release=(
                self._release_of(target_domain, catalogue) if target_domain else None
            ),
            field_descriptions=describe_fields(fields, used),
            results=results,
            not_found=not_found,
            failures=failures,
            notes=notes,
        )

    async def _links_of(
        self,
        domain: str,
        entry_id: str,
        target_domain: str | None,
        fields: dict[str, str],
        size: int,
        start: int,
        catalogue: Catalogue | None,
        deadline: float,
    ) -> tuple[EntryLinks, bool] | None:
        """One entry's links and whether fields were left out of the linked
        entries, or None if the entry does not exist."""
        key = ("links", domain, entry_id, target_domain, size, start)
        cached = self._cache_get(key)
        if cached is not None:
            return cached

        path = f"{quote(domain, safe='')}/entry/{quote(entry_id, safe='')}/xref" + (
            f"/{quote(target_domain, safe='')}" if target_domain else ""
        )
        if target_domain is None:
            data = await self._get_json(path, {"format": "json"}, deadline=deadline)
            linked = linked_domains_from_ebi(
                data, catalogue, _DOMAIN_DESCRIPTION_MAX_CHARS
            )
            # EBI Search answers "no links" for IDs that do not exist, too.
            if not linked and not await self._entry_exists(domain, entry_id, deadline):
                return None
            result = EntryLinks(id=entry_id, linked_domains=linked, target=None)
            fields_left_out = False
        else:
            params = {"format": "json", "size": str(size), "start": str(start)}
            data, fields_left_out = await self._get_with_fields(
                target_domain, path, params, fields, deadline
            )
            target = target_links_from_ebi(
                target_domain, data, start, size, self._settings.text_max_chars
            )
            if target is None:
                return None
            if target.total_linked == 0:
                # Links are stored one way only, so look for the ID instead.
                mentions, mentions_left_out = await self._search_domain(
                    target_domain, f'"{entry_id}"', size, 0, catalogue, deadline
                )
                fields_left_out = fields_left_out or mentions_left_out
                # Within the same domain the entry itself mentions its own ID, and
                # some domains list an entry once per part (e.g. PDBe chains).
                others: dict[str, Entry] = {}
                for entry in mentions.entries:
                    if entry.id != entry_id:
                        others.setdefault(entry.id, entry)
                target.mentioned_in = list(others.values())
                # When every match was fetched, each entry is counted once;
                # otherwise only EBI Search's count of matches is known.
                if mentions.returned >= mentions.total_hits:
                    target.mentions_total = len(others)
                else:
                    target.mentions_total = mentions.total_hits - sum(
                        entry.id == entry_id for entry in mentions.entries
                    )
            result = EntryLinks(id=entry_id, linked_domains=[], target=target)

        # Answers made without the domain list are not kept, so the next call
        # gets names and every field once the list is there.
        if catalogue is not None:
            self._cache_put(key, (result, fields_left_out))
        return result, fields_left_out

    async def _entry_exists(self, domain: str, entry_id: str, deadline: float) -> bool:
        path = f"{quote(domain, safe='')}/entry/{quote(entry_id, safe='')}"
        data = await self._get_json(path, {"format": "json"}, deadline=deadline)
        return bool(isinstance(data, dict) and data.get("entries"))

    # ---------- Domain catalogue ----------

    async def catalogue(self, wait_until: float | None = None) -> Catalogue | None:
        """Every EBI Search domain's name, description and fields, or None.

        Loaded once and reused for CATALOGUE_TTL_SECONDS, then refreshed in the
        background while the previous one is still used, so no call waits for
        a refresh. When there is none yet, a call waits for it at most until
        `wait_until` (event loop time); the download carries on for later calls.
        Without it, searches still work, just without names and descriptions,
        and with only the common fields (name, description) for each entry.
        """
        if self._catalogue_is_usable() or time.monotonic() < self._catalogue_retry_at:
            return self._catalogue
        self.start_loading_catalogue()
        if self._catalogue is not None:
            return self._catalogue
        try:
            async with asyncio.timeout_at(wait_until):
                await asyncio.shield(self._catalogue_task)
        except TimeoutError:
            pass
        return self._catalogue

    def start_loading_catalogue(self) -> None:
        """Start downloading the domain list in the background, if not already."""
        if self._catalogue_task is None or self._catalogue_task.done():
            self._catalogue_task = asyncio.create_task(self._load_catalogue())

    async def _load_catalogue(self) -> None:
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

    def _deadline(self) -> float:
        """When the current tool call must have its answer (event loop time)."""
        loop = asyncio.get_running_loop()
        return loop.time() + self._settings.tool_time_limit_seconds

    @staticmethod
    async def _within[T](deadline: float, work: Awaitable[T]) -> T:
        """Wait for `work`, but give up when the tool call's time is up."""
        try:
            async with asyncio.timeout_at(deadline):
                return await work
        except TimeoutError as exc:
            raise EBISearchTimeoutError("EBI Search did not answer in time.") from exc

    async def _get_json(
        self,
        path: str,
        params: dict[str, str],
        max_bytes: int | None = None,
        wait_seconds: float | None = None,
        deadline: float | None = None,
        heavy: bool = False,
    ) -> Any:
        """GET a JSON answer from EBI Search, within all the limits.

        Timeouts, server errors and "too many requests" are retried
        HTTP_RETRIES times, after a short pause, if the tool call's time limit
        (`deadline`) leaves enough time; other problems are not retried, nor is
        a "busy" answer from this server. `heavy` marks a global search, which
        has its own, lower limit on requests at once.
        """
        loop = asyncio.get_running_loop()
        retries = self._settings.http_retries
        wait = wait_seconds or self._settings.http_timeout_seconds
        for attempt in range(retries + 1):
            if deadline is not None:
                wait = min(wait, max(deadline - loop.time(), 0.001))
            try:
                body = await self._get_once(path, params, max_bytes, wait, heavy)
                break
            except ServerBusyError:
                # Retrying would only wait in the same queue again.
                raise
            except EBISearchUnavailableError as exc:
                time_left = (
                    deadline - loop.time() - self._settings.retry_delay_seconds
                    if deadline is not None
                    else float("inf")
                )
                if attempt == retries or time_left < _MIN_RETRY_SECONDS:
                    raise
                logger.info(
                    "retrying EBI Search request",
                    extra={"error_type": type(exc).__name__, "attempt": attempt + 1},
                )
                # The pause is EBI Search's doing, so it counts as waiting for it.
                with waiting_for_ebi_search():
                    await asyncio.sleep(self._settings.retry_delay_seconds)

        try:
            return json.loads(body)
        except ValueError as exc:
            raise UnexpectedResponseError(
                "EBI Search's answer was not valid JSON."
            ) from exc

    async def _get_once(
        self,
        path: str,
        params: dict[str, str],
        max_bytes: int | None,
        wait_seconds: float,
        heavy: bool = False,
    ) -> bytes:
        """One request to EBI Search, with named errors for every problem."""
        async with self._turn(heavy):
            try:
                async with self._http.stream(
                    "GET",
                    path,
                    params=params,
                    timeout=wait_seconds,
                ) as response:
                    if response.status_code == 400:
                        raise InvalidQueryError(
                            await self._bad_request_reason(response)
                        )
                    if response.status_code == 429:
                        raise EBISearchRateLimitedError(
                            "EBI Search is receiving too many requests.",
                            _retry_after(response.headers.get("retry-after")),
                        )
                    if response.status_code >= 500:
                        raise EBISearchUnavailableError(
                            f"EBI Search had a server error ({response.status_code})."
                        )
                    if response.status_code != 200:
                        raise UnexpectedResponseError(
                            f"EBI Search answered with status {response.status_code}."
                        )
                    return await self._read_limited(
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

    @asynccontextmanager
    async def _turn(self, heavy: bool = False) -> AsyncIterator[None]:
        """Wait for a turn to send a request to EBI Search, then time the
        request itself. At most MAX_CONCURRENT_REQUESTS requests go at once,
        and separately at most MAX_CONCURRENT_GLOBAL_SEARCHES global searches
        (`heavy`). A request that would wait longer than MAX_QUEUE_WAIT_SECONDS
        is not sent: it fails at once as "busy", so a crowd is turned away
        quickly instead of piling up. The wait is timed separately, so a busy
        server never looks like a slow EBI Search."""
        limit = self._global_limit if heavy else self._limit
        with waiting_in_queue():
            try:
                async with asyncio.timeout(self._settings.max_queue_wait_seconds):
                    await limit.acquire()
            except TimeoutError as exc:
                raise ServerBusyError(_BUSY_MESSAGE) from exc
        try:
            with waiting_for_ebi_search():
                yield
        finally:
            limit.release()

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
                raise ResponseTooLargeError(
                    f"EBI Search's answer was larger than the {limit}-byte limit."
                )
        return bytes(body)

    # ---------- Cache ----------

    def _cache_get(self, key: Hashable, ttl_seconds: int | None = None) -> Any:
        """A cached answer younger than `ttl_seconds` (default CACHE_TTL_SECONDS)."""
        stored = self._cache.get(key)
        if stored is None:
            return None
        stored_at, value = stored
        if ttl_seconds is None:
            ttl_seconds = self._settings.cache_ttl_seconds
        if time.monotonic() - stored_at > ttl_seconds:
            del self._cache[key]
            return None
        return value

    def _long_entry_get(self, key: Hashable) -> Any:
        stored = self._long_entries.get(key)
        if stored is None:
            return None
        stored_at, data = stored
        if time.monotonic() - stored_at > self._settings.cache_ttl_seconds:
            del self._long_entries[key]
            return None
        return data

    def _long_entry_put(self, key: Hashable, data: Any) -> None:
        """Keep a long entry for reading on, unless caching is off or it is huge."""
        size = len(json.dumps(data))
        if self._settings.cache_ttl_seconds == 0 or size > _LONG_ENTRY_MAX_CHARS:
            return
        self._long_entries[key] = (time.monotonic(), data)
        self._long_entries.move_to_end(key)
        while len(self._long_entries) > _LONG_ENTRIES_KEPT:
            self._long_entries.popitem(last=False)

    def _cache_put(self, key: Hashable, value: Any) -> None:
        if self._settings.cache_ttl_seconds == 0:
            return
        self._cache[key] = (time.monotonic(), value)
        self._cache.move_to_end(key)
        while len(self._cache) > _CACHE_MAX_ENTRIES:
            self._cache.popitem(last=False)
