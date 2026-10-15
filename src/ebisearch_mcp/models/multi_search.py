"""The result of a multi-search: records from several EBI Search domains.

Each record carries the fields EBI Search lists for its domain (see the
catalogue), so nothing here is specific to any one domain.
"""

from typing import Any
from urllib.parse import quote

from pydantic import BaseModel, Field, ValidationError

from ebisearch_mcp.exceptions import UnexpectedResponseError
from ebisearch_mcp.helpers.text import first_text, shorten

# EBI Search can page through at most this many records of one search.
EBI_MAX_RETRIEVABLE = 100_000


class Record(BaseModel):
    """One record from an EBI Search domain."""

    id: str = Field(description="Accession or identifier of the record.")
    fields: dict[str, str] = Field(
        description="The record's information, by field ID. What each field "
        "means is in the domain's `field_descriptions`."
    )
    fields_shortened: list[str] = Field(
        description="Fields whose text was too long and was cut, ending in '…'. "
        "The full text is on the record's page (`url`)."
    )
    url: str = Field(description="Link to the record in EBI Search, for citing.")


class DomainResult(BaseModel):
    """Records found in one domain."""

    domain: str = Field(description="Domain ID, e.g. 'uniprot'.")
    domain_name: str | None = Field(description="Readable name, e.g. 'UniProtKB'.")
    total_hits: int = Field(description="Total matching records in this domain.")
    start: int = Field(description="Position of the first record returned.")
    returned: int = Field(description="Number of records returned.")
    next_start: int | None = Field(
        description="Pass as `start`, with only this domain, to get the next "
        "records. Empty when there are no more."
    )
    field_descriptions: dict[str, str] = Field(
        description="What each field in this domain's records means, as described "
        "by EBI Search."
    )
    records: list[Record]


class DomainFailure(BaseModel):
    """A domain that could not be searched, and why."""

    domain: str
    reason: str


class MultiSearchResult(BaseModel):
    """Records from the requested EBI Search domains."""

    query: str = Field(description="The search text that was used.")
    records_per_domain: int = Field(
        description="Maximum number of records returned per domain."
    )
    results: list[DomainResult] = Field(
        description="One entry per domain searched, in the order requested."
    )
    failures: list[DomainFailure] = Field(
        description="Domains that could not be searched. Other results are "
        "still complete."
    )
    notes: list[str] = Field(description="Anything adjusted in the request.")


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

    records = [_record(domain, entry, text_max_chars) for entry in response.entries]
    used = {name for record in records for name in record.fields}

    end = start + len(records)
    has_more = (
        end < min(response.hitCount, EBI_MAX_RETRIEVABLE) and len(records) == size
    )
    return DomainResult(
        domain=domain,
        domain_name=domain_name,
        total_hits=response.hitCount,
        start=start,
        returned=len(records),
        next_start=end if has_more else None,
        field_descriptions={
            name: description
            for name, description in field_descriptions.items()
            if name in used
        },
        records=records,
    )


def record_url(domain: str, record_id: str) -> str:
    """A link to the record in EBI Search, which works for every domain."""
    return (
        "https://www.ebi.ac.uk/ebisearch/search"
        f"?query={quote(record_id, safe='')}&db={quote(domain, safe='')}"
    )


def _record(domain: str, entry: _EBIEntry, text_max_chars: int) -> Record:
    """One record with every field EBI Search sent, long text shortened.

    A field whose text is identical to an earlier field's (some domains repeat
    the same text under two names) is left out, since nothing would be lost.
    """
    record_id = entry.acc or entry.id
    fields: dict[str, str] = {}
    shortened: list[str] = []
    seen: set[str] = set()
    for name, values in entry.fields.items():
        text = first_text(values)
        if text is None or text in seen:
            continue
        seen.add(text)
        fields[name] = shorten(text, text_max_chars) or text
        if fields[name] != text:
            shortened.append(name)
    return Record(
        id=record_id,
        fields=fields,
        fields_shortened=shortened,
        url=record_url(domain, record_id),
    )


class _EBIEntry(BaseModel):
    id: str
    acc: str | None = None
    fields: dict[str, list[Any]] = {}


class _EBIDomainResponse(BaseModel):
    hitCount: int
    entries: list[_EBIEntry]
