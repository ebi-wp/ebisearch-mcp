"""The result of following cross-references: links from entries to other domains.

EBI Search stores each link in one direction only: an entry's links show what
it points to, not what points to it. So when an entry has no links to a
domain, that domain is also searched for the entry's ID, and the entries that
mention it are returned separately from confirmed links.
"""

from typing import Any

from pydantic import BaseModel, Field, PrivateAttr, ValidationError

from ebisearch_mcp.exceptions import Cause, UnexpectedResponseError
from ebisearch_mcp.models.catalogue import Catalogue
from ebisearch_mcp.models.entries import EBIEntry, Entry, build_entry
from ebisearch_mcp.models.multi_search import EBI_MAX_RETRIEVABLE
from ebisearch_mcp.models.source import (
    STATUS_DESCRIPTION,
    DomainRelease,
    Source,
    Status,
)

ONE_WAY_NOTE = (
    "Cross-references are stored in one direction only: entries in domains not "
    "listed here may still link to these entries. To find them, search that "
    "domain for the entry ID with ebi_ebisearch_get_matching_entries."
)
MENTIONS_NOTE = (
    "`mentioned_in` lists entries whose text mentions the ID, found by searching "
    "the target domain because there were no links to it. They are likely, but "
    "not confirmed, to be related: check them before relying on them."
)


class LinkedDomain(BaseModel):
    """A domain an entry links to, and to how many of its entries."""

    domain: str = Field(description="Domain ID, to use as `target_domain`.")
    name: str | None = Field(description="Readable name, e.g. 'InterPro domains'.")
    description: str | None = Field(description="What the domain contains.")
    linked_entries: int = Field(
        description="How many entries in this domain the entry links to."
    )


class TargetLinks(BaseModel):
    """An entry's links into the target domain."""

    total_linked: int = Field(
        description="How many entries in the target domain this entry links to. "
        "Exact when all of them are in this answer; otherwise EBI Search's count, "
        "which can count an entry more than once (e.g. once per PDBe chain)."
    )
    start: int = Field(description="Position of the first linked entry returned.")
    returned: int = Field(description="Number of linked entries returned.")
    next_start: int | None = Field(
        description="Pass as `start`, with only this entry ID, to get the next "
        "linked entries. Empty when there are no more."
    )
    repeats_removed: int = Field(
        default=0,
        description="Entries EBI Search listed more than once on this page (e.g. "
        "once per PDBe chain); each is shown once.",
    )
    not_sent: int = Field(
        default=0,
        description="Linked entries EBI Search counted but did not send, with no "
        "further page: normally 0. When above 0 the list is incomplete (status "
        "'partial'); asking again later may return them.",
    )
    linked_entries: list[Entry] = Field(
        description="The linked entries, as EBI Search lists them."
    )
    mentioned_in: list[Entry] = Field(
        description="Only when there are no links: entries in the target domain "
        "whose text mentions this entry's ID, best match first. Not confirmed links."
    )
    # Where each linked entry is in EBI Search's full list (repeats included), so
    # a page shortened later still continues at the right place.
    _positions: list[int] = PrivateAttr(default_factory=list)
    mentions_total: int = Field(
        description="How many entries in the target domain mention the ID; "
        "ebi_ebisearch_get_matching_entries pages through them. Exact when all of "
        "them are in `mentioned_in`; otherwise EBI Search's count of matches, which "
        "can count an entry more than once (e.g. once per PDBe chain)."
    )


class EntryLinks(BaseModel):
    """What one entry links to."""

    id: str = Field(description="The entry ID, as given.")
    linked_domains: list[LinkedDomain] = Field(
        description="Without `target_domain`: every domain this entry links to, "
        "most links first. Empty when `target_domain` is given."
    )
    target: TargetLinks | None = Field(
        description="With `target_domain`: the entry's links into that domain."
    )


class EntryFailure(BaseModel):
    """An entry whose links could not be fetched, and why."""

    id: str
    reason: str
    cause: Cause = Field(
        description="Whose fault: ebi_search (EBI Search failed or was too slow), "
        "request (the request was invalid) or server (this server)."
    )


