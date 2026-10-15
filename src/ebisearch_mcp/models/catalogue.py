"""The catalogue of EBI Search domains: their names, descriptions, grouping and fields.

EBI Search publishes it as one large document (several megabytes). Only the
parts needed here are kept, including, for each domain, the fields that hold
information about a record and EBI Search's own description of each field.
Because this comes from EBI Search itself, it stays correct when domains or
fields change.
"""

import difflib
from typing import Any, Self

from pydantic import BaseModel, ValidationError

from ebisearch_mcp.exceptions import UnexpectedResponseError
from ebisearch_mcp.helpers.text import shorten

# The top of EBI Search's tree ("All results"): never a searchable domain.
ROOT_ID = "allebi"

# Fields every record already has, or that only matter to EBI Search itself.
_SKIPPED_FIELDS = {"id", "acc", "domain_source"}


class DomainInfo(BaseModel):
    """One entry in EBI Search's tree: a domain, or a group of domains."""

    id: str
    name: str
    description: str | None
    path: list[str]
    """Names of the groups it sits in, outermost first, e.g. ['Protein sequences']."""
    children: list[str]
    """IDs of the entries inside it; empty for a domain."""
    fields: dict[str, str]
    """Fields describing a record, in EBI Search's order: field ID -> description."""

    @property
    def is_searchable(self) -> bool:
        return not self.children and self.id != ROOT_ID


class Catalogue(BaseModel):
    """Every EBI Search domain and group, looked up by ID."""

    entries: dict[str, DomainInfo]

    @classmethod
    def from_ebi_response(cls, data: Any) -> Self:
        try:
            response = _EBICatalogue.model_validate(data)
        except ValidationError as exc:
            raise UnexpectedResponseError(
                "EBI Search's list of domains did not have the expected structure."
            ) from exc

        entries: dict[str, DomainInfo] = {}

        def collect(node: _EBICatalogueNode, path: list[str]) -> None:
            entries[node.id] = DomainInfo(
                id=node.id,
                name=node.name or node.id,
                description=node.description or None,
                path=path,
                children=[child.id for child in node.subdomains],
                fields={
                    field.id: field.description or field.name or field.id
                    for field in node.fieldInfos
                    if field.describes_records()
                },
            )
            child_path = path if node.id == ROOT_ID else [*path, node.name or node.id]
            for child in node.subdomains:
                collect(child, child_path)

        for root in response.domains:
            collect(root, [])
        return cls(entries=entries)

    def get(self, domain_id: str) -> DomainInfo | None:
        return self.entries.get(domain_id)

    def short_description(self, domain_id: str, max_chars: int) -> str | None:
        """The first sentence of a domain's description, kept short."""
        info = self.get(domain_id)
        if info is None or info.description is None:
            return None
        first_sentence = info.description.split(". ")[0].rstrip(".")
        return shorten(first_sentence, max_chars)

    def category(self, domain_id: str) -> str | None:
        info = self.get(domain_id)
        return " > ".join(info.path) if info else None

    def domains_in(self, group_id: str) -> list[str]:
        """Every searchable domain inside a group, however deep."""
        info = self.get(group_id)
        if info is None:
            return []
        if info.is_searchable:
            return [info.id]
        found: list[str] = []
        for child in info.children:
            found.extend(self.domains_in(child))
        return found

    def suggest(self, unknown: str, limit: int = 3) -> list[str]:
        """Domain IDs that look like a mistyped or misremembered name."""
        domains = [entry for entry in self.entries.values() if entry.is_searchable]
        by_name = {entry.name.lower(): entry.id for entry in domains}
        matches = difflib.get_close_matches(
            unknown.lower(), [entry.id.lower() for entry in domains], n=limit
        )
        ids = {entry.id.lower(): entry.id for entry in domains}
        suggestions = [ids[match] for match in matches]
        for match in difflib.get_close_matches(unknown.lower(), by_name, n=limit):
            if by_name[match] not in suggestions:
                suggestions.append(by_name[match])
        return suggestions[:limit]


class _EBIFieldOption(BaseModel):
    name: str
    value: str | None = None  # some options have no value


class _EBIFieldInfo(BaseModel):
    """One field of a domain, as EBI Search describes it."""

    id: str
    name: str | None = None
    description: str | None = None
    options: list[_EBIFieldOption] = []

    def describes_records(self) -> bool:
        """Retrievable, and not a cross-reference list or an internal field."""
        options = {option.name: option.value for option in self.options}
        return (
            options.get("retrievable") == "true"
            and options.get("type") != "XREF"
            and self.id not in _SKIPPED_FIELDS
            and not self.id.startswith("$")
        )


class _EBICatalogueNode(BaseModel):
    """One node of EBI Search's domain list, as EBI Search sends it."""

    id: str
    name: str | None = None
    description: str | None = None
    fieldInfos: list[_EBIFieldInfo] = []
    subdomains: list[_EBICatalogueNode] = []


class _EBICatalogue(BaseModel):
    domains: list[_EBICatalogueNode]
