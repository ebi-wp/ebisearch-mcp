"""Part 1: each kind of result is read only from its own home, from commits."""

import json
import subprocess
from pathlib import Path

import pytest
from dashboard_factories import FakeRepository, agent, conformance, load, speed

from benchmarks.dashboard.sources import (
    GitRepository,
    SourceError,
    collect,
    read_questions,
)

PROTOCOL = "benchmarks/levels/protocol/results"
SERVICE = "benchmarks/levels/service/results"
AGENT = "benchmarks/levels/agent/results"


def kinds_and_refs(repo: FakeRepository) -> set[tuple[str, str, str]]:
    return {
        (file.kind, file.ref, file.path.rsplit("/", 1)[-1])
        for file in collect(repo, "main", "results")
    }


def test_each_kind_is_read_only_from_its_own_home() -> None:
    everything = {
        f"{PROTOCOL}/2026-11-23T07-21Z_conformance.json": json.dumps(conformance()),
        f"{SERVICE}/2026-11-23T07-50Z_speed.json": json.dumps(speed()),
        f"{SERVICE}/2026-11-24T10-00Z_real.json": json.dumps(load()),
        f"{AGENT}/2026-11-18T07-01Z_agent.json": json.dumps(agent()),
    }
    # Both refs hold every file; only the right home of each is used.
    repo = FakeRepository({"main": everything, "results": everything})

    assert kinds_and_refs(repo) == {
        ("conformance", "results", "2026-11-23T07-21Z_conformance.json"),
        ("speed", "results", "2026-11-23T07-50Z_speed.json"),
        ("load", "results", "2026-11-24T10-00Z_real.json"),
        ("agent", "main", "2026-11-18T07-01Z_agent.json"),
    }


def test_smoke_tests_practice_runs_and_other_files_are_never_read() -> None:
    files = {
        f"{SERVICE}/2026-11-19T09-40Z_smoke.json": "{}",
        f"{SERVICE}/local/2026-11-24T10-00Z_load.json": "{}",
        f"{AGENT}/notes.txt": "",
    }
    repo = FakeRepository({"main": files, "results": files})

    assert kinds_and_refs(repo) == set()


def test_each_file_says_where_it_came_from() -> None:
    path = f"{AGENT}/2026-11-18T07-01Z_agent.json"
    repo = FakeRepository({"main": {path: "{}"}, "results": {}})

    [file] = collect(repo, "main", "results")

    assert file.origin == f"main @ mai1234: {path}"


def test_a_missing_source_is_an_error_not_an_empty_page() -> None:
    repo = FakeRepository({"main": {}})

    with pytest.raises(SourceError):
        collect(repo, "main", "results")


def test_the_question_set_is_read_from_the_kept_results_commit() -> None:
    repo = FakeRepository({"main": {"benchmarks/levels/agent/questions.json": "{...}"}})

    assert read_questions(repo, "main") == "{...}"
    assert read_questions(FakeRepository({"main": {}}), "main") is None


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def test_git_reads_committed_files_only(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    results = tmp_path / AGENT
    results.mkdir(parents=True)
    (results / "2026-11-18T07-01Z_agent.json").write_text('{"kept": true}')
    git(tmp_path, "add", ".")
    git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "kept")
    # Written but never committed: must not be read.
    (results / "2026-11-19T07-01Z_agent.json").write_text("{}")
    repo = GitRepository(tmp_path)

    assert repo.files_in("HEAD", AGENT) == [f"{AGENT}/2026-11-18T07-01Z_agent.json"]
    assert (
        repo.read("HEAD", f"{AGENT}/2026-11-18T07-01Z_agent.json") == '{"kept": true}'
    )
    with pytest.raises(SourceError, match="git fetch origin benchmark-results"):
        repo.commit_of("origin/benchmark-results")
