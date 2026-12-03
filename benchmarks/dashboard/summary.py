"""Part 3: turning the checked runs into what the page shows.

Pure functions, no files or Git: the summary is a typed model, written into the
page as data; how it is shown (headline tiles, charts, tables) is the page's
job (web/dashboard.js). Every value carries `Meta` (date, server version, environment,
source file), so anything on the page can be traced back to its file.
"""

import json
from collections import defaultdict
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from benchmarks.dashboard.results import (
    AgentRun,
    Checked,
    ConformanceRun,
    Environment,
    LoadRun,
    SpeedRun,
    Stats,
    ToolCheck,
)

# Parts of each request's time, as the speed and load tests split it.
PARTS = ("ebi_search", "queue", "our_server", "network")
# The agent runner's own rule: answers counted towards the pass rate.
COUNTED = ("pass", "fail", "not_attempted")
SETUPS = ("with_tools", "without_tools")


class Meta(BaseModel):
    run_at: datetime
    server_version: str | None
    environment: Environment
    source: str


# A conformance run, from its tool checks: ok; problems (a check failed: our
# server answered wrongly, or an MCP scenario failed); ebi_search (our server
# reported EBI Search unavailable, so not every check completed); no_reply (a
# call ended without a reply from our server, so not every check completed).
Status = Literal["ok", "problems", "ebi_search", "no_reply"]


class ConformanceRow(BaseModel):
    meta: Meta
    result: str
    status: Status
    # Official MCP scenarios for features this server offers: passed and
    # failed; and those for features it does not offer (failing as expected,
    # listed in conformance-baseline.yml), which are not counted.
    scenarios_passed: int
    scenarios_failed: int
    scenarios_expected_to_fail: int
    tool_checks_passed: int
    tool_checks: int
    # Faults in our server, and checks not counted (whose fault, and which tool).
    problems: list[str]
    not_counted: list[str]


class SpeedPoint(BaseModel):
    """One tool's time in one speed run; None where not measured."""

    meta: Meta
    p50: float | None
    p95: float | None
    # How many calls p50 and p95 are taken from: those that got an answer.
    count: int | None
    parts: dict[str, float | None]


class SpeedRow(BaseModel):
    meta: Meta
    requests: int
    failed_ebi_search: int
    failed_ours: int
    failed_no_reply: int | None


class LoadRow(BaseModel):
    meta: Meta
    test: str
    passed: bool
    stopped_early: bool
    answers: int
    requests: int
    requests_per_second: float
    answers_not_started: int
    failed_ebi_search: int
    failed_ours: int
    failed_no_reply: int | None
    busy: int | None
    total: Stats
    queue: Stats | None


class Counts(BaseModel):
    passed: int = 0
    failed: int = 0
    not_attempted: int = 0
    not_counted: int = 0
    errors: int = 0

    @property
    def counted(self) -> int:
        return self.passed + self.failed + self.not_attempted

    def pass_rate(self) -> float | None:
        return round(self.passed / self.counted, 3) if self.counted else None


class TypeRate(BaseModel):
    question_type: str
    with_tools: float | None
    without_tools: float | None


class AgentRow(BaseModel):
    meta: Meta
    model: str
    judge: str | None
    repeats: int
    questions: int
    with_tools: Counts
    without_tools: Counts
    with_tools_rate: float | None
    without_tools_rate: float | None
    by_type: list[TypeRate]


class Dashboard(BaseModel):
    built_at: datetime
    sources: dict[str, str]
    warnings: list[str]
    conformance: list[ConformanceRow]
    speed_runs: list[SpeedRow]
    # tool -> "first" / "repeat" -> one point per speed run.
    speed: dict[str, dict[str, list[SpeedPoint]]]
    load: list[LoadRow]
    agent: list[AgentRow]


def meta(item: Checked) -> Meta:
    return Meta(
        run_at=item.run.run_at,
        server_version=item.run.server_version,
        environment=item.environment,
        source=item.file.origin,
    )


