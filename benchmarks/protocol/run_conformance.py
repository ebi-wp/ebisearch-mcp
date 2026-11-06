"""Run the official MCP conformance test against the server and save a summary.

From the project folder:

    uv run python benchmarks/protocol/run_conformance.py          # practice run
    uv run python benchmarks/protocol/run_conformance.py --keep   # a run to commit

Practice runs are saved in benchmarks/protocol/results/local/ (not committed);
kept runs in benchmarks/protocol/results/. The server is started on a free port and
stopped afterwards, unless --url points at one that is already running.
Needs Node.js, for npx.
"""

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

CONFORMANCE_VERSION = "0.1.16"
PROTOCOL = Path(__file__).parent
BASELINE = PROTOCOL / "conformance-baseline.yml"
RESULTS = PROTOCOL / "results"
# The tool names each result folder server-<scenario>-<timestamp>.
_RESULT_DIR = re.compile(r"^server-(?P<scenario>.+)-\d{4}-\d{2}-\d{2}T[\d-]+Z$")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", action="store_true", help="save the run to commit")
    parser.add_argument("--url", help="MCP endpoint of a server already running")
    args = parser.parse_args()

    if shutil.which("npx") is None:
        sys.exit("Node.js is needed to run the conformance test (npx not found).")

    server = None
    url = args.url
    # A server started here runs this checkout, so its exact code is known.
    server_code = _git_describe() if url is None else None
    if url is None:
        port = _free_port()
        url = f"http://127.0.0.1:{port}/mcp"
        server = subprocess.Popen(
            [sys.executable, "-m", "ebisearch_mcp"],
            env={**os.environ, "PORT": str(port), "TRANSPORT": "streamable-http"},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    try:
        server_version = _wait_for_server(url)
        with tempfile.TemporaryDirectory() as raw_results:
            exit_code = _run_conformance(url, Path(raw_results))
            summary = _summarise(
                Path(raw_results), url, server_version, server_code, exit_code
            )
    finally:
        if server is not None:
            server.terminate()
            server.wait(timeout=10)

    folder = RESULTS if args.keep else RESULTS / "local"
    folder.mkdir(parents=True, exist_ok=True)
    run_at = summary["run_at"].replace(":", "-")
    path = folder / f"{run_at}_conformance.json"
    path.write_text(json.dumps(summary, indent=2) + "\n")

    print(f"\n{_report(summary)}\nSaved to {path.relative_to(PROTOCOL.parent.parent)}")
    return exit_code


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_for_server(url: str, seconds: float = 30) -> str | None:
    """Wait until the server answers its health check; return its version."""
    health = url.removesuffix("/mcp") + "/health"
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(health, timeout=2) as response:
                return json.load(response).get("version")
        except OSError:
            time.sleep(0.5)
    sys.exit(f"The server did not answer at {health} within {seconds:.0f} s.")


def _git_describe() -> str | None:
    """The checkout's code, e.g. v0.5.0-1-g3076d5c-dirty: one commit after
    v0.5.0, at commit 3076d5c, with uncommitted changes."""
    result = subprocess.run(
        ["git", "describe", "--tags", "--always", "--dirty"],
        cwd=PROTOCOL,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() or None


def _run_conformance(url: str, output_dir: Path) -> int:
    command = [
        "npx",
        "--yes",
        f"@modelcontextprotocol/conformance@{CONFORMANCE_VERSION}",
        "server",
        "--url",
        url,
        "--expected-failures",
        str(BASELINE),
        "--output-dir",
        str(output_dir),
    ]
    return subprocess.run(command, check=False).returncode


def _summarise(
    raw_results: Path,
    url: str,
    server_version: str | None,
    server_code: str | None,
    exit_code: int,
) -> dict:
    expected = _expected_failures()
    scenarios = []
    for folder in sorted(raw_results.iterdir()):
        match = _RESULT_DIR.match(folder.name)
        if match is None:
            continue
        name = match["scenario"]
        checks = json.loads((folder / "checks.json").read_text())
        problems = [c for c in checks if c["status"] in {"FAILURE", "WARNING"}]
        if not problems:
            status = "stale_baseline" if name in expected else "passed"
        else:
            status = "expected_failure" if name in expected else "unexpected_failure"
        scenarios.append(
            {
                "scenario": name,
                "status": status,
                "checks_passed": sum(c["status"] == "SUCCESS" for c in checks),
                "checks_failed": sum(c["status"] == "FAILURE" for c in checks),
                "warnings": sum(c["status"] == "WARNING" for c in checks),
                "messages": [
                    p.get("errorMessage") or p["description"] for p in problems
                ],
            }
        )

    def named(status: str) -> list[str]:
        return [s["scenario"] for s in scenarios if s["status"] == status]

    return {
        "tool": "mcp-conformance",
        "tool_version": CONFORMANCE_VERSION,
        "level": "protocol",
        "run_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"),
        "server_url": url,
        "server_version": server_version,
        "server_code": server_code,
        "ok": exit_code == 0,
        "passed": named("passed"),
        "expected_failures": named("expected_failure"),
        "unexpected_failures": named("unexpected_failure"),
        "stale_baseline": named("stale_baseline"),
        "scenarios": scenarios,
    }


def _expected_failures() -> set[str]:
    """Scenario names listed in the baseline file (one '- name' per line)."""
    names = set()
    for line in BASELINE.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line.startswith("- "):
            names.add(line[2:].strip())
    return names


def _report(summary: dict) -> str:
    lines = [
        f"Conformance: {'OK' if summary['ok'] else 'PROBLEMS FOUND'}",
        f"  passed: {len(summary['passed'])}",
        f"  expected failures: {len(summary['expected_failures'])}",
    ]
    if summary["unexpected_failures"]:
        lines.append(f"  NEW failures: {', '.join(summary['unexpected_failures'])}")
    if summary["stale_baseline"]:
        lines.append(
            "  now passing, remove from conformance-baseline.yml: "
            + ", ".join(summary["stale_baseline"])
        )
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
