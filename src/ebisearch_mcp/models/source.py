"""Where a tool's answer came from: added to every tool's result.

Each entry already says which domain it is from and links to it. This block
says the same for the answer as a whole: which service, under which terms of
use, when, and which version of this server, so an answer can be traced and
compared later.
"""

from datetime import UTC, datetime
from typing import Literal, Self

from pydantic import BaseModel, Field

from ebisearch_mcp.observability import VERSION, call_timing

EBI_SEARCH_NAME = "EBI Search"
EBI_SEARCH_URL = "https://www.ebi.ac.uk/ebisearch/"
EBI_TERMS_OF_USE_URL = "https://www.ebi.ac.uk/about/terms-of-use/"

# Whether an answer is complete (guidelines §5.2). Calls where nothing worked
# are errors instead, never an answer (see docs/outcomes.md).
Status = Literal["ok", "partial"]
STATUS_DESCRIPTION = (
    "'ok' when everything asked for is answered; 'partial' when part is missing "
    "from this answer: {missing}. Read those before answering."
)


class Timing(BaseModel):
    """How long the server took to answer, and how much of that was EBI Search
    and waiting in the server's queue."""

    server_ms: int = Field(description="Milliseconds this server took to answer.")
    ebi_search_ms: int = Field(
        description="Milliseconds of that spent waiting for EBI Search. "
        "0 when the answer came from the server's cache."
    )
    queue_ms: int = Field(
        description="Milliseconds spent only waiting in this server's queue for a "
        "turn to ask EBI Search, when it was busy; the rest is this server's own work.",
    )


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
    timing: Timing | None = Field(
        default=None,
        description="How long this answer took, for monitoring the server's speed; "
        "not needed to answer the question.",
    )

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


def with_timing[Result: BaseModel](result: Result) -> Result:
    """A copy of a tool's result with the timing of the tool call in progress,
    and its status worked out from what it now contains.

    A copy, because results are cached and shared between calls. The status is
    set here, last, as results are still added to after they are built.
    """
    source = result.source.model_copy(  # type: ignore[attr-defined]
        update={"timing": Timing(**call_timing()._asdict())}
    )
    status: Status = "partial" if result.is_partial() else "ok"  # type: ignore[attr-defined]
    return result.model_copy(update={"source": source, "status": status})
