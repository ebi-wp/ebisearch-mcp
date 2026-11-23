"""Part 2: each file is checked against its model; old formats still read."""

import pytest
from dashboard_factories import agent, conformance, load, result_file, speed

from benchmarks.dashboard.results import (
    AgentRun,
    LoadRun,
    SpeedRun,
    check,
    check_all,
    environment_of,
)


@pytest.mark.parametrize(
    ("url", "environment"),
    [
        ("https://www.ebi.ac.uk/ebisearch/mcp", "prod"),
        ("https://wwwint.ebi.ac.uk/ebisearch/mcp", "test"),
        ("https://wwwdev.ebi.ac.uk/ebisearch/mcp", "dev"),
        ("http://127.0.0.1:8123/mcp", "local"),
        (None, "local"),
        ("https://example.org/mcp", "other"),
    ],
)
def test_the_environment_comes_from_the_server_address(
    url: str | None, environment: str
) -> None:
    assert environment_of(url) == environment


def test_every_kind_is_read_into_its_model() -> None:
    for kind, data in [
        ("conformance", conformance()),
        ("speed", speed()),
        ("load", load()),
        ("agent", agent()),
    ]:
        checked = check(result_file(kind, data))
        assert checked.run.run_at.isoformat().startswith("20")
        assert checked.environment in ("prod", "dev")


def test_speed_results_from_before_the_queue_time_still_read() -> None:
    run = check(result_file("speed", speed(queue=False))).run

    assert isinstance(run, SpeedRun)
    assert "queue" not in run.times_ms["global_search_first"]


def test_load_results_from_before_busy_answers_leave_busy_unknown() -> None:
    data = load()
    del data["busy"]

    run = check(result_file("load", data)).run

    assert isinstance(run, LoadRun)
    assert run.busy is None


def test_agent_answers_are_read_from_the_runs_list() -> None:
    run = check(result_file("agent", agent())).run

    assert isinstance(run, AgentRun)
    assert [answer.result for answer in run.answers] == [
        "pass",
        "fail",
        "not_counted",
        "not_attempted",
    ]


def test_a_bad_file_is_skipped_with_a_warning_naming_it() -> None:
    old = conformance()
    del old["result"]
    files = [
        result_file("conformance", conformance(), path="good.json"),
        result_file("conformance", "{not json", path="broken.json"),
        result_file("conformance", old, path="old.json"),
    ]

    checked, warnings = check_all(files)

    assert [item.file.path for item in checked] == ["good.json"]
    assert len(warnings) == 2
    assert "broken.json" in warnings[0] and "not valid JSON" in warnings[0]
    assert "old.json" in warnings[1] and "result" in warnings[1]


def test_runs_come_out_oldest_first() -> None:
    files = [
        result_file("conformance", conformance("2026-11-23T07:21Z")),
        result_file("conformance", conformance("2026-11-18T12:07Z")),
    ]

    checked, _ = check_all(files)

    assert [item.run.run_at.day for item in checked] == [18, 23]
