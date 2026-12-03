"""The result of get-entries: whole entries from one domain, by their IDs.

Nothing is ever cut without saying so. Each call returns at most
GET_ENTRIES_MAX_CHARS of text: entries that do not fit are listed in
`not_included`, and a field too long to fit says where it continues
(`fields_continued`), so it can be read to the end over several calls.
"""

from typing import Any

from pydantic import BaseModel, Field, ValidationError

from ebisearch_mcp.exceptions import InvalidQueryError, UnexpectedResponseError
from ebisearch_mcp.models.entries import (
    EBIEntry,
    Entry,
    build_entry,
    cite_note,
    describe_fields,
)
from ebisearch_mcp.models.source import (
    STATUS_DESCRIPTION,
    DomainRelease,
    Source,
    Status,
)

CONTINUED_NOTE = (
    "Some text is not shown yet (see fields_continued). To answer from the whole "
    "entry, read on with `field` and `start`; otherwise, say that the answer is "
    "based on only part of the entry."
)


class FullEntry(BaseModel):
    """One whole entry from an EBI Search domain."""

    domain: str = Field(
        description="ID of the domain the entry is from, e.g. 'uniprot'."
    )
    id: str = Field(description="Accession or identifier of the entry.")
    curie: str | None = Field(
        description="The ID with its database's prefix, e.g. 'uniprot:P42212', "
        "as registered at identifiers.org (or, for a few domains, only at "
        "Bioregistry); https://bioregistry.io/<curie> opens any of them. Null if "
        "there is none."
    )
    fields: dict[str, str] = Field(
        description="The entry's information, by field ID, with full text. What "
        "each field means is in `field_descriptions`."
    )
    fields_continued: dict[str, int] = Field(
        description="Fields whose text continues beyond what is shown: field ID "
        "-> position to continue from (0 means none of it is shown yet). To read "
        "on, call again with this entry's ID only, `field` set to the field ID "
        "and `start` set to the position."
    )
    url: str = Field(description="Link to the entry in EBI Search, for citing.")
    database_url: str | None = Field(
        description="Link to the entry's page at its own database (e.g. UniProt), "
        "through its CURIE. Null when it has no CURIE. Use this or `url` as given; "
        "do not build links yourself."
    )


class GetEntriesResult(BaseModel):
    """Whole entries from one EBI Search domain."""

    # First, so the AI reads it first.
    status: Status = Field(
        default="ok",
        description=STATUS_DESCRIPTION.format(
            missing="IDs in `not_found`, entries in `not_included`"
        ),
    )
    cite: str | None = Field(
        default=None,
        description="How to cite the entries in this answer, with an example. "
        "Null when there are no entries.",
    )
    domain: str = Field(description="Domain ID, e.g. 'uniprot'.")
    domain_name: str | None = Field(description="Readable name, e.g. 'UniProtKB'.")
    release: DomainRelease | None = Field(
        default=None,
        description="Which release of this domain's data was searched, its date, and "
        "the database's home page (for its licence and citation); null when EBI "
        "Search gives none.",
    )
    field_descriptions: dict[str, str] = Field(
        description="What each field in these entries means, as described by "
        "EBI Search."
    )
    entries: list[FullEntry] = Field(description="The entries, in the order requested.")
    not_found: list[str] = Field(
        description="Requested IDs that do not exist in this domain. They may "
        "exist in another domain."
    )
    not_included: list[str] = Field(
        description="Requested IDs that exist but did not fit in this answer. "
        "Ask for them in another call."
    )
    notes: list[str] = Field(description="Anything else to know about this answer.")
    source: Source = Field(
        default_factory=Source.now,
        description="Where this answer came from, and when.",
    )

    def is_partial(self) -> bool:
        """Whether some IDs were not found or left out (see `status`)."""
        return bool(self.not_found or self.not_included)


