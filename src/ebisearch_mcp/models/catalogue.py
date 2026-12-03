"""The catalogue of EBI Search domains: their names, descriptions, grouping and fields.

EBI Search publishes it as one large document (several megabytes). Only the
parts needed here are kept, including, for each domain, the fields that hold
information about an entry and EBI Search's own description of each field.
Because this comes from EBI Search itself, it stays correct when domains or
fields change.
"""

import difflib
import re
from datetime import datetime
from typing import Any, Self

from pydantic import BaseModel, ValidationError

from ebisearch_mcp.exceptions import UnexpectedResponseError
from ebisearch_mcp.helpers.text import shorten
from ebisearch_mcp.models.source import DomainRelease

# The top of EBI Search's tree ("All results"): never a searchable domain.
ROOT_ID = "allebi"

# Fields every entry already has, or that only matter to EBI Search itself.
_SKIPPED_FIELDS = {"id", "acc", "domain_source"}
# Words that mean "organism" in field names, and the fields domains use for it,
# best first, so e.g. organism_scientific_name in PDBe suggests TAXONOMY.
_ORGANISM_WORDS = re.compile(r"organism|species|taxon", re.IGNORECASE)
_ORGANISM_FIELDS = ("TAXONOMY", "organism_scientific_name", "species")
# Fields of EBI Search's own, never worth suggesting.
_INTERNAL_FIELD = re.compile(r"^[_$]")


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
    """Fields describing an entry, in EBI Search's order: field ID -> description."""
    search_fields: set[str] = set()
    """Fields a query can name, e.g. TAXONOMY in TAXONOMY:9606. Case-sensitive.
    Empty when EBI Search does not list them; then queries are not checked."""
    release: DomainRelease | None = None
    """Which version of the data EBI Search has; None if it says nothing."""
    search_field_descriptions: dict[str, str] = {}
    """The fields a query can name, with EBI Search's description of each,
    leaving out EBI Search's internal ones and cross-references (for
    ebi_ebisearch_get_instructions)."""
    search_xrefs: list[str] = []
    """Other databases a query can name to find entries linked to one of their
    IDs, e.g. TAXONOMY:9606 (for ebi_ebisearch_get_instructions)."""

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
                    if field.describes_entries()
                },
                search_fields={
                    field.id for field in node.fieldInfos if field.is_searchable()
                },
                release=_release(node.indexInfos),
                search_field_descriptions={
                    field.id: field.description or field.name or field.id
                    for field in node.fieldInfos
                    if field.is_searchable()
                    and not field.is_xref()
                    and not _INTERNAL_FIELD.match(field.id)
                },
                search_xrefs=[
                    field.id
                    for field in node.fieldInfos
                    if field.is_searchable() and field.is_xref()
                ],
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

    def field_problem(self, domain_id: str, fields: list[str]) -> str | None:
        """Explain why a query's fields do not fit a domain, or None if they do.

        EBI Search does not say when a query names a field the domain does not
        have: depending on the domain, it ignores that part of the query or
        finds nothing, so the results look real but are not what was asked.
        """
        info = self.get(domain_id)
        if info is None or not info.search_fields:
            return None
        unknown = [name for name in fields if name not in info.search_fields]
        if not unknown:
            return None
        hints = []
        for name in unknown:
            closest = _closest_field(name, info.search_fields)
            if closest == "TAXONOMY":
                hints.append(
                    f"Did you mean TAXONOMY instead of {name}? It takes taxonomy "
                    "IDs, e.g. TAXONOMY:9606 for human."
                )
            elif closest:
                hints.append(f"Did you mean {closest} instead of {name}?")
        if not hints:
            shown = sorted(
                name for name in info.search_fields if not _INTERNAL_FIELD.match(name)
            )
            hints.append(f"Its fields include: {', '.join(shown[:20])}.")
        names = ", ".join(f"'{name}'" for name in unknown)
        return (
            f"{domain_id} has no field {names}, so EBI Search would ignore that "
            f"part of the search or find nothing; it was not searched. "
            f"{' '.join(hints)} Field names differ between domains and are "
            "case-sensitive."
        )

    def fields_note(self, fields: list[str]) -> str | None:
        """For global search: which domains lack the query's fields, whose
        counts are then not filtered as asked."""
        domains = [
            entry
            for entry in self.entries.values()
            if entry.is_searchable and entry.search_fields
        ]
        parts = []
        for name in fields:
            having = [entry.id for entry in domains if name in entry.search_fields]
            if len(having) == len(domains):
                continue
            if not having:
                parts.append(f"no domain has a field '{name}'")
            else:
                shown = ", ".join(having[:10]) + (", …" if len(having) > 10 else "")
                parts.append(f"'{name}' is a field only in {shown}")
        if not parts:
            return None
        return (
            f"Check the field names: {'; '.join(parts)}. In other domains EBI "
            "Search ignores that part of the search or finds nothing, so their "
            "counts are not filtered as asked. Field names are case-sensitive."
        )


