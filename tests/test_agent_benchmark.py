"""Checks the agent benchmark's own logic. No AI or EBI Search is called."""

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).parent.parent / "benchmarks" / "agent" / "run_agent.py"
spec = importlib.util.spec_from_file_location("run_agent", SCRIPT)
assert spec is not None and spec.loader is not None
run_agent = importlib.util.module_from_spec(spec)
sys.modules["run_agent"] = run_agent
spec.loader.exec_module(run_agent)


def record(
    passed: bool | None,
    tool_outputs: list[str] | None = None,
    question: str = "Q1",
    setup: str = "with_tools",
) -> dict[str, Any]:
    return {
        "question": question,
        "setup": setup,
        "passed": passed,
        "tool_outputs": tool_outputs or [],
    }


def test_a_passed_answer_counts_even_if_ebi_search_was_slow() -> None:
    slow = ["EBI Search did not answer in time. Hits could not be counted."]

    assert run_agent.classify(record(True, slow)) == "pass"


def test_a_failed_answer_is_not_counted_when_ebi_search_was_down() -> None:
    down = ['{"failures": [{"reason": "EBI Search did not answer in time."}]}']

    assert run_agent.classify(record(False, down)) == "not_counted"


def test_a_failed_answer_with_working_tools_is_a_fail() -> None:
    assert run_agent.classify(record(False, ['{"entries": []}'])) == "fail"
    assert run_agent.classify(record(False, setup="without_tools")) == "fail"


def test_a_run_that_did_not_finish_is_an_error() -> None:
    assert run_agent.classify(record(None)) == "error"


def test_totals_and_report_count_only_counted_answers() -> None:
    runs = [
        record(True) | {"result": "pass"},
        record(False) | {"result": "not_counted"},
        record(False, setup="without_tools") | {"result": "fail"},
    ]

    totals = run_agent.totals(runs)
    report = run_agent.report(runs)

    assert totals["with_tools"] == {"pass": 1, "fail": 0, "not_counted": 1, "error": 0}
    assert totals["without_tools"]["fail"] == 1
    assert "1 of 1 (1 not counted)" in report
    assert "0 of 1" in report


def test_questions_can_be_chosen_by_id() -> None:
    questions = run_agent.load_questions("Q7, Q1")

    assert [question["id"] for question in questions] == ["Q1", "Q7"]
    with pytest.raises(SystemExit, match="Q99"):
        run_agent.load_questions("Q1,Q99")
