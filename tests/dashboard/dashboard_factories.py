"""Helpers for the dashboard tests: results as small dictionaries, and an
in-memory Git, so no test depends on the real result files."""

import json
from typing import Any

from benchmarks.dashboard.sources import Kind, ResultFile, SourceError

PROD = "https://www.ebi.ac.uk/ebisearch/mcp"
DEV = "https://wwwdev.ebi.ac.uk/ebisearch/mcp"


def stats(p50: float, p95: float) -> dict[str, float]:
    return {"p50": p50, "p95": p95, "count": 10}


def conformance(run_at: str = "2026-11-23T07:21Z", **changes: Any) -> dict[str, Any]:
    return {
        "run_at": run_at,
        "server_url": PROD,
        "server_version": "0.25.0",
        "result": "OK",
        "unexpected_failures": [],
        "scenarios": [
            {"scenario": "ping", "status": "passed"},
            {"scenario": "completion-complete", "status": "expected_failure"},
            {"scenario": "dns-rebinding-protection", "status": "not_applicable"},
        ],
        "tool_checks": [
            {"tool": "ebisearch_global_search", "passed": True},
            {"tool": "ebisearch_multi_search", "passed": True},
        ],
        **changes,
    }


def speed(run_at: str = "2026-11-23T07:50Z", queue: bool = True) -> dict[str, Any]:
    parts = {
        "total": stats(700, 1800),
        "ebi_search": stats(650, 1700),
        "our_server": stats(3, 9),
        "network": stats(40, 90),
    }
    if queue:
        parts["queue"] = stats(0, 0)
    return {
        "run_at": run_at,
        "server_url": PROD,
        "server_version": "0.25.0",
        "requests": 160,
        "failed_ebi_search": 0,
        "failed_ours": 0,
        "times_ms": {"global_search_first": parts, "global_search_repeat": parts},
    }


def load(run_at: str = "2026-11-24T10:00Z", **changes: Any) -> dict[str, Any]:
    return {
        "test": "real",
        "run_at": run_at,
        "server_url": DEV,
        "server_version": "0.26.0",
        "passed": True,
        "answers": 300,
        "requests": 750,
        "requests_per_second": 0.8,
        "failed_ebi_search": 0,
        "failed_ours": 0,
        "busy": 0,
        "times_ms": {"all": {"total": stats(900, 2500), "queue": stats(0, 5)}},
        **changes,
    }


def agent(run_at: str = "2026-11-18T07:01Z") -> dict[str, Any]:
    answers = [
        ("Q1", "with_tools", "pass"),
        ("Q1", "without_tools", "fail"),
        ("Q63", "with_tools", "not_counted"),
        ("Q63", "without_tools", "not_attempted"),
    ]
    return {
        "run_at": run_at,
        "server_url": PROD,
        "server_version": "0.20.0",
        "model": "anthropic/claude-haiku-4-5",
        "judge": "anthropic/claude-opus-5-5",
        "repeats": 1,
        "runs": [
            {"question": q, "setup": setup, "result": result, "answer": "..."}
            for q, setup, result in answers
        ],
    }


QUESTIONS = json.dumps(
    {
        "questions": [
            {"id": "Q1", "type": "known_id"},
            {"id": "Q63", "type": "recent_data"},
        ]
    }
)


def result_file(kind: Kind, data: Any, path: str = "") -> ResultFile:
    text = data if isinstance(data, str) else json.dumps(data)
    return ResultFile(
        kind, path or f"benchmarks/x/{kind}.json", "main", "abc1234", text
    )


class FakeRepository:
    """Git in memory: {ref: {path: text}}."""

    def __init__(self, refs: dict[str, dict[str, str]]) -> None:
        self.refs = refs

    def commit_of(self, ref: str) -> str:
        if ref not in self.refs:
            raise SourceError(f"{ref} not found")
        return f"{ref[:3]}1234"

    def files_in(self, ref: str, folder: str) -> list[str]:
        return sorted(
            path for path in self.refs[ref] if path.rsplit("/", 1)[0] == folder
        )

    def read(self, ref: str, path: str) -> str:
        try:
            return self.refs[ref][path]
        except KeyError:
            raise SourceError(f"{ref}:{path} not found") from None
