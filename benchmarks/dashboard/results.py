"""Part 2: checking each result file against a typed model for its kind.

The formats grew over time (e.g. speed results before 0.24 have no `queue`
time), so fields added later are optional: older files are still read, and
what they did not measure stays unknown (None) rather than becoming 0. A file
that is not valid JSON or does not fit its model is skipped with a warning
naming it, so one bad file never breaks the page.
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from benchmarks.dashboard.sources import ResultFile

Environment = Literal["prod", "test", "dev", "local", "other"]

_HOSTS: dict[str, Environment] = {
    "www.ebi.ac.uk": "prod",
    "wwwint.ebi.ac.uk": "test",
    "wwwdev.ebi.ac.uk": "dev",
    "localhost": "local",
    "127.0.0.1": "local",
}


def environment_of(server_url: str | None) -> Environment:
    """Which environment a run tested, from the server's address."""
    if not server_url:
        return "local"
    return _HOSTS.get(urlparse(server_url).hostname or "", "other")


class _Model(BaseModel):
    # Unknown fields are ignored, so new fields in results never break the page.
    model_config = ConfigDict(extra="ignore", frozen=True)


class Stats(_Model):
    """Times in milliseconds: p50 is the median, p95 what 1 request in 20 exceeds."""

    p50: float | None = None
    p95: float | None = None
    count: int | None = None


class Run(_Model):
    """What every result has: when it ran, and against which server."""

    run_at: datetime
    server_url: str | None = None
    server_version: str | None = None

    @field_validator("run_at", mode="before")
    @classmethod
    def _parse_run_at(cls, value: object) -> object:
        # Saved as e.g. "2026-11-23T07:21Z", always UTC.
        if isinstance(value, str) and value.endswith("Z"):
            return datetime.fromisoformat(value[:-1]).replace(tzinfo=UTC)
        return value


class ToolCheck(_Model):
    tool: str
    # passed, ours, ebi_search or no_reply, recorded by the runner since the
    # cause tag; older results only say passed (True/False) or not counted
    # (None) and what came back (`got`), from which summary.py works it out.
    outcome: str | None = None
    passed: bool | None = None
    got: str | None = None
    # How long the call took, in seconds.
    seconds: float | None = None


class Scenario(_Model):
    scenario: str
    status: str


class ConformanceRun(Run):
    result: str
    unexpected_failures: list[str] = []
    untested_tools: list[str] = []
    scenarios: list[Scenario] = []
    tool_checks: list[ToolCheck] = []


class SpeedRun(Run):
    requests: int
    failed_ebi_search: int = 0
    failed_ours: int = 0
    # Calls that ended without a reply from our server; counted since the cause tag.
    failed_no_reply: int | None = None
    # "<tool>_first" / "<tool>_repeat" -> part (total, ebi_search, ...) -> stats.
    times_ms: dict[str, dict[str, Stats]]


class LoadRun(Run):
    test: str
    passed: bool
    stopped_on_failures: bool = False
    answers: int
    requests: int
    requests_per_second: float
    answers_not_started: int = 0
    failed_ebi_search: int = 0
    failed_ours: int = 0
    # Calls that ended without a reply from our server; counted since the cause tag.
    failed_no_reply: int | None = None
    # "Busy" answers are counted since SEAR-43; unknown in older runs.
    busy: int | None = None
    times_ms: dict[str, dict[str, Stats]]


AgentResult = Literal["pass", "fail", "not_attempted", "not_counted", "error"]


class AgentAnswer(_Model):
    question: str
    setup: Literal["with_tools", "without_tools"]
    result: AgentResult


class AgentRun(Run):
    model: str
    judge: str | None = None
    repeats: int
    answers: list[AgentAnswer] = Field(alias="runs")


RUN_MODELS: dict[str, type[Run]] = {
    "conformance": ConformanceRun,
    "speed": SpeedRun,
    "load": LoadRun,
    "agent": AgentRun,
}


@dataclass(frozen=True)
class Checked:
    """A result that fits its model, with where it came from."""

    run: Run
    file: ResultFile

    @property
    def environment(self) -> Environment:
        return environment_of(self.run.server_url)


def check(file: ResultFile) -> Checked:
    """The file as a typed run. Raises ValueError if it does not fit."""
    try:
        data = json.loads(file.text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"not valid JSON ({exc.msg}, line {exc.lineno})") from exc
    try:
        run = RUN_MODELS[file.kind].model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or 'file'}: {error['msg']}"
            for error in exc.errors()[:3]
        )
        raise ValueError(f"does not fit the {file.kind} format ({problems})") from exc
    return Checked(run, file)


def check_all(files: list[ResultFile]) -> tuple[list[Checked], list[str]]:
    """The files that fit, oldest first, and a warning for each that did not."""
    checked: list[Checked] = []
    warnings: list[str] = []
    for file in files:
        try:
            checked.append(check(file))
        except ValueError as exc:
            warnings.append(f"Skipped {file.origin}: {exc}")
    checked.sort(key=lambda item: item.run.run_at)
    return checked, warnings
