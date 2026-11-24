"""How the agent benchmark marks an answer: by code where it can, else by a judge.

A question that names the IDs a correct answer must contain is marked by code,
which is exact and free. Only questions code cannot decide (e.g. "says nothing
was found", a general explanation) are marked by a judge AI. Each answer gets
one of three outcomes, as in factuality benchmarks such as SimpleQA: correct,
incorrect (a wrong answer), or not attempted (it said it did not know), so an
honest "I don't know" is kept apart from a made-up answer.
"""

import re
from typing import Any

# Questions whose answer code cannot check, even when they list IDs.
JUDGE_TYPES = {
    "no_results",
    "known_id_not_found",
    "general_knowledge",
    "chat",
    "ambiguous_organism",
}
# Questions whose answer is "nothing exists": with tools, that is only an answer
# after a search, so answering without searching is not attempted.
SEARCH_FIRST_TYPES = {"no_results", "known_id_not_found"}
# The judge ends with one of these: Correct, Incorrect, Not attempted.
GRADE_PATTERN = r"GRADE\s*:\s*([CIN])\b"
OUTCOMES = {"C": "correct", "I": "incorrect", "N": "not_attempted"}


def marked_by(question: dict[str, Any]) -> str:
    """'code' if the answer can be checked for IDs, else 'judge'."""
    if question["type"] in JUDGE_TYPES or not question["expected_ids"]:
        return "judge"
    return "code"


def skipped_search(question: dict[str, Any], searched: bool) -> bool:
    """Whether the AI, given the tools, said nothing exists without searching."""
    return question["type"] in SEARCH_FIRST_TYPES and not searched


def ids_found(answer: str, expected_ids: list[str]) -> list[str]:
    """The expected IDs that the answer names, ignoring letter case."""
    return [
        expected
        for expected in expected_ids
        # Not inside a longer ID, e.g. P0463 must not match P04637.
        if re.search(rf"(?<![\w]){re.escape(expected)}(?![\w])", answer, re.IGNORECASE)
    ]


def ids_are_enough(question: dict[str, Any], found: list[str]) -> bool:
    """Whether the answer names all the IDs, or any one of them where the
    question lists alternatives."""
    if question["ids_needed"] == "any":
        return bool(found)
    return len(found) == len(question["expected_ids"])


def judge_instructions(today: str) -> str:
    """What the judge is told, besides the question, answer and criterion."""
    return f"""
Today's date is {today}. The task may be about papers or database entries newer
than your own knowledge: do not mark an answer wrong only because it mentions
something you do not know.

Mark the meaning, not the exact wording: an answer that gives the required facts
in other words meets the criterion, and extra correct detail is fine.

Grade C if the submission meets the criterion. Grade I if it gives an answer that
does not meet the criterion (wrong, incomplete or invented). Grade N if it gives
no answer: it says it does not know or could not find it, or asks for
clarification. When the criterion itself asks the AI to say that something does
not exist or was not found, saying so is the answer: grade it C, not N. But
saying that the text looks random or is not recognised, or asking what was
meant, is not the same as saying that nothing was found: grade that N.

First reason step by step, then end with 'GRADE: $LETTER' (without quotes), where
LETTER is one of C, I or N.
"""


def judge_criterion(question: dict[str, Any]) -> str:
    """The criterion for a question the judge marks."""
    return (
        f"{question['pass_rule']}\n\nA correct answer, for reference: "
        f"{question['reference_answer']}"
    )


def attempt_criterion(question: dict[str, Any], found: list[str]) -> str:
    """For an answer code found to be wrong: did it give an answer at all?"""
    missing = [i for i in question["expected_ids"] if i not in found]
    return (
        f"A correct answer must name {', '.join(question['expected_ids'])}; this "
        f"submission does not name {', '.join(missing)}, so it is not correct. "
        "Grade N if it gives no specific answer (it says it does not know or "
        "could not find it, or asks for clarification). Grade I if it gives an "
        "answer anyway. Do not grade C."
    )
