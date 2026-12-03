"""The answer of ebi_ebisearch_get_instructions: how to use the tools, and
optionally what one domain can be searched by (guidelines §4.3)."""

from pydantic import BaseModel, Field

from ebisearch_mcp.models.source import (
    STATUS_DESCRIPTION,
    DomainRelease,
    Source,
    Status,
)


class DomainHelp(BaseModel):
    """How to search one domain, from EBI Search's own description of it."""

    domain: str = Field(description="Domain ID, e.g. 'uniprot'.")
    domain_name: str = Field(description="Readable name, e.g. 'UniProtKB'.")
    description: str | None = Field(description="What the domain contains.")
    search_fields: dict[str, str] = Field(
        description="Fields a search can name in this domain, with EBI Search's "
        "description of each, e.g. 'author:smith'. Names are case-sensitive."
    )
    cross_reference_fields: list[str] = Field(
        description="Other databases a search can name to find this domain's "
        "entries linked to one of their IDs, e.g. 'TAXONOMY:9606'."
    )
    entry_fields: dict[str, str] = Field(
        description="Fields each entry has in answers, with their descriptions."
    )
    release: DomainRelease | None = Field(
        description="Which release of the domain's data EBI Search has, and the "
        "database's home page; null when EBI Search gives none."
    )


class InstructionsResult(BaseModel):
    """How to use the EBI Search tools."""

    status: Status = Field(
        default="ok",
        description=STATUS_DESCRIPTION.format(
            missing="the domain's details, when EBI Search's list of domains is "
            "unavailable (see `notes`)"
        ),
    )
    guide: str = Field(description="How to use the tools, in order.")
    domain: str | None = Field(
        default=None, description="The domain asked about, if any."
    )
    domain_help: DomainHelp | None = Field(
        default=None,
        description="How to search the domain asked about; null if none was asked "
        "about, or its details are unavailable right now.",
    )
    notes: list[str] = Field(
        default=[], description="Anything else to know about this answer."
    )
    source: Source = Field(
        default_factory=Source.now,
        description="Where this answer came from, and when.",
    )

    def is_partial(self) -> bool:
        """Whether a domain was asked about but its details are missing."""
        return self.domain is not None and self.domain_help is None
