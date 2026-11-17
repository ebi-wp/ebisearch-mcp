"""Run the MCP conformance checks against the server and save a summary.

Two parts, against the same running server:
- the official MCP conformance test: does the server follow the MCP protocol?
- calls to each of our tools over HTTP, using the real EBI Search: does each
  tool answer in the format it declares, and explain bad input as an error?

From the project folder:

    uv run python benchmarks/protocol/run_conformance.py          # practice run
    uv run python benchmarks/protocol/run_conformance.py --keep   # a run to commit

Practice runs are saved in benchmarks/protocol/results/local/ (not committed);
kept runs in benchmarks/protocol/results/. The server is started on a free port and
stopped afterwards, unless --url points at one that is already running.
The official test runs with npx, from the nodejs-wheel dev dependency.
"""

import argparse
import asyncio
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
from typing import Any
from urllib.parse import urlparse

from mcp import Client

from ebisearch_mcp.tools import (
    cross_references,
    get_entries,
    global_search,
    multi_search,
)

CONFORMANCE_VERSION = "0.1.16"
PROTOCOL = Path(__file__).parent
BASELINE = PROTOCOL / "conformance-baseline.yml"
RESULTS = PROTOCOL / "results"
# Scenarios the official test can only run against a server on this computer.
# Against a deployed server they fail without testing anything, so they are
# reported as not applicable there.
LOCAL_ONLY = {"dns-rebinding-protection"}
# The tool names each result folder server-<scenario>-<timestamp>.
_RESULT_DIR = re.compile(r"^server-(?P<scenario>.+)-\d{4}-\d{2}-\d{2}T[\d-]+Z$")
# How our tools say that EBI Search itself is down (see client.py). A check that
# fails only for this reason is not a fault in our tools, so it is not counted.
_EBI_UNAVAILABLE = (
    "EBI Search had a server error",
    "EBI Search did not answer in time",
    "EBI Search could not be reached",
    "EBI Search is receiving too many requests",
)
# One good and one bad call per tool. "answer" means a result with data that
# matches the tool's declared output format; "error" means an error message for
# the AI. An answer can also come back "partial" (EBI Search failed for part of
# it) or "empty" (nothing found).
TOOL_CHECKS: list[tuple[str, dict[str, Any], str]] = [
    (global_search.TOOL_NAME, {"query": "green fluorescent protein"}, "answer"),
    (global_search.TOOL_NAME, {"query": ""}, "error"),
    (
        multi_search.TOOL_NAME,
        {"query": "green fluorescent protein", "domains": ["uniprot"]},
        "answer",
    ),
    (multi_search.TOOL_NAME, {"query": "gfp", "domains": []}, "error"),
    (get_entries.TOOL_NAME, {"domain": "uniprot", "ids": ["P42212"]}, "answer"),
    (get_entries.TOOL_NAME, {"domain": "not_a_domain", "ids": ["P42212"]}, "error"),
    (cross_references.TOOL_NAME, {"domain": "uniprot", "ids": ["P42212"]}, "answer"),
    (
        cross_references.TOOL_NAME,
        {"domain": "not_a_domain", "ids": ["P42212"]},
        "error",
    ),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", action="store_true", help="save the run to commit")
    parser.add_argument("--url", help="MCP endpoint of a server already running")
    args = parser.parse_args()

    if shutil.which("npx") is None:
        sys.exit("npx not found: run this with uv run, after uv sync.")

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
    local = urlparse(url).hostname in {"localhost", "127.0.0.1", "::1"}
    not_applicable = set() if local else LOCAL_ONLY
    try:
        server_version = _wait_for_server(url)
        with tempfile.TemporaryDirectory() as raw_results:
            raw = Path(raw_results)
            exit_code = _run_conformance(url, raw, not_applicable)
            summary = _summarise(raw, url, server_version, server_code, not_applicable)
        tools_listed, summary["tool_checks"] = asyncio.run(_check_tools(url))
    finally:
        if server is not None:
            server.terminate()
            server.wait(timeout=10)

    summary["untested_tools"] = sorted(
        tools_listed - {tool for tool, _, _ in TOOL_CHECKS}
    )
    if (
        exit_code != 0
        or any(check["passed"] is False for check in summary["tool_checks"])
        or summary["untested_tools"]
    ):
        summary["result"] = "PROBLEMS FOUND"
    elif any(check["passed"] is None for check in summary["tool_checks"]):
        summary["result"] = "EBI SEARCH UNAVAILABLE"
    else:
        summary["result"] = "OK"

    folder = RESULTS if args.keep else RESULTS / "local"
    folder.mkdir(parents=True, exist_ok=True)
    run_at = summary["run_at"].replace(":", "-")
    path = folder / f"{run_at}_conformance.json"
    path.write_text(json.dumps(summary, indent=2) + "\n")

    print(f"\n{_report(summary)}\nSaved to {path.relative_to(PROTOCOL.parent.parent)}")
    return {"OK": 0, "PROBLEMS FOUND": 1, "EBI SEARCH UNAVAILABLE": 2}[
        summary["result"]
    ]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_for_server(url: str, seconds: float = 30) -> str | None:
    """Wait until the server answers its health check; return its version."""
    health = url + "/health"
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
    try:
        result = subprocess.run(
            ["git", "describe", "--tags", "--always", "--dirty"],
            cwd=PROTOCOL,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        # CI's image has no git, but GitLab gives the commit.
        return os.environ.get("CI_COMMIT_SHORT_SHA")
    return result.stdout.strip() or None


def _run_conformance(url: str, output_dir: Path, not_applicable: set[str]) -> int:
    # The official test fails the run on any failure not in its baseline file,
    # so not-applicable scenarios are added to a copy of it.
    baseline = output_dir / "baseline.yml"
    baseline.write_text(
        BASELINE.read_text()
        + "".join(f"  - {name}\n" for name in sorted(not_applicable))
    )
    command = [
        "npx",
        "--yes",
        f"@modelcontextprotocol/conformance@{CONFORMANCE_VERSION}",
        "server",
        "--url",
        url,
        "--expected-failures",
        str(baseline),
        "--output-dir",
        str(output_dir),
    ]
    return subprocess.run(command, check=False).returncode


async def _check_tools(url: str) -> tuple[set[str], list[dict[str, Any]]]:
    """Make each call in TOOL_CHECKS; return the tools listed and the results."""
    checks = []
    async with Client(url) as client:
        listed = {tool.name for tool in (await client.list_tools()).tools}
        for tool, arguments, expected in TOOL_CHECKS:
            started = time.monotonic()
            check: dict[str, Any] = {"message": None}
            try:
                # The client also checks the answer against the tool's output format.
                result = await client.call_tool(tool, arguments)
            except Exception as error:
                check |= {"got": "exception", "message": str(error)}
            else:
                if result.is_error:
                    text = result.content[0].text if result.content else None
                    check |= {"got": "error", "message": text}
                else:
                    check |= _describe_answer(result.structured_content or {})
            reasons = [check["message"] or "", *check.get("failures", [])]
            ebi_down = check["got"] != expected and any(
                reason.removeprefix(f"Error executing tool {tool}: ").startswith(
                    _EBI_UNAVAILABLE
                )
                for reason in reasons
            )
            checks.append(
                {
                    "tool": tool,
                    "arguments": arguments,
                    "expected": expected,
                    # None: not counted, because EBI Search was down.
                    "passed": None if ebi_down else check["got"] == expected,
                    "seconds": round(time.monotonic() - started, 1),
                }
                | check
            )
    return listed, checks


def _describe_answer(answer: dict[str, Any]) -> dict[str, Any]:
    """Sum up an answer: its size, the first IDs in it, and any failures."""
    ids: list[str] = []

    def collect(value: Any) -> None:
        if isinstance(value, dict):
            if isinstance(value.get("id"), str) and value["id"] not in ids:
                ids.append(value["id"])
            for item in value.values():
                collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect(answer)
    failures = [f["reason"] for f in answer.get("failures", [])]
    if failures:
        got = "partial"
    elif ids:
        got = "answer"
    else:
        got = "empty"
    return {
        "got": got,
        "answer_size": len(json.dumps(answer)),
        "answer_ids": ids[:5],
        "failures": failures,
    }


def _summarise(
    raw_results: Path,
    url: str,
    server_version: str | None,
    server_code: str | None,
    not_applicable: set[str],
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
        if name in not_applicable:
            status = "not_applicable"
        elif not problems:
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
        "result": None,  # set once our tools are checked too
        "passed": named("passed"),
        "expected_failures": named("expected_failure"),
        "unexpected_failures": named("unexpected_failure"),
        "stale_baseline": named("stale_baseline"),
        "not_applicable": named("not_applicable"),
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
    tool_checks = summary["tool_checks"]
    lines = [
        f"Conformance: {summary['result']}",
        f"  official test: {len(summary['passed'])} passed, "
        f"{len(summary['expected_failures'])} expected failures",
        f"  our tools: {sum(c['passed'] is True for c in tool_checks)} of "
        f"{len(tool_checks)} checks passed",
    ]
    if summary["not_applicable"]:
        lines.append(
            "  not applicable to a deployed server: "
            + ", ".join(summary["not_applicable"])
        )
    if not summary["scenarios"]:
        lines.append("  the official test did not run: see its output above")
    not_counted = sum(c["passed"] is None for c in tool_checks)
    if not_counted:
        lines.append(
            f"  not counted: {not_counted} checks, because EBI Search was down; "
            "run again later"
        )
    if summary["unexpected_failures"]:
        lines.append(f"  NEW failures: {', '.join(summary['unexpected_failures'])}")
    if summary["stale_baseline"]:
        lines.append(
            "  now passing, remove from conformance-baseline.yml: "
            + ", ".join(summary["stale_baseline"])
        )
    for check in tool_checks:
        if check["passed"] is False:
            reason = check["message"] or "; ".join(check.get("failures", []))
            lines.append(
                f"  FAILED: {check['tool']} {check['arguments']}: expected "
                f"{check['expected']}, got {check['got']} ({reason})"
            )
    if summary["untested_tools"]:
        lines.append(
            "  tools with no checks, add to TOOL_CHECKS: "
            + ", ".join(summary["untested_tools"])
        )
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