def entries_result_from_ebi(
    domain: str,
    domain_name: str | None,
    field_descriptions: dict[str, str],
    ids: list[str],
    data: Any,
    max_chars: int,
    field: str | None = None,
    start: int = 0,
    notes: list[str] | None = None,
) -> GetEntriesResult:
    """Build the result from EBI Search's raw answer.

    With `field`, return that one field of the one requested entry, from
    position `start`. Otherwise return the requested entries whole, in order,
    until `max_chars` is reached.
    """
    try:
        response = _EBIEntriesResponse.model_validate(data)
    except ValidationError as exc:
        raise UnexpectedResponseError(
            "EBI Search's answer did not have the expected structure."
        ) from exc

    found, not_found = _match(ids, response.entries)
    built = [build_entry(domain, ebi_entry) for _, ebi_entry in found]
    if field is None:
        entries, not_included = _fit(found, built, max_chars)
    else:
        entries = [_read_on(entry, field, start, max_chars) for entry in built]
        not_included = []

    used = {name for e in entries for name in (*e.fields, *e.fields_continued)}
    notes = list(notes or [])
    if any(entry.fields_continued for entry in entries):
        notes.append(CONTINUED_NOTE)
    return GetEntriesResult(
        cite=(
            cite_note(
                domain_name or domain,
                entries[0].id,
                entries[0].url,
                entries[0].database_url,
            )
            if entries
            else None
        ),
        domain=domain,
        domain_name=domain_name,
        field_descriptions=describe_fields(field_descriptions, used),
        entries=entries,
        not_found=not_found,
        not_included=not_included,
        notes=notes,
    )


def _match(
    ids: list[str], ebi_entries: list[EBIEntry]
) -> tuple[list[tuple[str, EBIEntry]], list[str]]:
    """Pair each requested ID with its entry, in the order requested.

    EBI Search silently leaves out IDs it does not know. An ID can match an
    entry's accession or its other identifier, in any letter case; two IDs
    for the same entry return it once.
    """
    by_id: dict[str, EBIEntry] = {}
    for ebi_entry in ebi_entries:
        for key in (ebi_entry.acc, ebi_entry.id):
            if key:
                by_id.setdefault(key.lower(), ebi_entry)

    found: list[tuple[str, EBIEntry]] = []
    not_found: list[str] = []
    seen: set[int] = set()
    for requested in ids:
        ebi_entry = by_id.get(requested.lower())
        if ebi_entry is None:
            not_found.append(requested)
        elif id(ebi_entry) not in seen:
            seen.add(id(ebi_entry))
            found.append((requested, ebi_entry))
    return found, not_found


def _fit(
    found: list[tuple[str, EBIEntry]], built: list[Entry], max_chars: int
) -> tuple[list[FullEntry], list[str]]:
    """Whole entries, in order, until the text budget is used up.

    If even the first entry is too long on its own, it is returned up to the
    budget, and its remaining fields say where they continue.
    """
    entries: list[FullEntry] = []
    not_included: list[str] = []
    used = 0
    for (requested, _), entry in zip(found, built, strict=True):
        size = _size(entry.fields)
        if not not_included and used + size <= max_chars:
            entries.append(_full(entry, entry.fields, {}))
            used += size
        elif not entries:
            entries.append(_cut(entry, max_chars))
            used = max_chars
        else:
            # Keep the requested order: once one entry does not fit, the rest
            # wait for the next call too.
            not_included.append(requested)
    return entries, not_included


def _cut(entry: Entry, max_chars: int) -> FullEntry:
    """The first part of an entry that is too long for one answer.

    Short fields (names, titles, dates) are filled in first, so they always
    appear whole; the longest fields use the room that is left and say where
    they continue. Fields keep EBI Search's order.
    """
    taken: dict[str, int] = {}
    room = max_chars
    for name, text in sorted(entry.fields.items(), key=lambda item: len(item[1])):
        take = max(0, min(len(text), room - len(name)))
        taken[name] = take
        room -= len(name) + take if take else 0
    fields = {
        name: text[: taken[name]] for name, text in entry.fields.items() if taken[name]
    }
    continued = {
        name: taken[name]
        for name, text in entry.fields.items()
        if taken[name] < len(text)
    }
    return _full(entry, fields, continued)


def _read_on(entry: Entry, field: str, start: int, max_chars: int) -> FullEntry:
    """One field of an entry, from position `start`, up to the budget."""
    text = entry.fields.get(field, "")
    if start > len(text):
        raise InvalidQueryError(
            f"start ({start}) is past the end of '{field}', which has "
            f"{len(text)} characters."
        )
    part = text[start : start + max_chars]
    end = start + len(part)
    continued = {field: end} if end < len(text) else {}
    return _full(entry, {field: part} if part else {}, continued)


def _full(entry: Entry, fields: dict[str, str], continued: dict[str, int]) -> FullEntry:
    return FullEntry(
        domain=entry.domain,
        id=entry.id,
        curie=entry.curie,
        fields=fields,
        fields_continued=continued,
        url=entry.url,
        database_url=entry.database_url,
    )


def _size(fields: dict[str, str]) -> int:
    return sum(len(name) + len(text) for name, text in fields.items())


class _EBIEntriesResponse(BaseModel):
    entries: list[EBIEntry]
