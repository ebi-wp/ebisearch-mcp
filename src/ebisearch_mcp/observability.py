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
from datetime import UTC, datetime
from importlib.metadata import version
from typing import Any

from ebisearch_mcp.config import Settings

VERSION = version("ebisearch-mcp")

logger = logging.getLogger("ebisearch_mcp")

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
    try:
        yield details
        outcome = details.pop("outcome", outcome)
    except Exception as exc:
        outcome = "error"
        details["error_type"] = type(exc).__name__
        raise
    finally:
        logger.log(
            logging.INFO if outcome == "success" else logging.WARNING,
            "tool call",
            extra={
                "tool": tool,
                "arguments": arguments,
                "outcome": outcome,
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                **details,
            },
        )
