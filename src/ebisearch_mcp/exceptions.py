"""Problems that can happen when talking to EBI Search.

Contains no MCP code: the tools decide how each problem is explained to the AI.
Each kind of problem says whose fault it is (`cause`), once, here; tools and
results pass it on, so a failure is never blamed on the wrong side.
"""

from typing import ClassVar, Literal

# "ebi_search": EBI Search failed or was too slow; "request": the request was
# invalid; "server": this server could not handle EBI Search's answer; "busy":
# this server turned the request away to protect EBI Search.
Cause = Literal["ebi_search", "request", "server", "busy"]


class EBISearchError(Exception):
    """Something went wrong with an EBI Search request."""

    cause: ClassVar[Cause] = "server"


class InvalidQueryError(EBISearchError):
    """The search text is empty, too long, or rejected by EBI Search."""

    cause: ClassVar[Cause] = "request"


class EBISearchUnavailableError(EBISearchError):
    """EBI Search could not be reached, had a server error or was too slow."""

    cause: ClassVar[Cause] = "ebi_search"


class ServerBusyError(EBISearchUnavailableError):
    """Too many requests were waiting for EBI Search, so this one was not sent."""

    cause: ClassVar[Cause] = "busy"


class EBISearchTimeoutError(EBISearchUnavailableError):
    """EBI Search did not answer in time."""


class UnexpectedResponseError(EBISearchError):
    """EBI Search answered, but not in the expected format or size."""


class ResponseTooLargeError(UnexpectedResponseError):
    """EBI Search's answer was larger than allowed."""
