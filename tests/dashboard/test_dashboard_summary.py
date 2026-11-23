"""Part 3: the summary the page shows, traceable to its files."""

from datetime import UTC, datetime

from dashboard_factories import QUESTIONS, agent, conformance, load, result_file, speed

from benchmarks.dashboard.results import check_all
from benchmarks.dashboard.summary import Dashboard, summarise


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

    assert not row.ok
    assert (row.scenarios_passed, row.scenarios_expected_to_fail) == (1, 1)
    assert (row.tool_checks_passed, row.tool_checks) == (1, 2)
    assert row.problems == ["tool check: ebisearch_multi_search"]


def test_speed_points_are_per_tool_and_call_with_unmeasured_parts_unknown() -> None:
    dashboard = build(
        result_file("speed", speed("2026-11-18T12:11Z", queue=False)),
        result_file("speed", speed("2026-11-23T07:50Z")),
    )

    old, new = dashboard.speed["global_search"]["first"]
    assert set(dashboard.speed["global_search"]) == {"first", "repeat"}
    assert (new.p50, new.p95) == (700, 1800)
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


def test_tiles_show_the_latest_result_at_each_level_prod_first() -> None:
    newer_on_dev = conformance(
        "2026-11-24T09:00Z", server_url="https://wwwdev.ebi.ac.uk/x"
    )
    dashboard = build(
        result_file("conformance", conformance("2026-11-23T07:21Z")),
        result_file("conformance", newer_on_dev),
        result_file("speed", speed()),
        result_file("load", load()),
        result_file("agent", agent()),
    )

    tiles = {tile.title: tile for tile in dashboard.tiles}
    assert tiles["Conformance"].meta.environment == "prod"
    assert tiles["Global search, typical first answer"].value == "0.7 s"
    assert tiles["Load test (real)"].value == "Passed"
    assert tiles["Answers passed with our tools"].value == "100%"


def test_an_empty_dashboard_still_builds() -> None:
    dashboard = build()

    assert dashboard.tiles == []
    assert dashboard.speed == {}