def check_outcome(check: ToolCheck) -> str:
    """passed, ours, ebi_search or no_reply, by the conformance runner's rules,
    also for results saved before it recorded the outcome itself."""
    if check.outcome:
        return check.outcome
    if check.passed is True:
        return "passed"
    if check.passed is None:
        return "ebi_search"
    # The call ended without a reply from our server (as on 23 Nov 2026, after
    # 30.6 s), rather than with a wrong answer from our tool.
    return "no_reply" if check.got == "exception" else "ours"


def conformance_status(run: ConformanceRun, outcomes: list[str]) -> Status:
    if run.unexpected_failures or run.untested_tools or "ours" in outcomes:
        return "problems"
    if "ebi_search" in outcomes:
        return "ebi_search"
    if "no_reply" in outcomes:
        return "no_reply"
    return "ok"


def not_completed_reason(outcome: str, seconds: float | None) -> str:
    """Why a check did not complete: only what was recorded, never a guess."""
    if outcome == "ebi_search":
        return "our server reported EBI Search unavailable"
    if seconds is not None:
        return f"no reply after {seconds:g} s"
    return "no reply"


# Tools renamed on 3 December 2026 (WG guidelines §4.1: verb_object), by their
# short name. Results saved before then use the old names; they are shown under
# the new ones, so each tool keeps one history.
RENAMED_TOOLS = {
    "global_search": "get_matching_domains",
    "multi_search": "get_matching_entries",
    "get_entries": "get_entries_by_id",
}


def short_tool(tool: str) -> str:
    """A tool's current short name, from any name it has had:
    ebi_ebisearch_get_matching_entries, ebi_ebisearch_multi_search or
    ebisearch_multi_search -> get_matching_entries."""
    short = tool.removeprefix("ebi_").removeprefix("ebisearch_")
    return RENAMED_TOOLS.get(short, short)


def tool_name(tool: str) -> str:
    """A tool as people say it: ebisearch_multi_search -> get matching entries."""
    return short_tool(tool).replace("_", " ")


def conformance_row(item: Checked) -> ConformanceRow:
    run = item.run
    assert isinstance(run, ConformanceRun)
    outcomes = [check_outcome(check) for check in run.tool_checks]
    checks = list(zip(run.tool_checks, outcomes, strict=True))
    return ConformanceRow(
        meta=meta(item),
        result=run.result,
        status=conformance_status(run, outcomes),
        scenarios_passed=sum(s.status == "passed" for s in run.scenarios),
        scenarios_failed=len(run.unexpected_failures),
        scenarios_expected_to_fail=sum(
            s.status == "expected_failure" for s in run.scenarios
        ),
        tool_checks_passed=sum(check.passed is True for check in run.tool_checks),
        tool_checks=len(run.tool_checks),
        problems=[
            *(f"MCP scenario: {name}" for name in run.unexpected_failures),
            *(f"tool not checked: {name}" for name in run.untested_tools),
            *(tool_name(c.tool) for c, o in checks if o == "ours"),
        ],
        not_counted=[
            f"{tool_name(c.tool)}: {not_completed_reason(o, c.seconds)}"
            for c, o in checks
            if o in ("ebi_search", "no_reply")
        ],
    )


def speed_points(items: list[Checked]) -> dict[str, dict[str, list[SpeedPoint]]]:
    series: dict[str, dict[str, list[SpeedPoint]]] = defaultdict(dict)
    for item in items:
        run = item.run
        assert isinstance(run, SpeedRun)
        for key, parts in run.times_ms.items():
            tool, _, call = key.rpartition("_")
            tool = short_tool(tool)
            total = parts.get("total", Stats())
            series[tool].setdefault(call, []).append(
                SpeedPoint(
                    meta=meta(item),
                    p50=total.p50,
                    p95=total.p95,
                    count=total.count,
                    parts={part: _p50(parts.get(part)) for part in PARTS},
                )
            )
    return dict(series)