class CrossReferencesResult(BaseModel):
    """Links from entries in one domain to entries in other domains."""

    # First, so the AI reads it first.
    status: Status = Field(
        default="ok",
        description=STATUS_DESCRIPTION.format(
            missing="IDs in `not_found`, entries in `failures`"
        ),
    )
    cite: str | None = Field(
        default=None,
        description="How to cite the entries in this answer, with an example. "
        "Null when there are no entries.",
    )
    domain: str = Field(description="Domain the entries are in.")
    target_domain: str | None = Field(
        description="Domain the links were followed into, if one was given."
    )
    target_domain_name: str | None = Field(description="Its readable name.")
    target_release: DomainRelease | None = Field(
        default=None,
        description="Which release of the target domain's data was searched, its "
        "date, and the database's home page (for its licence and citation); null "
        "when EBI Search gives none.",
    )
    field_descriptions: dict[str, str] = Field(
        description="What each field of the returned entries means, as described "
        "by EBI Search."
    )
    results: list[EntryLinks] = Field(
        description="One result per entry ID found, in the order requested."
    )
    not_found: list[str] = Field(description="IDs that do not exist in the domain.")
    failures: list[EntryFailure] = Field(
        description="Entries whose links could not be fetched. Other results are "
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
        """Whether some IDs were not found or failed, or EBI Search left linked
        entries out (see `status`)."""
        return bool(
            self.not_found
            or self.failures
            or any(r.target and r.target.not_sent for r in self.results)
        )


def linked_domains_from_ebi(
    data: Any, catalogue: Catalogue | None, description_max_chars: int
) -> list[LinkedDomain]:
    """Every domain an entry links to, most links first, from EBI's raw answer."""
    try:
        response = _EBILinkCounts.model_validate(data)
    except ValidationError as exc:
        raise UnexpectedResponseError(
            "EBI Search's answer did not have the expected structure."
        ) from exc

    domains = [
        LinkedDomain(
            domain=count.id,
            name=_name(catalogue, count.id),
            description=(
                catalogue.short_description(count.id, description_max_chars)
                if catalogue
                else None
            ),
            linked_entries=count.referenceEntryCount,
        )
        for count in response.domains
        if count.referenceEntryCount > 0
    ]
    domains.sort(key=lambda domain: (-domain.linked_entries, domain.domain))
    return domains


def target_links_from_ebi(
    target_domain: str, data: Any, start: int, size: int, text_max_chars: int
) -> TargetLinks | None:
    """An entry's links into one domain, or None if the entry does not exist."""
    try:
        response = _EBITargetLinks.model_validate(data)
    except ValidationError as exc:
        raise UnexpectedResponseError(
            "EBI Search's answer did not have the expected structure."
        ) from exc
    if not response.entries:
        return None

    entry = response.entries[0]
    # Some domains list an entry once per part (e.g. PDBe chains): each is kept
    # once, with where it is in EBI Search's list.
    linked: list[Entry] = []
    positions: list[int] = []
    seen: set[str] = set()
    for offset, reference in enumerate(entry.references):
        built = build_entry(target_domain, reference, text_max_chars)
        if built.id in seen:
            continue
        seen.add(built.id)
        linked.append(built)
        positions.append(start + offset)
    sent = len(entry.references)
    end = start + sent
    expected = min(entry.referenceCount, EBI_MAX_RETRIEVABLE)
    has_more = end < expected and sent == size
    # The whole list is here, so every entry is counted once.
    whole = start == 0 and not has_more and sent >= entry.referenceCount
    target = TargetLinks(
        total_linked=len(linked) if whole else entry.referenceCount,
        start=start,
        returned=len(linked),
        next_start=end if has_more else None,
        repeats_removed=sent - len(linked),
        # Fewer than counted, and no page to follow: EBI Search left some out.
        not_sent=0 if has_more else max(0, expected - end),
        linked_entries=linked,
        mentioned_in=[],
        mentions_total=0,
    )
    target._positions = positions
    return target


def _name(catalogue: Catalogue | None, domain: str) -> str | None:
    info = catalogue.get(domain) if catalogue else None
    return info.name if info else None


class _EBILinkCount(BaseModel):
    id: str
    referenceEntryCount: int


class _EBILinkCounts(BaseModel):
    domains: list[_EBILinkCount]


class _EBILinkedEntry(BaseModel):
    referenceCount: int
    references: list[EBIEntry] = []


class _EBITargetLinks(BaseModel):
    entries: list[_EBILinkedEntry]
