"""Part 1: reading the saved result files from Git.

Each kind of result has exactly one home (see HOMES). What CI runs (conformance
and speed on a schedule, load tests when pressed by hand) is saved by CI to the
benchmark-results branch; agent runs, which cost money and run on a laptop, are
kept on main. Files are read from commits, never from the working folder, so nothing
that was not committed (practice runs, results not yet kept) reaches the page.
"""

import subprocess
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path
from typing import Literal, Protocol

Kind = Literal["conformance", "speed", "agent", "load"]

# The question set, read from the same commit as the agent runs, for grouping
# answers by question type.
QUESTIONS_PATH = "benchmarks/levels/agent/questions.json"


@dataclass(frozen=True)
class Home:
    """Where one kind of result is kept."""

    kind: Kind
    folder: str
    patterns: tuple[str, ...]
    saved_by_ci: bool


HOMES = (
    Home(
        "conformance",
        "benchmarks/levels/protocol/results",
        ("*_conformance.json",),
        True,
    ),
    Home("speed", "benchmarks/levels/service/results", ("*_speed.json",), True),
    Home("agent", "benchmarks/levels/agent/results", ("*_agent.json",), False),
    # Run from GitLab (load_test) and saved only when save_load_result is
    # pressed. A smoke test only checks the load test itself, so it is never kept.
    Home(
        "load",
        "benchmarks/levels/service/results",
        tuple(f"*_{test}.json" for test in ("real", "load", "stress", "spike", "soak")),
        True,
    ),
)


@dataclass(frozen=True)
class ResultFile:
    """One saved result, as text, with where it came from."""

    kind: Kind
    path: str
    ref: str
    commit: str
    text: str

    @property
    def origin(self) -> str:
        """Where to find the file again, e.g. 'main @ 1a2b3c4: benchmarks/...'."""
        return f"{self.ref} @ {self.commit}: {self.path}"


class SourceError(Exception):
    """A source of results cannot be read at all (e.g. a branch not fetched)."""


class Repository(Protocol):
    """What the dashboard needs from Git; tests use an in-memory one."""

    def commit_of(self, ref: str) -> str: ...

    def files_in(self, ref: str, folder: str) -> list[str]: ...

    def read(self, ref: str, path: str) -> str: ...


class GitRepository:
    """Reads committed files with the git command, without checking anything out."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def _git(self, *args: str) -> str:
        try:
            done = subprocess.run(
                ["git", *args],
                cwd=self._root,
                capture_output=True,
                text=True,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            raise SourceError(exc.stderr.strip() or f"git {args[0]} failed") from exc
        return done.stdout

    def commit_of(self, ref: str) -> str:
        try:
            return self._git(
                "rev-parse", "--short", "--verify", f"{ref}^{{commit}}"
            ).strip()
        except SourceError as exc:
            raise SourceError(
                f"{ref} not found. For the CI branch, run: "
                "git fetch origin benchmark-results"
            ) from exc

    def files_in(self, ref: str, folder: str) -> list[str]:
        # Only files directly in the folder: never results/local/.
        listing = self._git("ls-tree", "--name-only", ref, f"{folder}/")
        return [line for line in listing.splitlines() if line]

    def read(self, ref: str, path: str) -> str:
        return self._git("show", f"{ref}:{path}")


def collect(repo: Repository, kept_ref: str, saved_ref: str) -> list[ResultFile]:
    """Every saved result, each kind read only from its own home.

    `kept_ref` is the commit holding results kept by hand (main, in CI), and
    `saved_ref` the one holding results saved by CI (the benchmark-results branch).
    """
    commits = {ref: repo.commit_of(ref) for ref in (kept_ref, saved_ref)}
    files: list[ResultFile] = []
    for home in HOMES:
        ref = saved_ref if home.saved_by_ci else kept_ref
        for path in repo.files_in(ref, home.folder):
            name = path.rsplit("/", 1)[-1]
            if any(fnmatch(name, pattern) for pattern in home.patterns):
                files.append(
                    ResultFile(home.kind, path, ref, commits[ref], repo.read(ref, path))
                )
    return files


def read_questions(repo: Repository, kept_ref: str) -> str | None:
    """The question set kept with the agent runs, or None if there is none."""
    try:
        return repo.read(kept_ref, QUESTIONS_PATH)
    except SourceError:
        return None
