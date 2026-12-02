"""Logging for the ebisearch-mcp server.

Every log line is one JSON object on stderr, tagged with the environment and
version, so logs from dev, test and prod stay distinguishable. stderr is used
because stdout carries the MCP messages themselves in stdio mode.
"""

import asyncio
import json
import logging
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib.metadata import version
from typing import Any, NamedTuple

from ebisearch_mcp.config import Settings
from ebisearch_mcp.helpers.query import query_fields

VERSION = version("ebisearch-mcp")

logger = logging.getLogger("ebisearch_mcp")


@dataclass
class _ToolCall:
    """The tool call in progress: when it started, when each of its requests
    to EBI Search started and ended, and when each request waited in this
    server's queue for its turn, so its time can be split between EBI Search,
    the queue and this server's own work."""

    started: float
    ebi_search: list[tuple[float, float]] = field(default_factory=list)
    queue: list[tuple[float, float]] = field(default_factory=list)


_TOOL_CALL: ContextVar[_ToolCall | None] = ContextVar("tool_call", default=None)


class CallTiming(NamedTuple):
    """How long a tool call took, in milliseconds, and the parts of that time
    spent waiting for EBI Search and waiting in this server's queue."""

    server_ms: int
    ebi_search_ms: int
    queue_ms: int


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


# Loggers whose routine messages would contain search text.
_QUIET_LOGGERS = ("httpx2", "httpcore2")


def setup_logging(settings: Settings) -> None:
    """Send all logs, including the MCP SDK's own, to stderr as JSON.

    Call this before creating the server, so the SDK uses this setup too.
    """
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter(settings.environment))
    logging.basicConfig(level=settings.log_level, handlers=[handler], force=True)
    # The HTTP library logs the address of every request to EBI Search, which
    # contains the search text, and that can contain people's names (guidelines
    # §9.4). Only its warnings and errors are logged, at any log level.
    for name in _QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


@contextmanager
def waiting_for_ebi_search() -> Iterator[None]:
    """Count the time inside as waiting for EBI Search, in the tool call in progress."""
    with _timed("ebi_search"):
        yield


@contextmanager
def waiting_in_queue() -> Iterator[None]:
    """Count the time inside as waiting in this server's queue for a turn to
    send a request to EBI Search (see MAX_CONCURRENT_REQUESTS)."""
    with _timed("queue"):
        yield


@contextmanager
def _timed(kind: str) -> Iterator[None]:
    call = _TOOL_CALL.get()
    started = time.perf_counter()
    try:
        yield
    finally:
        if call is not None:
            getattr(call, kind).append((started, time.perf_counter()))


def call_timing() -> CallTiming:
    """The tool call in progress so far: its milliseconds, how many of them
    were spent waiting for EBI Search, and how many only waiting in this
    server's queue. Requests sent at the same time (e.g. to several domains)
    count once, as the time they overlap is waited only once; while one
    request waits for EBI Search, others queueing are not counted again."""
    call = _TOOL_CALL.get()
    if call is None:
        return CallTiming(0, 0, 0)
    ebi_search = _merged(call.ebi_search)
    queue = _merged(call.queue)
    queue_only = _length(queue) - _overlap(queue, ebi_search)
    return CallTiming(
        server_ms=round((time.perf_counter() - call.started) * 1000),
        ebi_search_ms=round(_length(ebi_search) * 1000),
        queue_ms=round(queue_only * 1000),
    )


def _merged(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The same time spans, with overlapping ones joined into one."""
    merged: list[tuple[float, float]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _length(spans: list[tuple[float, float]]) -> float:
    return sum(end - start for start, end in spans)


def _overlap(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> float:
    """How long two lists of merged time spans overlap."""
    return sum(
        max(0.0, min(a_end, b_end) - max(a_start, b_start))
        for a_start, a_end in a
        for b_start, b_end in b
    )


def outcome_of(succeeded: int, failed: int) -> str:
    """The outcome of a call made of several parts (domains, entries): "partial"
    when some parts failed, "failed" when all did."""
    if not failed:
        return "success"
    return "partial" if succeeded else "failed"


def loggable(arguments: dict[str, Any]) -> dict[str, Any]:
    """A tool call's arguments, safe to log: the search text is replaced by its
    length and the field names it uses, as it can contain people's names
    (guidelines §9.4: no personal data in logs). IDs and domains are kept."""
    safe = dict(arguments)
    query = safe.pop("query", None)
    if isinstance(query, str):
        return {"query_length": len(query), "query_fields": query_fields(query), **safe}
    if query is not None:
        safe["query_length"] = None  # not text: wrong input, never logged either
    return safe


@contextmanager
def log_tool_call(tool: str, **arguments: Any) -> Iterator[dict[str, Any]]:
    """Log one line per tool call: what was asked, the outcome and how long it took.

    The tool can add details about its result to the dictionary it receives,
    and set "outcome" there (see `outcome_of`) when parts of the call failed,
    or "arguments" when they could not be passed as keywords. The arguments are
    logged without the search text (see `loggable`).
    """
    details: dict[str, Any] = {}
    outcome = "success"
    start = time.perf_counter()
    token = _TOOL_CALL.set(_ToolCall(start))
    try:
        yield details
        outcome = details.pop("outcome", outcome)
    except asyncio.CancelledError:
        # The caller hung up before the answer (see server.StopWhenCallerLeaves).
        outcome = "cancelled"
        raise
    except Exception as exc:
        outcome = "error"
        details["error_type"] = type(exc).__name__
        raise
    finally:
        timing = call_timing()
        _TOOL_CALL.reset(token)
        logged = loggable(details.pop("arguments", arguments))
        logger.log(
            logging.INFO if outcome == "success" else logging.WARNING,
            "tool call",
            extra={
                "tool": tool,
                "arguments": logged,
                "outcome": outcome,
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                "ebi_search_ms": timing.ebi_search_ms,
                "queue_ms": timing.queue_ms,
                **details,
            },
        )
