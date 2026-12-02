"""Tests for the logging in observability.py."""

import json
import logging
import time

import pytest

from ebisearch_mcp.config import Settings
from ebisearch_mcp.observability import (
    VERSION,
    JsonFormatter,
    call_timing,
    log_tool_call,
    outcome_of,
    setup_logging,
    waiting_for_ebi_search,
    waiting_in_queue,
)


def test_log_lines_are_json_with_environment_and_version() -> None:
    record = logging.makeLogRecord(
        {"name": "test", "levelname": "INFO", "msg": "hello", "extra_field": 42}
    )

    line = json.loads(JsonFormatter("test").format(record))

    assert line["message"] == "hello"
    assert line["environment"] == "test"
    assert line["version"] == VERSION
    assert line["extra_field"] == 42


def test_successful_tool_call_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="ebisearch_mcp"):
        with log_tool_call("some_tool", query="brca1") as details:
            details["result_count"] = 3

    [record] = caplog.records
    assert record.levelno == logging.INFO
    assert record.tool == "some_tool"
    assert record.arguments == {"query_length": 5, "query_fields": []}
    assert record.outcome == "success"
    assert record.result_count == 3
    assert record.duration_ms >= 0


def test_failed_tool_call_is_logged_and_the_error_still_raised(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger="ebisearch_mcp"):
        with pytest.raises(TimeoutError):
            with log_tool_call("some_tool", query="brca1"):
                raise TimeoutError("EBI Search was too slow")

    [record] = caplog.records
    assert record.levelno == logging.WARNING
    assert record.outcome == "error"
    assert record.error_type == "TimeoutError"


def test_a_tool_call_where_parts_failed_is_logged_with_its_outcome(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger="ebisearch_mcp"):
        with log_tool_call("some_tool", query="brca1") as details:
            details["outcome"] = "partial"

    [record] = caplog.records
    assert record.levelno == logging.WARNING
    assert record.outcome == "partial"


@pytest.mark.parametrize(
    ("succeeded", "failed", "outcome"),
    [(3, 0, "success"), (0, 0, "success"), (2, 1, "partial"), (0, 2, "failed")],
)
def test_outcome_of_a_call_made_of_parts(
    succeeded: int, failed: int, outcome: str
) -> None:
    assert outcome_of(succeeded, failed) == outcome


def test_time_waiting_for_ebi_search_is_measured_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger="ebisearch_mcp"):
        with log_tool_call("some_tool"):
            with waiting_for_ebi_search():
                time.sleep(0.05)
            server_ms, ebi_search_ms, _ = call_timing()

    assert 50 <= ebi_search_ms <= server_ms
    [record] = caplog.records
    assert record.ebi_search_ms >= 50


def test_overlapping_waits_for_ebi_search_count_once() -> None:
    # As when several domains are searched at the same time.
    with log_tool_call("some_tool"):
        with waiting_for_ebi_search(), waiting_for_ebi_search():
            time.sleep(0.05)
        ebi_search_ms = call_timing().ebi_search_ms

    assert 50 <= ebi_search_ms < 100


def test_outside_a_tool_call_nothing_is_timed() -> None:
    with waiting_for_ebi_search():
        pass

    assert call_timing() == (0, 0, 0)


def test_time_waiting_in_the_queue_is_measured_apart_from_ebi_search(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # As when the server is busy: wait for a turn, then ask EBI Search.
    with caplog.at_level(logging.INFO, logger="ebisearch_mcp"):
        with log_tool_call("some_tool"):
            with waiting_in_queue():
                time.sleep(0.05)
            with waiting_for_ebi_search():
                time.sleep(0.05)
            timing = call_timing()

    assert 50 <= timing.queue_ms < 100
    assert 50 <= timing.ebi_search_ms < 100
    # Each is rounded to the nearest millisecond on its own, so the parts can
    # add up to 1 ms more than the whole.
    assert timing.queue_ms + timing.ebi_search_ms <= timing.server_ms + 1
    [record] = caplog.records
    assert record.queue_ms >= 50


def test_queueing_while_another_request_waits_for_ebi_search_counts_once() -> None:
    # As when several domains are searched at once: one is answered by EBI
    # Search while another waits for its turn; that time is EBI Search's.
    with log_tool_call("some_tool"):
        with waiting_for_ebi_search(), waiting_in_queue():
            time.sleep(0.05)
        timing = call_timing()

    assert 50 <= timing.ebi_search_ms < 100
    assert timing.queue_ms == 0


def test_search_text_is_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    # It can contain people's names (guidelines §9.4: no personal data in
    # logs). Its length and the fields it names are kept; IDs and domains too.
    query = "AUTHORS:Hermjakob AND title:proteomics"
    with caplog.at_level(logging.INFO, logger="ebisearch_mcp"):
        with log_tool_call("some_tool", query=query, domains=["europepmc"]):
            pass

    [record] = caplog.records
    assert record.arguments == {
        "query_length": len(query),
        "query_fields": ["AUTHORS", "title"],
        "domains": ["europepmc"],
    }
    assert "Hermjakob" not in json.dumps(JsonFormatter("test").format(record))


@pytest.mark.parametrize("level", ["DEBUG", "INFO"])
def test_request_addresses_with_search_text_are_never_logged(level: str) -> None:
    # The HTTP library logs each request's address, search text included.
    setup_logging(Settings(log_level=level))

    for name in ("httpx2", "httpcore2"):
        assert not logging.getLogger(name).isEnabledFor(logging.INFO)
    assert logging.getLogger("httpx2").isEnabledFor(logging.WARNING)