def _closest_field(name: str, fields: set[str]) -> str | None:
    """The domain's field most likely meant: same name in other letter case,
    the organism field for organism words, or the nearest spelling."""
    by_lower = {field.lower(): field for field in fields}
    if name.lower() in by_lower:
        return by_lower[name.lower()]
    if _ORGANISM_WORDS.search(name):
        for field in _ORGANISM_FIELDS:
            if field in fields:
                return field
    matches = difflib.get_close_matches(name.lower(), by_lower, n=1)
    return by_lower[matches[0]] if matches else None


def _release(infos: list[_EBIIndexInfo]) -> DomainRelease | None:
    """A domain's release, from EBI Search's facts about its index."""
    values = {info.name: info.value for info in infos}
    release = DomainRelease(
        version=values.get("Release version") or None,
        date=_day(values.get("Release date")),
        updated=_day(values.get("Last modification date")),
        home_page=values.get("URL") or None,
    )
    return release if any(release.model_dump().values()) else None


def _day(value: str | None) -> str | None:
    """The day of a date as EBI Search writes it, e.g. 'Wed Nov 04 00:00:00 GMT
    2026' -> '2026-11-04'; None if it is missing or in another form."""
    parts = (value or "").split()
    if len(parts) < 6:
        return None
    try:
        day = datetime.strptime(f"{parts[2]} {parts[1]} {parts[-1]}", "%d %b %Y")
    except ValueError:
        return None
    return day.strftime("%Y-%m-%d")


class _EBIIndexInfo(BaseModel):
    """One fact about a domain's index, e.g. its release version."""

    name: str
    value: str | None = None


class _EBIFieldOption(BaseModel):
    name: str
    value: str | None = None  # some options have no value


class _EBIFieldInfo(BaseModel):
    """One field of a domain, as EBI Search describes it."""

    id: str
    name: str | None = None
    description: str | None = None
    options: list[_EBIFieldOption] = []

    def describes_entries(self) -> bool:
        """Retrievable, and not a cross-reference list or an internal field."""
        options = {option.name: option.value for option in self.options}
        return (
            options.get("retrievable") == "true"
            and options.get("type") != "XREF"
            and self.id not in _SKIPPED_FIELDS
            and not self.id.startswith("$")
        )

    def is_searchable(self) -> bool:
        return any(
            option.name == "searchable" and option.value == "true"
            for option in self.options
        )

    def is_xref(self) -> bool:
        return any(
            option.name == "type" and option.value == "XREF" for option in self.options
        )


class _EBICatalogueNode(BaseModel):
    """One node of EBI Search's domain list, as EBI Search sends it."""

    id: str
    name: str | None = None
    description: str | None = None
    fieldInfos: list[_EBIFieldInfo] = []
    indexInfos: list[_EBIIndexInfo] = []
    subdomains: list[_EBICatalogueNode] = []


class _EBICatalogue(BaseModel):
    domains: list[_EBICatalogueNode]
