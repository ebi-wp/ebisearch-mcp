"""The part of the agent benchmark that uses Inspect AI.

Everything Inspect-specific is here, so another tool (e.g. Karenina) could be
added as another runner with the same `run` function, without changing the
questions or the saved results.
"""

from importlib.metadata import version
from pathlib import Path
from typing import Any

from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.log import EvalSample, resolve_sample_attachments
from inspect_ai.model import ChatMessageAssistant, ChatMessageTool
from inspect_ai.scorer import CORRECT, model_graded_qa
from inspect_ai.solver import generate, use_tools
from inspect_ai.tool import mcp_server_http

TOOL = "inspect-ai"
TOOL_VERSION = version("inspect-ai")
# Most messages in one conversation, so an AI stuck calling tools still stops.
_MESSAGE_LIMIT = 40


def run(
    questions: list[dict[str, Any]],
    url: str,
    model: str,
    judge: str,
    repeats: int,
    log_dir: Path,
) -> list[dict[str, Any]]:
    """Ask every question with and without the server's tools, `repeats` times.

    Returns one record per answer: the question, setup, repeat, whether the
    judge passed it (None if the run failed), the tools used, what the tools
    returned, the answer, the judge's explanation, the time and the tokens.
    """
    tasks = [_task(questions, judge, url=None), _task(questions, judge, url=url)]
    logs = eval(
        tasks,
        model=model,
        epochs=repeats,
        log_dir=str(log_dir),
        message_limit=_MESSAGE_LIMIT,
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
            # The judge checks the answer against the question's pass rule.
            Sample(
                id=question["id"],
                input=question["question"],
                target=question["pass_rule"],
            )
            for question in questions
        ],
        # generate() keeps calling tools until the AI gives its final answer.
        solver=[use_tools(tools), generate()],
        scorer=model_graded_qa(model=judge),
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
    return {
        "question": str(sample.id),
        "setup": setup,
        "repeat": sample.epoch,
        "passed": None if sample.error or score is None else score.value == CORRECT,
        "error": sample.error.message if sample.error else None,
        "tools_used": tool_calls,
        "tool_outputs": tool_outputs,
        "answer": sample.output.completion,
        "judge_explanation": score.explanation if score else None,
        "seconds": round(sample.total_time or 0, 1),
        "tokens": sum(usage.total_tokens for usage in sample.model_usage.values()),
    }
