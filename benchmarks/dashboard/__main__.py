"""Build the benchmark dashboard.

From the project folder, after fetching CI's results:

    git fetch origin benchmark-results
    uv run python -m benchmarks.dashboard          # writes build/dashboard/
    open build/dashboard/index.html

Results kept by hand are read from the current commit (HEAD; main in CI) and
results saved by CI from origin/benchmark-results. A result file that cannot
be read is skipped and named in a warning; the rest of the page is still built.
"""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from benchmarks.dashboard.page import write_page
from benchmarks.dashboard.results import check_all
from benchmarks.dashboard.sources import (
    GitRepository,
    SourceError,
    collect,
    read_questions,
)
from benchmarks.dashboard.summary import summarise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=Path("build/dashboard"))
    parser.add_argument(
        "--kept-ref", default="HEAD", help="commit with results kept by hand"
    )
    parser.add_argument(
        "--saved-ref",
        default="origin/benchmark-results",
        help="commit with results saved by CI",
    )
    args = parser.parse_args()

    repo = GitRepository(Path.cwd())
    try:
        files = collect(repo, args.kept_ref, args.saved_ref)
        sources = {
            "kept": f"{args.kept_ref} @ {repo.commit_of(args.kept_ref)}",
            "saved": f"{args.saved_ref} @ {repo.commit_of(args.saved_ref)}",
        }
        questions = read_questions(repo, args.kept_ref)
    except SourceError as exc:
        print(f"Cannot read the results: {exc}", file=sys.stderr)
        return 1

    checked, warnings = check_all(files)
    dashboard = summarise(
        checked,
        warnings,
        questions_json=questions,
        sources=sources,
        built_at=datetime.now(UTC),
    )
    page = write_page(dashboard, args.out)

    for warning in warnings:
        print(f"Warning: {warning}", file=sys.stderr)
    print(f"Built {page} from {len(checked)} results ({len(warnings)} skipped).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