def _p50(stats: Stats | None) -> float | None:
    return stats.p50 if stats is not None else None


def speed_row(item: Checked) -> SpeedRow:
    run = item.run
    assert isinstance(run, SpeedRun)
    return SpeedRow(
        meta=meta(item),
        requests=run.requests,
        failed_ebi_search=run.failed_ebi_search,
        failed_ours=run.failed_ours,
        failed_no_reply=run.failed_no_reply,
    )


def load_row(item: Checked) -> LoadRow:
    run = item.run
    assert isinstance(run, LoadRun)
    everything = run.times_ms.get("all", {})
    return LoadRow(
        meta=meta(item),
        test=run.test,
        passed=run.passed,
        stopped_early=run.stopped_on_failures,
        answers=run.answers,
        requests=run.requests,
        requests_per_second=run.requests_per_second,
        answers_not_started=run.answers_not_started,
        failed_ebi_search=run.failed_ebi_search,
        failed_ours=run.failed_ours,
        failed_no_reply=run.failed_no_reply,
        busy=run.busy,
        total=everything.get("total", Stats()),
        queue=everything.get("queue"),
    )


def question_types(questions_json: str | None) -> dict[str, str]:
    """Question ID -> type (e.g. Q63 -> recent_data), from the question set."""
    if not questions_json:
        return {}
    try:
        questions = json.loads(questions_json)["questions"]
        return {q["id"]: q.get("type", "other") for q in questions}
    except ValueError, KeyError, TypeError:
        return {}


def agent_row(item: Checked, types: dict[str, str]) -> AgentRow:
    run = item.run
    assert isinstance(run, AgentRun)
    totals = {setup: Counts() for setup in SETUPS}
    by_type: dict[str, dict[str, Counts]] = defaultdict(
        lambda: {setup: Counts() for setup in SETUPS}
    )
    for answer in run.answers:
        for counts in (
            totals[answer.setup],
            by_type[types.get(answer.question, "other")][answer.setup],
        ):
            _add(counts, answer.result)
    return AgentRow(
        meta=meta(item),
        model=run.model,
        judge=run.judge,
        repeats=run.repeats,
        questions=len({answer.question for answer in run.answers}),
        with_tools=totals["with_tools"],
        without_tools=totals["without_tools"],
        with_tools_rate=totals["with_tools"].pass_rate(),
        without_tools_rate=totals["without_tools"].pass_rate(),
        by_type=[
            TypeRate(
                question_type=name,
                with_tools=counts["with_tools"].pass_rate(),
                without_tools=counts["without_tools"].pass_rate(),
            )
            for name, counts in sorted(by_type.items())
        ],
    )


def _add(counts: Counts, result: str) -> None:
    field = {
        "pass": "passed",
        "fail": "failed",
        "not_attempted": "not_attempted",
        "not_counted": "not_counted",
        "error": "errors",
    }[result]
    setattr(counts, field, getattr(counts, field) + 1)


def summarise(
    checked: list[Checked],
    warnings: list[str],
    *,
    questions_json: str | None,
    sources: dict[str, str],
    built_at: datetime,
) -> Dashboard:
    """Everything the page shows, oldest run first in every list."""
    by_kind: dict[str, list[Checked]] = defaultdict(list)
    for item in checked:
        by_kind[item.file.kind].append(item)
    types = question_types(questions_json)
    return Dashboard(
        built_at=built_at,
        sources=sources,
        warnings=warnings,
        conformance=[conformance_row(item) for item in by_kind["conformance"]],
        speed_runs=[speed_row(item) for item in by_kind["speed"]],
        speed=speed_points(by_kind["speed"]),
        load=[load_row(item) for item in by_kind["load"]],
        agent=[agent_row(item, types) for item in by_kind["agent"]],
    )
