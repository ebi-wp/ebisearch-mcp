"""Where a tool's answer came from: added to every tool's result.

Each entry already says which domain it is from and links to it. This block
says the same for the answer as a whole: which service, under which terms of
use, when, and which version of this server, so an answer can be traced and
compared later.
"""

from datetime import UTC, datetime
from typing import Self

from pydantic import BaseModel, Field

from ebisearch_mcp.observability import VERSION

EBI_SEARCH_NAME = "EBI Search"
EBI_SEARCH_URL = "https://www.ebi.ac.uk/ebisearch/"
EBI_TERMS_OF_USE_URL = "https://www.ebi.ac.uk/about/terms-of-use/"


class Source(BaseModel):
    """The service the data came from, and when."""

    name: str = Field(description="The service the data came from.")
    url: str = Field(description="Its website.")
    terms_of_use: str = Field(
        description="The rules for using the data, including how to credit it. "
        "Some databases have their own licence as well, which takes precedence."
    )
    retrieved_at: str = Field(
        description="When the data was fetched from it (UTC). Answers are kept "
        "for a short time, so this can be up to a minute before the call."
    )
    server_version: str = Field(description="Version of this MCP server.")

    @classmethod
    def now(cls) -> Self:
        """EBI Search, fetched now, by this version of the server."""
        return cls(
            name=EBI_SEARCH_NAME,
            url=EBI_SEARCH_URL,
            terms_of_use=EBI_TERMS_OF_USE_URL,
            retrieved_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            server_version=VERSION,
        )
