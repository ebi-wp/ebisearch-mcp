"""Run the agent-level benchmark and save a summary.

An AI answers each question in questions.json twice: once with the server's
tools and once without. Each answer is marked by code where the question lists
the IDs a correct answer must name, and otherwise by a judge AI (see
marking.py). Each question is asked several times, because answers vary.

From the project folder, with ANTHROPIC_API_KEY set (e.g. in .env):

    uv run --group benchmark --env-file .env python benchmarks/levels/agent/run_agent.py
    ... run_agent.py --keep                 # a run to commit
    ... run_agent.py --questions Q1,Q7      # only some questions
    ... run_agent.py --repeats 1            # each question once (default 3)

Practice runs are saved in benchmarks/levels/agent/results/local/ (not committed); kept
runs in benchmarks/levels/agent/results/. Inspect AI's own logs, with every
conversation, go to results/local/logs/: open them with `inspect view`. The
server is started on a free port and stopped afterwards, unless --url points at
one that is already running.
"""

import argparse
import json
import os
import re
import socket
import statistics
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

AGENT = Path(__file__).parent
# The project folder (benchmarks/levels/agent/ is three levels down).
PROJECT = AGENT.parents[2]
QUESTIONS = AGENT / "questions.json"
RESULTS = AGENT / "results"
DEFAULT_MODEL = "anthropic/claude-haiku-4-5"
# A strong judge: a small one misread answers (e.g. a 2026 paper as invented).
DEFAULT_JUDGE = "anthropic/claude-opus-5-5"
SETUPS = ("with_tools", "without_tools")
RESULT_KINDS = ("pass", "fail", "not_attempted", "not_counted", "error")
# How our tools say that EBI Search itself is down (see client.py). A failed
# answer after one of these is not a fault in our tools, so it is not counted.
_EBI_UNAVAILABLE = (
    "EBI Search had a server error",
    "EBI Search did not answer in time",
    "EBI Search could not be reached",
    "EBI Search is receiving too many requests",
    # Our server turned the request away because too many were waiting.
    "Too many requests are waiting for EBI Search",
    # Our server's rate limit refused the call: the benchmark's machine should
    # be exempt (docs/rate-limits.md), so this is a setup problem, not a fault.
    "Too many calls from your address",
)
# Rate-limit refusals, from our server or from EBI Search (service impact).
_RATE_LIMITED = ("Too many calls from your address", "EBI Search is receiving too many")
# How long a tool's answer waited for EBI Search; above 0, it reached EBI Search
# rather than being answered from the server's memory (see models/source.py).
_EBI_SEARCH_MS = re.compile(r'"ebi_search_ms":\s*(\d+)')
# What cannot be measured here, said rather than left out (WG guidelines §3.5).
UNAVAILABLE = {
    "server_cpu_memory": "not measured: the server has no resource monitoring yet",
    "data_release": "not kept here: each tool answer gives it, in `release`",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", action="store_true", help="save the run to commit")
    parser.add_argument("--url", help="MCP endpoint of a server already running")
    parser.add_argument("--questions", help="question IDs to ask, e.g. Q1,Q7")
    parser.add_argument("--repeats", type=int, default=3, help="times to ask each")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="AI that answers")
    parser.add_argument("--judge", default=DEFAULT_JUDGE, help="AI that marks")
    args = parser.parse_args()

    if args.model.startswith("anthropic/") and not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit(
            "ANTHROPIC_API_KEY is not set: add it to .env and use --env-file .env."
        )
    questions = load_questions(args.questions)

    # Only needed to run, so the functions below can be tested without it.
    import inspect_runner

    server = None
    url = args.url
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
        runs = inspect_runner.run(
            questions,
            url=url,
            model=args.model,
            judge=args.judge,
            repeats=args.repeats,
            log_dir=RESULTS / "local" / "logs",
        )
    finally:
        if server is not None:
            server.terminate()
            server.wait(timeout=10)

    by_id = {question["id"]: question for question in questions}
    for record in runs:
        record["result"] = classify(record)
        record.update(from_tool_outputs(record["tool_outputs"]))
        record["completeness"] = completeness(record, by_id[record["question"]])
        # Only needed above; the full conversations are in the logs.
        del record["tool_outputs"]
    summary = {
        "tool": inspect_runner.TOOL,
        "tool_version": inspect_runner.TOOL_VERSION,
        "level": "agent",
        "run_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"),
        "server_url": url,
        "server_version": server_version,
        # Only known for a server started here, from this checkout.
        "server_code": _git_describe() if args.url is None else None,
        "model": args.model,
        "judge": args.judge,
        "repeats": args.repeats,
        "questions_version": json.loads(QUESTIONS.read_text())["version"],
        "totals": totals(runs),
        # WG guidelines §3.5: success, completeness, time, efficiency, service
        # impact; the run's conditions; and what is not measured.
        "measures": measures(runs),
        "conditions": conditions(inspect_runner, url),
        "unavailable": UNAVAILABLE,
        "runs": runs,
    }

    folder = RESULTS if args.keep else RESULTS / "local"
    folder.mkdir(parents=True, exist_ok=True)
    run_at = summary["run_at"].replace(":", "-")
    path = folder / f"{run_at}_agent.json"
    path.write_text(json.dumps(summary, indent=2) + "\n")

    print(f"\n{report(runs)}\nSaved to {path.relative_to(PROJECT)}")
    return 0


