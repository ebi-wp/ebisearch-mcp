"""How a tool reports that it failed: a message for the AI, the cause and a code.

Both are machine-readable, in the result's `_meta`, so whoever reads a result
(clients, the benchmarks, monitoring) never has to guess from the wording:
- the cause (CAUSE_KEY) says whose fault the failure was: EBI Search's, the
  request's or this server's, or that the server was busy;
- the code (CODE_KEY) says exactly what went wrong, e.g. "invalid_arguments"
  or "ebi_search_timeout", as the guidelines (§6) require.
See EBISearchError.cause and EBISearchError.code.
"""

from typing import Any

from mcp.types import CallToolResult, TextContent

from ebisearch_mcp.exceptions import EBISearchError

CAUSE_KEY = "ebisearch-mcp/cause"
CODE_KEY = "ebisearch-mcp/code"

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
    details["code"] = exc.code
    text = f"{exc} {_ADVICE[exc.cause].format(what=what)}"
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        is_error=True,
        _meta={CAUSE_KEY: exc.cause, CODE_KEY: exc.code},
    )
