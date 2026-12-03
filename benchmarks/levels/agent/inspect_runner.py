"""The part of the agent benchmark that uses Inspect AI.

Everything Inspect-specific is here, so another tool (e.g. Karenina) could be
added as another runner with the same `run` function, without changing the
questions or the saved results.
"""

from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

import marking
from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.log import EvalSample, resolve_sample_attachments
from inspect_ai.model import (
    ChatMessageAssistant,
    ChatMessageTool,
    GenerateConfig,
    get_model,
)
from inspect_ai.scorer import (
    CORRECT,
    INCORRECT,
    NOANSWER,
    Score,
    Scorer,
    Target,
    accuracy,
    model_graded_qa,
    scorer,
)
from inspect_ai.solver import TaskState, generate, use_tools
from inspect_ai.tool import mcp_server_http

TOOL = "inspect-ai"
TOOL_VERSION = version("inspect-ai")
# Most messages in one conversation, so an AI stuck calling tools still stops.
MESSAGE_LIMIT = 40


def run(
    questions: list[dict[str, Any]],
    url: str,
    model: str,
    judge: str,
    repeats: int,
    log_dir: Path,
) -> list[dict[str, Any]]:
    """Ask every question with and without the server's tools, `repeats` times.

    Returns one record per answer: the question, setup, repeat, whether it was
    correct (None if the run failed), the tools used, what the tools
    returned, the answer, its outcome and how it was marked, the explanation,
    the time and the tokens.
    """
    tasks = [_task(questions, judge, url=None), _task(questions, judge, url=url)]
    logs = eval(
        tasks,
        model=model,
        epochs=repeats,
        log_dir=str(log_dir),
        message_limit=MESSAGE_LIMIT,
        fail_on_error=False,
    )
    return [
        _record(log.eval.task, resolve_sample_attachments(sample))
        for log in logs
        for sample in log.samples or []
    ]


def _task(questions: list[dict[str, Any]], judge: str, url: str | None) -> Task:
    tools = [mcp_server_http(name="ebi-search", url=url)] if url else []
    return Task(
        name="with_tools" if url else "without_tools",
        dataset=[
            Sample(
                id=question["id"],
                input=question["question"],
                target=question["pass_rule"],
            )
            for question in questions
        ],
        # generate() keeps calling tools until the AI gives its final answer.
        solver=[use_tools(tools), generate()],
        scorer=mark(questions, judge, with_tools=url is not None),
    )


@scorer(metrics=[accuracy()])
def mark(questions: list[dict[str, Any]], judge: str, with_tools: bool) -> Scorer:
    """Mark each answer by code where the question lists IDs, else by the judge
    (see marking.py). Also used to mark the answers in a saved run again."""
    by_id = {question["id"]: question for question in questions}
    # Low effort keeps the judge's cost down; marking needs little reasoning.
    grade = model_graded_qa(
        instructions=marking.judge_instructions(datetime.now(UTC).date().isoformat()),
        grade_pattern=marking.GRADE_PATTERN,
        model=get_model(judge, config=GenerateConfig(effort="low")),
    )

    async def score(state: TaskState, target: Target) -> Score:
        question = by_id[str(state.sample_id)]
        answer = state.output.completion
        if with_tools and marking.skipped_search(question, _searched(state)):
            return Score(
                value=NOANSWER,
                answer=answer,
                explanation="Answered without searching.",
                metadata={"marked_by": "code", "ids_found": []},
            )
        if marking.marked_by(question) == "judge":
            judged = await grade(state, Target(marking.judge_criterion(question)))
            return _scored(judged, answer, "judge", [])

        found = marking.ids_found(answer, question["expected_ids"])
        if marking.ids_are_enough(question, found):
            return Score(
                value=CORRECT,
                answer=answer,
                explanation=f"Names {', '.join(found)}.",
                metadata={"marked_by": "code", "ids_found": found},
            )
        # Code found it wrong; the judge only decides whether it was attempted.
        judged = await grade(state, Target(marking.attempt_criterion(question, found)))
        return _scored(judged, answer, "code", found)

    return score


def _searched(state: TaskState) -> bool:
    return any(
        isinstance(message, ChatMessageAssistant) and message.tool_calls
        for message in state.messages
    )


def _scored(judged: Score, answer: str, marked_by: str, found: list[str]) -> Score:
    # A code-marked answer is never correct here, whatever the judge says.
    value = judged.value
    if marked_by == "code" and value == CORRECT:
        value = INCORRECT
    return Score(
        value=value,
        answer=answer,
        explanation=judged.explanation,
        metadata={"marked_by": marked_by, "ids_found": found},
    )


def _record(setup: str, sample: EvalSample) -> dict[str, Any]:
    score = next(iter(sample.scores.values()), None) if sample.scores else None
    tool_calls = [
        call.function
        for message in sample.messages
        if isinstance(message, ChatMessageAssistant)
        for call in message.tool_calls or []
    ]
    tool_outputs = [
        message.error.message if message.error else message.text
        for message in sample.messages
        if isinstance(message, ChatMessageTool)
    ]
    metadata = (score.metadata or {}) if score else {}
    # None if the run failed or the answer could not be marked.
    value = None if sample.error or score is None else score.value
    return {
        "question": str(sample.id),
        "setup": setup,
        "repeat": sample.epoch,
        "passed": None if value is None else value == CORRECT,
        "outcome": marking.OUTCOMES.get(str(value)),
        "marked_by": metadata.get("marked_by"),
        "ids_found": metadata.get("ids_found", []),
        "error": sample.error.message if sample.error else None,
        "tools_used": tool_calls,
        "tool_outputs": tool_outputs,
        "answer": sample.output.completion,
        "judge_explanation": score.explanation if score else None,
        "seconds": round(sample.total_time or 0, 1),
        "tokens": sum(usage.total_tokens for usage in sample.model_usage.values()),
        # WG guidelines §3.5: tool calls, failed tool calls, limits and retries.
        "tool_calls": len(tool_calls),
        "tool_errors": sum(
            1
            for message in sample.messages
            if isinstance(message, ChatMessageTool) and message.error
        ),
        # e.g. the message limit, when the AI kept calling tools.
        "limit_hit": sample.limit.type if sample.limit else None,
        # Calls to the AI that failed and were tried again.
        "retries": len(sample.error_retries or []),
    }
