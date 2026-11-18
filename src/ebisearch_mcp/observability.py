"""Logging for the ebisearch-mcp server.

Every log line is one JSON object on stderr, tagged with the environment and
version, so logs from dev, test and prod stay distinguishable. stderr is used
because stdout carries the MCP messages themselves in stdio mode.
"""

import json
import logging
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from importlib.metadata import version
from typing import Any

from ebisearch_mcp.config import Settings

VERSION = version("ebisearch-mcp")

logger = logging.getLogger("ebisearch_mcp")

# The tool call in progress: when it started, and when each of its requests to
# EBI Search started and ended, so its time can be split between EBI Search and
# this server.
_TOOL_CALL: ContextVar[tuple[float, list[tuple[float, float]]] | None] = ContextVar(
    "tool_call", default=None
)

# Fields every log record has; anything else was added through `extra=`.
# "color_message" is a terminal-colour copy of the message added by uvicorn.
_STANDARD_FIELDS = set(vars(logging.makeLogRecord({}))) | {
    "message",
    "asctime",
    "color_message",
}


class JsonFormatter(logging.Formatter):
    """Formats each log record as a single line of JSON."""

    def __init__(self, environment: str) -> None:
        super().__init__()
        self._environment = environment

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "environment": self._environment,
            "version": VERSION,
        }
        for key, value in vars(record).items():
            if key not in _STANDARD_FIELDS:
                entry[key] = value
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def setup_logging(settings: Settings) -> None:
    """Send all logs, including the MCP SDK's own, to stderr as JSON.

    Call this before creating the server, so the SDK uses this setup too.
    """
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter(settings.environment))
    logging.basicConfig(level=settings.log_level, handlers=[handler], force=True)


@contextmanager
def waiting_for_ebi_search() -> Iterator[None]:
    """Count the time inside as waiting for EBI Search, in the tool call in progress."""
    call = _TOOL_CALL.get()
    started = time.perf_counter()
    try:
        yield
    finally:
        if call is not None:
            call[1].append((started, time.perf_counter()))


def call_timing() -> tuple[int, int]:
    """The tool call in progress so far: its milliseconds, and how many of them
    were spent waiting for EBI Search. Requests sent at the same time (e.g. to
    several domains) count once, as the time they overlap is waited only once."""
    call = _TOOL_CALL.get()
    if call is None:
        return 0, 0
    started, requests = call
    waited, waited_until = 0.0, started
    for start, end in sorted(requests):
        if end > waited_until:
            waited += end - max(start, waited_until)
            waited_until = end
    return round((time.perf_counter() - started) * 1000), round(waited * 1000)


def outcome_of(succeeded: int, failed: int) -> str:
    """The outcome of a call made of several parts (domains, entries): "partial"
    when some parts failed, "failed" when all did."""
    if not failed:
        return "success"
    return "partial" if succeeded else "failed"


@contextmanager
def log_tool_call(tool: str, **arguments: Any) -> Iterator[dict[str, Any]]:
    """Log one line per tool call: what was asked, the outcome and how long it took.

    The tool can add details about its result to the dictionary it receives,
    and set "outcome" there (see `outcome_of`) when parts of the call failed.
    """
    details: dict[str, Any] = {}
    outcome = "success"
    start = time.perf_counter()
    token = _TOOL_CALL.set((start, []))
    try:
        yield details
        outcome = details.pop("outcome", outcome)
    except Exception as exc:
        outcome = "error"
        details["error_type"] = type(exc).__name__
        raise
    finally:
        ebi_search_ms = call_timing()[1]
        _TOOL_CALL.reset(token)
        logger.log(
            logging.INFO if outcome == "success" else logging.WARNING,
            "tool call",
            extra={
                "tool": tool,
                "arguments": arguments,
                "outcome": outcome,
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                "ebi_search_ms": ebi_search_ms,
                **details,
            },
        )
