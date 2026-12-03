"""The result of a global search, and how EBI Search's answer becomes it.

EBI Search answers with a tree: folders of domains, each with a hit count,
where every folder's count is the sum of what it contains. The result keeps
every domain that has hits, as a flat list sorted by hit count, and records
each domain's folder path as its category. Folder totals and domains with
no hits are left out; no other information is lost.

When EBI Search cannot count a domain, it reports -1 for it (and for its
folders and the overall total). Such domains are listed separately as
unavailable, because they may still have results.

When the domain catalogue is available, each domain also gets its readable
name and a short description, and categories use readable group names, so the
AI can choose domains from EBI Search's own descriptions.

When EBI Search cannot count at all (it is too slow or failing), the result
lists every domain from the catalogue as unavailable instead, with no counts
(null, not 0, which would read as "no results"), so domains are still chosen
from EBI Search's own list.
"""

from typing import Any, Self

from pydantic import BaseModel, Field, ValidationError

from ebisearch_mcp.exceptions import UnexpectedResponseError
from ebisearch_mcp.models.catalogue import Catalogue
from ebisearch_mcp.models.source import STATUS_DESCRIPTION, Source, Status


class DomainHits(BaseModel):
    """One EBI Search domain that has results."""

    id: str = Field(
        description="Domain ID, the name to use for a search in that domain, "
        "e.g. 'uniprot'."
    )
    name: str | None = Field(description="Readable name, e.g. 'UniProtKB'.")
    description: str | None = Field(description="What the domain contains.")
    hit_count: int = Field(description="Number of matching entries in this domain.")
    category: str = Field(
        description="Where the domain sits in EBI Search, e.g. "
        "'Protein sequences > UniRef'."
    )


class UnavailableDomain(BaseModel):
    """An EBI Search domain that could not be counted this time."""

    id: str = Field(description="Domain ID, e.g. 'interpro7_domain'.")
    name: str | None = Field(description="Readable name, e.g. 'InterPro domains'.")
    description: str | None = Field(description="What the domain contains.")
    category: str = Field(description="Where the domain sits in EBI Search.")


class GlobalSearchResult(BaseModel):
    """Which EBI Search domains have results for a query, and how many."""

    status: Status = Field(
        default="ok",
        description=STATUS_DESCRIPTION.format(
            missing="domains EBI Search could not count, in `unavailable_domains`"
        ),
    )
    query: str = Field(description="The search text that was used.")
    # Before the counts, so the AI reads them first.
    counts_available: bool = Field(
        description="False when EBI Search could not count hits this time. That "
        "does not mean there are no results: `unavailable_domains` then lists "
        "every domain, to choose from by description and search with "
        "ebi_ebisearch_get_matching_entries."
    )
    notes: list[str] = Field(description="Anything else to know about this answer.")
    total_hits: int | None = Field(
        description="Total matching entries across the domains that were counted; "
        "null when hits could not be counted."
    )
    domains_with_hits: int | None = Field(
        description="Number of domains with results; null when hits could not be "
        "counted."
    )
    domains: list[DomainHits] = Field(
        description="Every domain with results, most hits first. Domains that are "
        "not listed here or in unavailable_domains have no results for this query."
    )
    unavailable_domains: list[UnavailableDomain] = Field(
        description="Domains EBI Search could not count this time. They may have "
        "results: search them directly or try again later."
    )
    source: Source = Field(
        default_factory=Source.now,
        description="Where this answer came from, and when.",
    )

    def is_partial(self) -> bool:
        """Whether some domains, or all, could not be counted (see `status`)."""
        return not self.counts_available or bool(self.unavailable_domains)

    @classmethod
    def from_ebi_response(
        cls,
        query: str,
        data: Any,
        catalogue: Catalogue | None = None,
        description_max_chars: int = 120,
    ) -> Self:
        """Build the result from EBI Search's raw answer."""
        try:
            response = _EBIResponse.model_validate(data)
        except ValidationError as exc:
            raise UnexpectedResponseError(
                "EBI Search's answer did not have the expected structure."
            ) from exc

        domains: list[DomainHits] = []
        unavailable: list[UnavailableDomain] = []
        for root in response.domains:
            _collect(root, path=[], domains=domains, unavailable=unavailable)
        if catalogue is not None:
            _describe(domains, unavailable, catalogue, description_max_chars)
        domains.sort(key=lambda domain: (-domain.hit_count, domain.id))
        unavailable.sort(key=lambda domain: domain.id)

        return cls(
            query=query,
            counts_available=True,
            notes=[],
            total_hits=sum(domain.hit_count for domain in domains),
            domains_with_hits=len(domains),
            domains=domains,
            unavailable_domains=unavailable,
        )

    @classmethod
    def without_counts(
        cls,
        query: str,
        catalogue: Catalogue,
        reason: str,
        description_max_chars: int = 120,
    ) -> Self:
        """Every domain in the catalogue, for when EBI Search cannot count hits."""
        unavailable = [
            UnavailableDomain(
                id=info.id,
                name=info.name,
                description=catalogue.short_description(info.id, description_max_chars),
                category=catalogue.category(info.id) or "",
            )
            for info in catalogue.entries.values()
            if info.is_searchable
        ]
        unavailable.sort(key=lambda domain: domain.id)
        return cls(
            query=query,
            counts_available=False,
            notes=[
                f"{reason} Hits could not be counted this time. This does not mean "
                "there are no results, and searching domains may still work: "
                "choose the domains relevant to the question from "
                "unavailable_domains by their descriptions and search them with "
                "ebi_ebisearch_get_matching_entries."
            ],
            total_hits=None,
            domains_with_hits=None,
            domains=[],
            unavailable_domains=unavailable,
        )


def _collect(
    node: _EBIDomain,
    path: list[str],
    domains: list[DomainHits],
    unavailable: list[UnavailableDomain],
) -> None:
    """Walk the tree, sorting domains (leaves) by whether they were counted.

    The top-level node ("allebi", all of EBI) is not included in categories.
    """
    if node.subdomains:
        child_path = path if not path and node.id == "allebi" else [*path, node.id]
        for child in node.subdomains:
            _collect(child, child_path, domains, unavailable)
    elif node.hitCount > 0:
        domains.append(
            DomainHits(
                id=node.id,
                name=None,
                description=None,
                hit_count=node.hitCount,
                category=" > ".join(path),
            )
        )
    elif node.hitCount < 0:
        unavailable.append(
            UnavailableDomain(
                id=node.id, name=None, description=None, category=" > ".join(path)
            )
        )


def _describe(
    domains: list[DomainHits],
    unavailable: list[UnavailableDomain],
    catalogue: Catalogue,
    description_max_chars: int,
) -> None:
    """Add readable names, descriptions and categories from the catalogue."""
    for domain in domains:
        info = catalogue.get(domain.id)
        if info is not None:
            domain.name = info.name
            domain.description = catalogue.short_description(
                domain.id, description_max_chars
            )
            domain.category = catalogue.category(domain.id) or domain.category
    for item in unavailable:
        info = catalogue.get(item.id)
        if info is not None:
            item.name = info.name
            item.description = catalogue.short_description(
                item.id, description_max_chars
            )
            item.category = catalogue.category(item.id) or item.category


class _EBIDomain(BaseModel):
    """One node of EBI Search's answer, exactly as EBI Search sends it."""

    id: str
    hitCount: int
    subdomains: list[_EBIDomain] = []


class _EBIResponse(BaseModel):
    """EBI Search's answer to a global search, exactly as it sends it."""

    hitCount: int
    domains: list[_EBIDomain]
