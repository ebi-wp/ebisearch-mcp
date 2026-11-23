"""Checks that the agent question set (benchmarks/levels/agent/questions.json) is
well formed (no EBI Search calls)."""

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from ebisearch_mcp.tools import (
    cross_references,
    get_entries,
    global_search,
    multi_search,
)

QUESTIONS_FILE = (
    Path(__file__).parent.parent / "benchmarks" / "levels" / "agent" / "questions.json"
)
FIELDS = {
    "id",
    "question",
    "type",
    "reference_answer",
    "expected_domains",
    "expected_ids",
    "expected_tools",
    "ids_needed",
    "pass_rule",
    "verified_on",
    "notes",
}
TYPES = {
    "simple",
    "complex",
    "known_id",
    "known_id_not_found",
    "links_between_entries",
    "no_results",
    "misspelt",
    "very_long",
    "recent_data",
    "general_knowledge",
    # Added in version 2, from searches seen on the EBI Search website.
    "entry_name",
    "tool_lookup",
    "drug",
    "ambiguous_organism",
    "person",
    "chat",
}
TOOLS = {
    global_search.TOOL_NAME,
    multi_search.TOOL_NAME,
    get_entries.TOOL_NAME,
    cross_references.TOOL_NAME,
}


def load_questions() -> list[dict[str, Any]]:
    return json.loads(QUESTIONS_FILE.read_text())["questions"]


QUESTIONS = load_questions()


def test_question_ids_are_unique() -> None:
    ids = [question["id"] for question in QUESTIONS]

    assert len(ids) == len(set(ids)), f"repeated IDs: {ids}"


@pytest.mark.parametrize("question", QUESTIONS, ids=lambda question: question["id"])
def test_question_is_complete(question: dict[str, Any]) -> None:
    assert set(question) == FIELDS
    assert question["question"].strip()
    assert question["reference_answer"].strip()
    assert question["pass_rule"].strip()


@pytest.mark.parametrize("question", QUESTIONS, ids=lambda question: question["id"])
def test_question_uses_known_values(question: dict[str, Any]) -> None:
    assert question["type"] in TYPES
    assert set(question["expected_tools"]) <= TOOLS
    assert question["ids_needed"] in {"all", "any"}
    date.fromisoformat(question["verified_on"])
