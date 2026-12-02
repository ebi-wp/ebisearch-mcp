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

# Each kind of problem also has its own `code`, stable and machine-readable
# (guidelines §6), more precise than the cause. Clients may act on the codes,
# so changing one is a breaking change.


class EBISearchError(Exception):
    """Something went wrong with an EBI Search request."""

    cause: ClassVar[Cause] = "server"
    code: ClassVar[str] = "server_error"
    # Seconds to wait before trying again, when known (guidelines §6).
    retry_after: float | None = None


class InvalidQueryError(EBISearchError):
    """The search text is empty, too long, or rejected by EBI Search."""

    cause: ClassVar[Cause] = "request"
    code: ClassVar[str] = "invalid_request"


class InvalidArgumentsError(EBISearchError):
    """A tool was called with arguments that do not fit its input schema."""

    cause: ClassVar[Cause] = "request"
    code: ClassVar[str] = "invalid_arguments"


class UnknownToolError(EBISearchError):
    """A tool was called that this server does not have."""

    cause: ClassVar[Cause] = "request"
    code: ClassVar[str] = "unknown_tool"


class EntriesNotFoundError(EBISearchError):
    """None of the entry IDs asked for exist in the domain."""

    cause: ClassVar[Cause] = "request"
    code: ClassVar[str] = "not_found"


class AllFailedError(EBISearchError):
    """Every part of a call failed (every domain, or every entry), so there is
    no data at all. Its cause is the parts' cause when they agree; otherwise
    EBI Search's, if it failed any part, as trying again may then work."""

    cause: Cause = "ebi_search"
    code: ClassVar[str] = "all_failed"

    def __init__(self, message: str, causes: list[Cause]) -> None:
        super().__init__(message)
        if len(set(causes)) == 1:
            self.cause = causes[0]
        elif "ebi_search" not in causes:
            self.cause = causes[0]


class RateLimitedError(EBISearchError):
    """The caller made more tool calls in the last minute than allowed."""

    cause: ClassVar[Cause] = "request"
    code: ClassVar[str] = "rate_limited"

    def __init__(self, message: str, retry_after: float) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class EBISearchUnavailableError(EBISearchError):
    """EBI Search could not be reached, had a server error or was too slow."""

    cause: ClassVar[Cause] = "ebi_search"
    code: ClassVar[str] = "ebi_search_unavailable"


class ServerBusyError(EBISearchUnavailableError):
    """Too many requests were waiting for EBI Search, so this one was not sent."""

    cause: ClassVar[Cause] = "busy"
    code: ClassVar[str] = "server_busy"


class EBISearchRateLimitedError(EBISearchUnavailableError):
    """EBI Search answered "too many requests" (HTTP 429)."""

    code: ClassVar[str] = "ebi_search_rate_limited"

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class EBISearchTimeoutError(EBISearchUnavailableError):
    """EBI Search did not answer in time."""

    code: ClassVar[str] = "ebi_search_timeout"


class UnexpectedResponseError(EBISearchError):
    """EBI Search answered, but not in the expected format or size."""

    code: ClassVar[str] = "unexpected_response"


class ResponseTooLargeError(UnexpectedResponseError):
    """EBI Search's answer was larger than allowed."""

    code: ClassVar[str] = "response_too_large"
