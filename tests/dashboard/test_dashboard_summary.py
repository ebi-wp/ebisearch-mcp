"""Part 3: the summary the page shows, traceable to its files."""

from datetime import UTC, datetime

import pytest
from dashboard_factories import QUESTIONS, agent, conformance, load, result_file, speed

from benchmarks.dashboard.results import check_all
from benchmarks.dashboard.summary import Dashboard, summarise, tool_name


def build(*files, questions: str | None = QUESTIONS) -> Dashboard:
    checked, warnings = check_all(list(files))
    return summarise(
        checked,
        warnings,
        questions_json=questions,
        sources={"kept": "main @ abc", "saved": "results @ def"},
        built_at=datetime(2026, 11, 24, tzinfo=UTC),
    )


def test_conformance_rows_count_scenarios_and_name_problems() -> None:
    failing = conformance(
        result="PROBLEMS FOUND",
        tool_checks=[
            {"tool": "ebisearch_global_search", "passed": True},
            {"tool": "ebisearch_multi_search", "passed": False},
        ],
    )

    [row] = build(result_file("conformance", failing)).conformance

    assert row.status == "problems"
    assert (row.scenarios_passed, row.scenarios_expected_to_fail) == (1, 1)
    assert (row.tool_checks_passed, row.tool_checks) == (1, 2)
    assert row.problems == ["get matching entries"]


def checks(*outcomes: dict) -> list[dict]:
    return [{"tool": "ebisearch_global_search", "passed": True}, *outcomes]


@pytest.mark.parametrize(
    ("tool_check", "status", "not_counted"),
    [
        # Recorded by the runner (since the cause tag).
        (
            {"tool": "t", "outcome": "ebi_search", "passed": None},
            "ebi_search",
            ["t: our server reported EBI Search unavailable"],
        ),
        (
            {"tool": "t", "outcome": "no_reply", "passed": None, "seconds": 2.1},
            "no_reply",
            ["t: no reply after 2.1 s"],
        ),
        # Saved before: not counted (None) was EBI Search being unavailable ...
        (
            {"tool": "t", "passed": None, "got": "error"},
            "ebi_search",
            ["t: our server reported EBI Search unavailable"],
        ),
        # ... and an exception (as on 23 Nov 2026, after 30.6 s) was no reply.
        (
            {"tool": "t", "passed": False, "got": "exception", "seconds": 30.6},
            "no_reply",
            ["t: no reply after 30.6 s"],
        ),
    ],
)
def test_checks_that_did_not_complete_are_never_shown_as_failed(
    tool_check: dict, status: str, not_counted: list[str]
) -> None:
    run = conformance(result="PROBLEMS FOUND", tool_checks=checks(tool_check))

    [row] = build(result_file("conformance", run)).conformance

    assert row.status == status
    assert row.problems == []
    assert row.not_counted == not_counted


def test_a_fault_of_ours_outweighs_one_that_is_not() -> None:
    run = conformance(
        tool_checks=checks(
            {"tool": "a", "outcome": "ebi_search", "passed": None},
            {"tool": "b", "outcome": "ours", "passed": False},
        )
    )

    [row] = build(result_file("conformance", run)).conformance

    assert row.status == "problems"
    assert row.problems == ["b"]


def test_speed_points_are_per_tool_and_call_with_unmeasured_parts_unknown() -> None:
    dashboard = build(
        result_file("speed", speed("2026-11-18T12:11Z", queue=False)),
        result_file("speed", speed("2026-11-23T07:50Z")),
    )

    # Saved as global_search, shown under its current name.
    old, new = dashboard.speed["get_matching_domains"]["first"]
    assert set(dashboard.speed["get_matching_domains"]) == {"first", "repeat"}
    assert (new.p50, new.p95) == (700, 1800)
    assert new.count == 10
    # Not measured before 0.24: unknown, never 0.
    assert old.parts["queue"] is None
    assert new.parts["queue"] == 0


def test_agent_pass_rates_follow_the_runners_rule() -> None:
    [row] = build(result_file("agent", agent())).agent

    # With tools: 1 pass, 1 not counted (EBI Search down) -> 1 of 1 counted.
    assert row.with_tools_rate == 1.0
    assert row.with_tools.not_counted == 1
    # Without tools: 1 fail, 1 did not know -> 0 of 2.
    assert row.without_tools_rate == 0.0
    rates = {t.question_type: (t.with_tools, t.without_tools) for t in row.by_type}
    assert rates == {"known_id": (1.0, 0.0), "recent_data": (None, 0.0)}


def test_question_types_are_optional() -> None:
    [row] = build(result_file("agent", agent()), questions=None).agent

    assert [t.question_type for t in row.by_type] == ["other"]


def test_load_rows_show_busy_answers_and_queue_time() -> None:
    [row] = build(result_file("load", load(busy=12))).load

    assert row.busy == 12
    assert row.queue is not None and row.queue.p95 == 5


def test_every_value_carries_its_date_version_environment_and_source() -> None:
    [row] = build(result_file("load", load())).load

    assert row.meta.server_version == "0.26.0"
    assert row.meta.environment == "dev"
    assert row.meta.source == "main @ abc1234: benchmarks/x/load.json"


def test_an_empty_dashboard_still_builds() -> None:
    dashboard = build()

    assert dashboard.conformance == [] and dashboard.agent == []
    assert dashboard.speed == {}


@pytest.mark.parametrize(
    "tool",
    [
        "ebi_ebisearch_get_matching_entries",
        "ebi_ebisearch_multi_search",
        "ebisearch_multi_search",
    ],
)
def test_tools_are_named_as_people_say_them_by_new_and_old_names(tool: str) -> None:
    # The tools were renamed twice in December 2026; saved results keep the
    # names they had, and are shown under the current one.
    assert tool_name(tool) == "get matching entries"
