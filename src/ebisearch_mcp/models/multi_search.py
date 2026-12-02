"""The result of a multi-search: entries from several EBI Search domains."""

from typing import Any

from pydantic import BaseModel, Field, ValidationError

from ebisearch_mcp.exceptions import Cause, UnexpectedResponseError
from ebisearch_mcp.models.entries import (
    EBIEntry,
    Entry,
    build_entry,
    describe_fields,
)
from ebisearch_mcp.models.source import (
    STATUS_DESCRIPTION,
    DomainRelease,
    Source,
    Status,
)

# EBI Search can page through at most this many entries of one search.
EBI_MAX_RETRIEVABLE = 100_000


class DomainResult(BaseModel):
    """Entries found in one domain."""

    domain: str = Field(description="Domain ID, e.g. 'uniprot'.")
    domain_name: str | None = Field(description="Readable name, e.g. 'UniProtKB'.")
    release: DomainRelease | None = Field(
        default=None,
        description="Which release of this domain's data was searched, its date, and "
        "the database's home page (for its licence and citation); null when EBI "
        "Search gives none.",
    )
    total_hits: int = Field(description="Total matching entries in this domain.")
    start: int = Field(description="Position of the first entry returned.")
    returned: int = Field(description="Number of entries returned.")
    next_start: int | None = Field(
        description="Pass as `start`, with only this domain, to get the next "
        "entries. Empty when there are no more."
    )
    field_descriptions: dict[str, str] = Field(
        description="What each field in this domain's entries means, as described "
        "by EBI Search."
    )
    entries: list[Entry]


class DomainFailure(BaseModel):
    """A domain that could not be searched, and why."""

    domain: str
    reason: str
    cause: Cause = Field(
        description="Whose fault: ebi_search (EBI Search failed or was too slow), "
        "request (the request was invalid) or server (this server)."
    )


class MultiSearchResult(BaseModel):
    """Entries from the requested EBI Search domains."""

    # First, so the AI reads it first.
    status: Status = Field(
        default="ok",
        description=STATUS_DESCRIPTION.format(missing="domains in `failures`"),
    )
    cite: str | None = Field(
        default=None,
        description="How to cite the entries in this answer, with an example. "
        "Null when there are no entries.",
    )
    query: str = Field(description="The search text that was used.")
    entries_per_domain: int = Field(
        description="Maximum number of entries returned per domain."
    )
    results: list[DomainResult] = Field(
        description="One result per domain searched, in the order requested."
    )
    failures: list[DomainFailure] = Field(
        description="Domains that could not be searched. Other results are "
        "still complete."
    )
    notes: list[str] = Field(
        description="Anything adjusted in the request, or else worth knowing."
    )
    source: Source = Field(
        default_factory=Source.now,
        description="Where this answer came from, and when.",
    )

    def is_partial(self) -> bool:
        """Whether some domains failed (see `status`)."""
        return bool(self.failures)


def domain_result_from_ebi(
    domain: str,
    domain_name: str | None,
    field_descriptions: dict[str, str],
    data: Any,
    start: int,
    size: int,
    text_max_chars: int,
) -> DomainResult:
    """Build one domain's result from EBI Search's raw answer."""
    try:
        response = _EBIDomainResponse.model_validate(data)
    except ValidationError as exc:
        raise UnexpectedResponseError(
            "EBI Search's answer did not have the expected structure."
        ) from exc

    entries = [build_entry(domain, entry, text_max_chars) for entry in response.entries]

    end = start + len(entries)
    has_more = (
        end < min(response.hitCount, EBI_MAX_RETRIEVABLE) and len(entries) == size
    )
    return DomainResult(
        domain=domain,
        domain_name=domain_name,
        total_hits=response.hitCount,
        start=start,
        returned=len(entries),
        next_start=end if has_more else None,
        field_descriptions=describe_fields(
            field_descriptions, (name for entry in entries for name in entry.fields)
        ),
        entries=entries,
    )


class _EBIDomainResponse(BaseModel):
    hitCount: int
    entries: list[EBIEntry]
