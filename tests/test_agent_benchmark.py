"""Checks the agent benchmark's own logic. No AI or EBI Search is called."""

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

AGENT = Path(__file__).parent.parent / "benchmarks" / "levels" / "agent"


def load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, AGENT / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


run_agent = load("run_agent")
marking = load("marking")


def record(
    passed: bool | None,
    tool_outputs: list[str] | None = None,
    question: str = "Q1",
    setup: str = "with_tools",
    outcome: str | None = None,
) -> dict[str, Any]:
    return {
        "question": question,
        "setup": setup,
        "passed": passed,
        "outcome": outcome,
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


def test_saying_it_does_not_know_is_kept_apart_from_a_wrong_answer() -> None:
    assert run_agent.classify(record(False, outcome="not_attempted")) == (
        "not_attempted"
    )
    assert run_agent.classify(record(False, outcome="incorrect")) == "fail"


def test_a_run_that_did_not_finish_is_an_error() -> None:
    assert run_agent.classify(record(None)) == "error"


def test_totals_and_report_count_only_counted_answers() -> None:
    runs = [
        record(True) | {"result": "pass"},
        record(False) | {"result": "not_counted"},
        record(False, setup="without_tools") | {"result": "fail"},
        record(False, setup="without_tools") | {"result": "not_attempted"},
    ]

    totals = run_agent.totals(runs)
    report = run_agent.report(runs)

    assert totals["with_tools"] == {
        "pass": 1,
        "fail": 0,
        "not_attempted": 0,
        "not_counted": 1,
        "error": 0,
    }
    assert totals["without_tools"]["fail"] == 1
    assert totals["without_tools"]["not_attempted"] == 1
    assert "1 of 1 (1 not counted)" in report
    assert "0 of 2 (1 not attempted)" in report


def test_questions_can_be_chosen_by_id() -> None:
    questions = run_agent.load_questions("Q7, Q1")

    assert [question["id"] for question in questions] == ["Q1", "Q7"]
    with pytest.raises(SystemExit, match="Q99"):
        run_agent.load_questions("Q1,Q99")


# ---------- Marking ----------


def question(**changes: Any) -> dict[str, Any]:
    return {
        "type": "simple",
        "expected_ids": ["P42212"],
        "ids_needed": "all",
        "pass_rule": "Names P42212.",
        "reference_answer": "GFP is UniProt P42212.",
    } | changes


def test_questions_with_ids_are_marked_by_code_and_the_rest_by_the_judge() -> None:
    assert marking.marked_by(question()) == "code"
    assert marking.marked_by(question(expected_ids=[])) == "judge"
    # Listing IDs is not enough when the answer has to be read, e.g. which species.
    assert marking.marked_by(question(type="ambiguous_organism")) == "judge"


def test_ids_are_found_whatever_their_letter_case_but_not_inside_longer_ids() -> None:
    answer = "PDB 1EMA shows GFP (UniProt p42212); see also P042121."

    assert marking.ids_found(answer, ["1ema", "P42212"]) == ["1ema", "P42212"]
    assert marking.ids_found(answer, ["P04212"]) == []
    assert marking.ids_found("CHEBI:15377 is water", ["CHEBI:15377"]) == ["CHEBI:15377"]


def test_all_ids_are_needed_unless_the_question_lists_alternatives() -> None:
    both = question(expected_ids=["P68871", "P69905"])

    assert not marking.ids_are_enough(both, ["P68871"])
    assert marking.ids_are_enough(both, ["P68871", "P69905"])
    assert marking.ids_are_enough(both | {"ids_needed": "any"}, ["P68871"])
    assert not marking.ids_are_enough(both | {"ids_needed": "any"}, [])


def test_the_judge_is_told_the_date_and_to_mark_meaning() -> None:
    instructions = marking.judge_instructions("2026-11-18")

    assert "Today's date is 2026-11-18" in instructions
    assert "not the exact wording" in instructions
    assert "is not the same as saying that nothing was found" in instructions
    assert "GRADE: $LETTER" in instructions


def test_a_wrong_answer_is_only_asked_whether_it_was_attempted() -> None:
    criterion = marking.attempt_criterion(
        question(expected_ids=["PF00097", "PF00533"]), ["PF00097"]
    )

    assert "does not name PF00533" in criterion
    assert "Do not grade C" in criterion


def test_saying_nothing_exists_without_searching_is_not_an_answer() -> None:
    nothing = question(type="no_results", expected_ids=[])

    assert marking.skipped_search(nothing, searched=False)
    assert not marking.skipped_search(nothing, searched=True)
    # Other questions may be answered without a search, e.g. "What is DNA?".
    assert not marking.skipped_search(question(type="general_knowledge"), False)


def test_tool_outputs_say_what_reached_ebi_search_and_what_was_rate_limited() -> None:
    outputs = [
        '{"source": {"timing": {"server_ms": 900, "ebi_search_ms": 880}}}',
        '{"source": {"timing": {"server_ms": 2, "ebi_search_ms": 0}}}',  # from memory
        "Too many calls from your address: at most 30 tool calls a minute.",
    ]

    assert run_agent.from_tool_outputs(outputs) == {
        "tool_results_reaching_ebi_search": 1,
        "rate_limited": 1,
    }


def test_completeness_is_the_share_of_expected_ids_named() -> None:
    question = {"expected_ids": ["P04637", "P38398"]}
    checked = record(False) | {"marked_by": "code", "ids_found": ["P04637"]}

    assert run_agent.completeness(checked, question) == 0.5
    # Not measurable: no expected IDs, or marked by the judge.
    assert run_agent.completeness(checked, {"expected_ids": []}) is None
    assert run_agent.completeness(checked | {"marked_by": "judge"}, question) is None


def test_the_wg_measures_count_every_scheduled_answer() -> None:
    runs = [
        record(True)
        | {
            "result": "pass",
            "tokens": 1000,
            "tool_calls": 3,
            "seconds": 20,
            "completeness": 1.0,
        },
        record(False)
        | {
            "result": "fail",
            "tokens": 3000,
            "tool_calls": 5,
            "seconds": 40,
            "completeness": 0.5,
            "tool_errors": 1,
        },
        record(None)
        | {"result": "error", "tokens": 0, "seconds": 0, "limit_hit": "message"},
    ]

    with_tools = run_agent.measures(runs)["with_tools"]

    assert with_tools["success"] == {"passed": 1, "scheduled": 3, "percent": 33.3}
    assert with_tools["completeness"] == {"answers_checked": 2, "average": 0.75}
    assert with_tools["efficiency"]["tokens_per_pass"] == 4000
    assert with_tools["efficiency"]["tool_calls"] == 8
    assert with_tools["time_seconds"]["limits_hit"] == 1
    assert with_tools["time_seconds"]["errors"] == 1
    assert with_tools["service_impact"]["tool_errors"] == 1
    assert run_agent.measures(runs)["without_tools"]["success"]["percent"] is None


def test_being_rate_limited_is_not_counted_against_the_tools() -> None:
    refused = ["Too many calls from your address: at most 30 tool calls a minute."]

    assert run_agent.classify(record(False, refused)) == "not_counted"