def load_questions(ids: str | None = None) -> list[dict[str, Any]]:
    """The questions in questions.json, or only those with the given IDs."""
    questions = json.loads(QUESTIONS.read_text())["questions"]
    if ids is None:
        return questions
    wanted = [question_id.strip() for question_id in ids.split(",")]
    unknown = set(wanted) - {question["id"] for question in questions}
    if unknown:
        sys.exit(f"Unknown question IDs: {', '.join(sorted(unknown))}")
    return [question for question in questions if question["id"] in wanted]


def classify(record: dict[str, Any]) -> str:
    """pass, fail, not_attempted (said it did not know), not_counted (failed
    while EBI Search was down) or error."""
    if record["passed"] is None:
        return "error"
    if record["passed"]:
        return "pass"
    ebi_down = any(
        marker in text for text in record["tool_outputs"] for marker in _EBI_UNAVAILABLE
    )
    if ebi_down:
        return "not_counted"
    return "not_attempted" if record.get("outcome") == "not_attempted" else "fail"


def totals(runs: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """How many answers had each result, with and without the tools."""
    counts = {setup: dict.fromkeys(RESULT_KINDS, 0) for setup in SETUPS}
    for record in runs:
        counts[record["setup"]][record["result"]] += 1
    return counts


def from_tool_outputs(outputs: list[str]) -> dict[str, int]:
    """From the tools' answers: how many reached EBI Search (not answered from
    the server's memory), and how many were refused by a rate limit."""
    return {
        "tool_results_reaching_ebi_search": sum(
            any(int(ms) > 0 for ms in _EBI_SEARCH_MS.findall(text)) for text in outputs
        ),
        "rate_limited": sum(
            any(marker in text for marker in _RATE_LIMITED) for text in outputs
        ),
    }


def completeness(record: dict[str, Any], question: dict[str, Any]) -> float | None:
    """The share of the IDs a question expects that the answer named; None when
    the question lists none (marked by the judge) or the answer was not checked."""
    expected = question.get("expected_ids") or []
    if not expected or record.get("marked_by") != "code" or record["passed"] is None:
        return None
    return round(len(record.get("ids_found") or []) / len(expected), 3)


def measures(runs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The WG's benchmark measures (guidelines §3.5), with and without the tools.

    Success counts every scheduled answer, including errors and those not
    counted; tokens per pass divide every answer's tokens by the passes.
    """
    result = {}
    for setup in SETUPS:
        mine = [record for record in runs if record["setup"] == setup]
        passes = sum(record["result"] == "pass" for record in mine)
        tokens = sum(record.get("tokens") or 0 for record in mine)
        complete = [
            r["completeness"] for r in mine if r.get("completeness") is not None
        ]
        seconds = [record.get("seconds") or 0 for record in mine]
        result[setup] = {
            "success": {
                "passed": passes,
                "scheduled": len(mine),
                "percent": round(100 * passes / len(mine), 1) if mine else None,
            },
            "completeness": {
                "answers_checked": len(complete),
                "average": round(statistics.mean(complete), 3) if complete else None,
            },
            "time_seconds": {
                "total": round(sum(seconds), 1),
                "median": statistics.median(seconds) if seconds else None,
                "limits_hit": sum(
                    record.get("limit_hit") is not None for record in mine
                ),
                "errors": sum(record["result"] == "error" for record in mine),
            },
            "efficiency": {
                "tokens": tokens,
                "tokens_per_pass": round(tokens / passes) if passes else None,
                "tool_calls": sum(record.get("tool_calls") or 0 for record in mine),
                "retries": sum(record.get("retries") or 0 for record in mine),
            },
            "service_impact": {
                "tool_errors": sum(record.get("tool_errors") or 0 for record in mine),
                "tool_results_reaching_ebi_search": sum(
                    record.get("tool_results_reaching_ebi_search") or 0
                    for record in mine
                ),
                "rate_limit_events": sum(
                    record.get("rate_limited") or 0 for record in mine
                ),
            },
        }
    return result


def conditions(runner: Any, url: str) -> dict[str, Any]:
    """How the run was set up (WG guidelines §3.5)."""
    from importlib.metadata import version

    return {
        "client": f"{runner.TOOL} {runner.TOOL_VERSION}, with the mcp library "
        f"{version('mcp')}",
        "mcp_protocol_version": "chosen by the mcp library's client; not recorded",
        "system_prompt": "none: the AI gets only the question and the server's tools",
        "tools_offered": _tools_offered(url),
        "message_limit": runner.MESSAGE_LIMIT,
        "time_limit": "none",
        "judge_settings": "effort low",
        "cache": "not controlled: the server keeps answers for up to a minute (global "
        "search counts up to 6 hours), so repeats may be answered from its memory",
    }


def _tools_offered(url: str) -> list[str] | None:
    """The tools the server offers, as listed to the AI; None if it cannot say."""
    import asyncio

    from mcp import Client

    async def names() -> list[str]:
        async with Client(url) as client:
            return [tool.name for tool in (await client.list_tools()).tools]

    try:
        return asyncio.run(names())
    except Exception:  # the run's results matter more than this detail
        return None


def report(runs: list[dict[str, Any]]) -> str:
    """One line per question: passes out of counted answers, per setup."""
    lines = ["Question   with tools   without tools"]
    for question in dict.fromkeys(record["question"] for record in runs):
        cells = []
        for setup in SETUPS:
            mine = [
                r for r in runs if r["question"] == question and r["setup"] == setup
            ]
            counted = [
                r for r in mine if r["result"] in ("pass", "fail", "not_attempted")
            ]
            passed = sum(r["result"] == "pass" for r in counted)
            cell = f"{passed} of {len(counted)}"
            declined = sum(r["result"] == "not_attempted" for r in counted)
            if declined:
                cell += f" ({declined} not attempted)"
            if len(counted) < len(mine):
                cell += f" ({len(mine) - len(counted)} not counted)"
            cells.append(cell)
        lines.append(f"{question:<10} {cells[0]:<12} {cells[1]}")
    return "\n".join(lines)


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
    """The checkout's code, e.g. v0.6.2-1-g3076d5c-dirty (see run_conformance.py)."""
    try:
        result = subprocess.run(
            ["git", "describe", "--tags", "--always", "--dirty"],
            cwd=AGENT,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return os.environ.get("CI_COMMIT_SHORT_SHA")
    return result.stdout.strip() or None


if __name__ == "__main__":
    sys.exit(main())
