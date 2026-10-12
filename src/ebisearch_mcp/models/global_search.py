"""The result of a global search, and how EBI Search's answer becomes it.

EBI Search answers with a tree: folders of databases, each with a hit count,
where every folder's count is the sum of what it contains. The result keeps
every database that has hits, as a flat list sorted by hit count, and records
each database's folder path as its category. Folder totals and databases with
no hits are left out; no other information is lost.

When EBI Search cannot count a database, it reports -1 for it (and for its
folders and the overall total). Such databases are listed separately as
unavailable, because they may still have results.
"""

from typing import Any, Self

from pydantic import BaseModel, Field, ValidationError

from ebisearch_mcp.exceptions import UnexpectedResponseError


class DomainHits(BaseModel):
    """One EBI Search database (domain) that has results."""

    id: str = Field(
        description="Domain ID, the name to use for a search in that database, "
        "e.g. 'uniprot'."
    )
    hit_count: int = Field(description="Number of matching entries in this domain.")
    category: str = Field(
        description="Where the domain sits in EBI Search, e.g. "
        "'proteinSequences > uniref'."
    )


class UnavailableDomain(BaseModel):
    """An EBI Search database that could not be counted this time."""

    id: str = Field(description="Domain ID, e.g. 'interpro7_domain'.")
    category: str = Field(description="Where the domain sits in EBI Search.")


class GlobalSearchResult(BaseModel):
    """Which EBI Search databases have results for a query, and how many."""

    query: str = Field(description="The search text that was used.")
    total_hits: int = Field(
        description="Total matching entries across the domains that were counted."
    )
    domains_with_hits: int = Field(description="Number of domains with results.")
    domains: list[DomainHits] = Field(
        description="Every domain with results, most hits first. Domains that are "
        "not listed here or in unavailable_domains have no results for this query."
    )
    unavailable_domains: list[UnavailableDomain] = Field(
        description="Domains EBI Search could not count this time. They may have "
        "results: search them directly or try again later."
    )

    @classmethod
    def from_ebi_response(cls, query: str, data: Any) -> Self:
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
        domains.sort(key=lambda domain: (-domain.hit_count, domain.id))
        unavailable.sort(key=lambda domain: domain.id)

        return cls(
            query=query,
            total_hits=sum(domain.hit_count for domain in domains),
            domains_with_hits=len(domains),
            domains=domains,
            unavailable_domains=unavailable,
        )


def _collect(
    node: _EBIDomain,
    path: list[str],
    domains: list[DomainHits],
    unavailable: list[UnavailableDomain],
) -> None:
    """Walk the tree, sorting databases (leaves) by whether they were counted.

    The top-level node ("allebi", all of EBI) is not included in categories.
    """
    if node.subdomains:
        child_path = path if not path and node.id == "allebi" else [*path, node.id]
        for child in node.subdomains:
            _collect(child, child_path, domains, unavailable)
    elif node.hitCount > 0:
        domains.append(
            DomainHits(id=node.id, hit_count=node.hitCount, category=" > ".join(path))
        )
    elif node.hitCount < 0:
        unavailable.append(UnavailableDomain(id=node.id, category=" > ".join(path)))


class _EBIDomain(BaseModel):
    """One node of EBI Search's answer, exactly as EBI Search sends it."""

    id: str
    hitCount: int
    subdomains: list[_EBIDomain] = []


class _EBIResponse(BaseModel):
    """EBI Search's answer to a global search, exactly as it sends it."""

    hitCount: int
    domains: list[_EBIDomain]
