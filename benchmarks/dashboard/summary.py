"""Part 3: turning the checked runs into what the page shows.

Pure functions, no files or Git: the summary is a typed model, written into the
page as data. Every value carries `Meta` (date, server version, environment,
source file), so anything on the page can be traced back to its file.
"""

import json
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from pydantic import BaseModel

from benchmarks.dashboard.results import (
    AgentRun,
    Checked,
    ConformanceRun,
    Environment,
    LoadRun,
    SpeedRun,
    Stats,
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


class Tile(BaseModel):
    """One headline number at the top of the page."""

    level: str
    title: str
    value: str
    status: str  # "good", "bad" or "neutral"
    note: str
    meta: Meta | None


class ConformanceRow(BaseModel):
    meta: Meta
    result: str
    ok: bool
    # Official MCP scenarios: passed, and failed as expected (features we do
    # not offer, listed in conformance-baseline.yml).
    scenarios_passed: int
    scenarios_expected_to_fail: int
    tool_checks_passed: int
    tool_checks: int
    problems: list[str]


class SpeedPoint(BaseModel):
    """One tool's time in one speed run; None where not measured."""

    meta: Meta
    p50: float | None
    p95: float | None
    parts: dict[str, float | None]


class SpeedRow(BaseModel):
    meta: Meta
    requests: int
    failed_ebi_search: int
    failed_ours: int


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
    tiles: list[Tile]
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


def conformance_row(item: Checked) -> ConformanceRow:
    run = item.run
    assert isinstance(run, ConformanceRun)
    failed_tools = [check.tool for check in run.tool_checks if check.passed is False]
    return ConformanceRow(
        meta=meta(item),
        result=run.result,
        ok=run.result == "OK",
        scenarios_passed=sum(s.status == "passed" for s in run.scenarios),
        scenarios_expected_to_fail=sum(
            s.status == "expected_failure" for s in run.scenarios
        ),
        tool_checks_passed=sum(check.passed is True for check in run.tool_checks),
        tool_checks=len(run.tool_checks),
        problems=[
            *run.unexpected_failures,
            *(f"tool check: {t}" for t in failed_tools),
        ],
    )


def speed_points(items: list[Checked]) -> dict[str, dict[str, list[SpeedPoint]]]:
    series: dict[str, dict[str, list[SpeedPoint]]] = defaultdict(dict)
    for item in items:
        run = item.run
        assert isinstance(run, SpeedRun)
        for key, parts in run.times_ms.items():
            tool, _, call = key.rpartition("_")
            total = parts.get("total", Stats())
            series[tool].setdefault(call, []).append(
                SpeedPoint(
                    meta=meta(item),
                    p50=total.p50,
                    p95=total.p95,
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


def _percent(rate: float | None) -> str:
    return "–" if rate is None else f"{rate:.0%}"


class _HasMeta(Protocol):
    meta: Meta


def latest[T: _HasMeta](rows: Sequence[T]) -> T | None:
    """The newest row on prod, or the newest of any environment if none is."""
    prod = [row for row in rows if row.meta.environment == "prod"]
    return (prod or list(rows) or [None])[-1]


def tiles(dashboard: Dashboard) -> list[Tile]:
    """The latest result at each level."""
    out: list[Tile] = []
    if row := latest(dashboard.conformance):
        out.append(
            Tile(
                level="Protocol",
                title="Conformance",
                value=row.result,
                status="good" if row.ok else "bad",
                note=f"{row.tool_checks_passed} of {row.tool_checks} tool checks "
                "passed",
                meta=row.meta,
            )
        )
    if (points := dashboard.speed.get("global_search", {}).get("first")) and (
        point := latest(points)
    ):
        value = "–" if point.p50 is None else f"{point.p50 / 1000:.1f} s"
        out.append(
            Tile(
                level="Service",
                title="Global search, typical first answer",
                value=value,
                status="neutral",
                note="p95 "
                + ("–" if point.p95 is None else f"{point.p95 / 1000:.1f} s"),
                meta=point.meta,
            )
        )
    if row := latest(dashboard.load):
        out.append(
            Tile(
                level="Service",
                title=f"Load test ({row.test})",
                value="Passed" if row.passed else "Failed",
                status="good" if row.passed else "bad",
                note=f"{row.requests_per_second} requests a second got through",
                meta=row.meta,
            )
        )
    if row := latest(dashboard.agent):
        out.append(
            Tile(
                level="Agent",
                title="Answers passed with our tools",
                value=_percent(row.with_tools_rate),
                status="neutral",
                note=f"without tools: {_percent(row.without_tools_rate)}",
                meta=row.meta,
            )
        )
    return out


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
    dashboard = Dashboard(
        built_at=built_at,
        sources=sources,
        warnings=warnings,
        tiles=[],
        conformance=[conformance_row(item) for item in by_kind["conformance"]],
        speed_runs=[speed_row(item) for item in by_kind["speed"]],
        speed=speed_points(by_kind["speed"]),
        load=[load_row(item) for item in by_kind["load"]],
        agent=[agent_row(item, types) for item in by_kind["agent"]],
    )
    return dashboard.model_copy(update={"tiles": tiles(dashboard)})
