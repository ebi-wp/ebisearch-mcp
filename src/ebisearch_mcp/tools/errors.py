"""How a tool reports that it failed: a message for the AI, plus the cause.

The cause is machine-readable, in the result's `_meta` under CAUSE_KEY, so
whoever reads a result (the benchmarks, monitoring) never has to guess from
the wording whose fault a failure was: EBI Search's, the request's or this
server's, or that the server was busy (see EBISearchError.cause).
"""

from typing import Any

from mcp.types import CallToolResult, TextContent

from ebisearch_mcp.exceptions import EBISearchError

CAUSE_KEY = "ebisearch-mcp/cause"

# What the AI can do about each cause; {what} is "search" or "request".
_ADVICE = {
    "request": "Please adjust the {what} and try again.",
    "ebi_search": "EBI Search may be busy; try again in a moment.",
    "server": "This is a problem on the server side, not with the {what}.",
    "busy": "Try again in a moment.",
}


def tool_error(
    exc: EBISearchError, details: dict[str, Any], what: str = "request"
) -> CallToolResult:
    """The tool's answer when `exc` stopped it, with the cause for the log too."""
    details["outcome"] = "error"
    details["error_type"] = type(exc).__name__
    details["cause"] = exc.cause
    text = f"{exc} {_ADVICE[exc.cause].format(what=what)}"
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        is_error=True,
        _meta={CAUSE_KEY: exc.cause},
    )
