"""Checks how the conformance runner sorts each tool check: a failure is only
counted against our tools when it was our tools' fault. No server is run."""

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

RUNNER = (
    Path(__file__).parent.parent
    / "benchmarks"
    / "levels"
    / "protocol"
    / "run_conformance.py"
)
spec = importlib.util.spec_from_file_location("run_conformance", RUNNER)
assert spec is not None and spec.loader is not None
run_conformance = importlib.util.module_from_spec(spec)
sys.modules["run_conformance"] = run_conformance
spec.loader.exec_module(run_conformance)


def check(got: str, causes: list[Any] | None = None, **more: Any) -> dict[str, Any]:
    return {"got": got, "message": None, "causes": causes or [], **more}


@pytest.mark.parametrize(
    ("result", "expected", "outcome"),
    [
        # What the check expected: passed.
        (check("answer"), "answer", "passed"),
        (check("error", ["request"]), "error", "passed"),
        # The call ended without a reply from our server.
        (check("exception"), "answer", "no_reply"),
        # Our server says EBI Search failed: not our tools' fault.
        (check("error", ["ebi_search"]), "answer", "ebi_search"),
        (check("partial", ["ebi_search"], failures=["..."]), "answer", "ebi_search"),
        # Our server says it was its own fault, or the request's: ours.
        (check("error", ["server"]), "answer", "ours"),
        (check("partial", ["ebi_search", "request"], failures=[]), "answer", "ours"),
        # A good call that found nothing, or an error with no cause: ours.
        (check("empty"), "answer", "ours"),
        (check("error"), "answer", "ours"),
    ],
)
def test_each_check_is_counted_against_whoever_was_at_fault(
    result: dict[str, Any], expected: str, outcome: str
) -> None:
    assert run_conformance._outcome(result, expected) == outcome


def test_servers_before_the_cause_tag_are_recognised_by_their_message() -> None:
    old = check("error", message="EBI Search did not answer in time. Try again.")

    assert run_conformance._outcome(old, "answer") == "ebi_search"
