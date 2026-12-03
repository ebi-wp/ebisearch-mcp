"""Entries from EBI Search, as both multi-search and get-entries return them.

An entry carries the fields EBI Search lists for its domain (see the
catalogue), so nothing here is specific to any one domain.
"""

from collections.abc import Iterable
from typing import Any
from urllib.parse import quote

from pydantic import BaseModel, Field

from ebisearch_mcp.helpers.text import first_text, shorten
from ebisearch_mcp.models.curies import curie, curie_url


class Entry(BaseModel):
    """One entry from an EBI Search domain."""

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
        description="The entry's information, by field ID. What each field "
        "means is in the domain's `field_descriptions`."
    )
    fields_shortened: list[str] = Field(
        description="Fields whose text was too long and was cut, ending in '…'. "
        "ebi_ebisearch_get_entries_by_id returns the full text."
    )
    url: str = Field(description="Link to the entry in EBI Search, for citing.")
    database_url: str | None = Field(
        description="Link to the entry's page at its own database (e.g. UniProt), "
        "through its CURIE. Null when it has no CURIE. Use this or `url` as given; "
        "do not build links yourself."
    )


class EBIEntry(BaseModel):
    """One entry, exactly as EBI Search sends it."""

    id: str
    acc: str | None = None
    fields: dict[str, list[Any]] = {}


def build_entry(
    domain: str, entry: EBIEntry, text_max_chars: int | None = None
) -> Entry:
    """One entry with every field EBI Search sent.

    Long text is shortened to `text_max_chars`, or kept whole if it is None. A
    field whose text is identical to an earlier field's (some domains repeat
    the same text under two names) is left out, since nothing would be lost.
    """
    entry_id = entry.acc or entry.id
    fields: dict[str, str] = {}
    shortened: list[str] = []
    seen: set[str] = set()
    for name, values in entry.fields.items():
        text = first_text(values)
        if text is None or text in seen:
            continue
        seen.add(text)
        if text_max_chars is not None:
            fields[name] = shorten(text, text_max_chars) or text
        else:
            fields[name] = text
        if fields[name] != text:
            shortened.append(name)
    # The ID as shown (acc) usually fits the prefix; where it does not,
    # EBI Search's plain ID may: IntEnz shows "EC 1.1.1.1" for 1.1.1.1,
    # Rhea "RHEA:10000" for 10000.
    prefixed = curie(domain, entry_id) or curie(domain, entry.id)
    return Entry(
        domain=domain,
        id=entry_id,
        curie=prefixed,
        fields=fields,
        fields_shortened=shortened,
        url=entry_url(domain, entry_id),
        database_url=curie_url(prefixed),
    )


# EBI Search describes these only as "Creation date" and "Last modification
# date", which the AI read as dates in the biology (e.g. when a protein was
# sequenced).
_ENTRY_DATE_NOTES = {
    "creation_date": " (when this entry was added to the database, not a date "
    "in the biology)",
    "last_modification_date": " (when this entry was last changed in the database)",
}


def describe_fields(
    field_descriptions: dict[str, str], used: Iterable[str]
) -> dict[str, str]:
    """Descriptions of only the fields in use."""
    used = set(used)
    return {
        name: description + _ENTRY_DATE_NOTES.get(name, "")
        for name, description in field_descriptions.items()
        if name in used
    }


def cite_note(
    database: str, entry_id: str, url: str, database_url: str | None = None
) -> str:
    """A reminder to cite entries, with an entry from the same answer as the
    example: the AI reads it just before answering, and a real example is
    easier to follow than a rule (in benchmarks it often left IDs out)."""
    return (
        "In your answer, name each entry you use by its database and ID, with "
        "its link (`database_url`, or else `url`) exactly as given, e.g. "
        f"{database} {entry_id} ({database_url or url})."
    )


def entry_url(domain: str, entry_id: str) -> str:
    """A link to the entry in EBI Search, which works for every domain."""
    return (
        "https://www.ebi.ac.uk/ebisearch/search"
        f"?query={quote(entry_id, safe='')}&db={quote(domain, safe='')}"
    )
