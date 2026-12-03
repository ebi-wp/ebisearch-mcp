"""Keeping answers small enough for MCP apps to read.

Apps limit how much of one tool answer they take in (a 62,000-character answer
of 25 PRIDE entries was too big for one app in testing, December 2026). An
answer is sent as indented JSON text, which is what is measured here.

- Answers listing entries: entries are left out from the end of the longest
  lists, and each shortened list's `next_start` continues where it now stops,
  so nothing is lost: the rest is one call away.
- The list of domains with results: every domain stays (the AI chooses from
  them); their descriptions are shortened instead.

Results are cached and shared between calls, so they are copied, never changed.
"""

import json

from pydantic import BaseModel

from ebisearch_mcp.helpers.text import shorten
from ebisearch_mcp.models.cross_references import (
    CrossReferencesResult,
    TargetLinks,
)
from ebisearch_mcp.models.global_search import GlobalSearchResult
from ebisearch_mcp.models.multi_search import DomainResult, MultiSearchResult

# Room kept for what is added after fitting: the note saying what was left
# out, and the call's timing.
_ROOM = 500
# Descriptions of domains are tried at these lengths, longest first.
_DESCRIPTION_LENGTHS = (80, 50, 30)


def answer_chars(result: BaseModel) -> int:
    """How long the answer is as an app receives it: the text the MCP library
    sends, indented JSON."""
    return len(json.dumps(result.model_dump(mode="json"), indent=2))


def _left_out_note(left_out: int, max_chars: int, how: str) -> str:
    entries = "entry was" if left_out == 1 else "entries were"
    return (
        f"To keep this answer under {max_chars:,} characters, which MCP apps can "
        f"read in one go, {left_out} more {entries} left out: {how}."
    )


def fit_multi_search(result: MultiSearchResult, max_chars: int) -> MultiSearchResult:
    """The result, with entries left out from the end of the longest domain
    lists until it fits in `max_chars`; every domain keeps at least one."""
    if answer_chars(result) <= max_chars:
        return result
    results: list[DomainResult] = [
        r.model_copy(update={"entries": list(r.entries)}) for r in result.results
    ]
    fitted = result.model_copy(update={"results": results})
    left_out = 0
    while answer_chars(fitted) > max_chars - _ROOM:
        longest = max(results, key=lambda r: len(r.entries), default=None)
        if longest is None or len(longest.entries) <= 1:
            break
        longest.entries.pop()
        left_out += 1
    for r in results:
        if len(r.entries) < r.returned:
            r.returned = len(r.entries)
            r.next_start = r.start + r.returned
    note = _left_out_note(
        left_out, max_chars, "get them with that domain's `next_start`"
    )
    return fitted.model_copy(update={"notes": [*result.notes, note]})


def fit_cross_references(
    result: CrossReferencesResult, max_chars: int
) -> CrossReferencesResult:
    """The result, with linked entries (or entries mentioning the ID) left out
    from the end of the longest lists until it fits in `max_chars`; every entry
    asked about keeps at least one."""
    if answer_chars(result) <= max_chars:
        return result
    results = []
    targets: list[TargetLinks] = []
    for r in result.results:
        if r.target is None:
            results.append(r)
            continue
        target = r.target.model_copy(
            update={
                "linked_entries": list(r.target.linked_entries),
                "mentioned_in": list(r.target.mentioned_in),
            }
        )
        targets.append(target)
        results.append(r.model_copy(update={"target": target}))
    fitted = result.model_copy(update={"results": results})

    def length(t: TargetLinks) -> int:
        return len(t.linked_entries) + len(t.mentioned_in)

    left_out = 0
    while answer_chars(fitted) > max_chars - _ROOM:
        longest = max(targets, key=length, default=None)
        if longest is None or length(longest) <= 1:
            break
        (longest.mentioned_in or longest.linked_entries).pop()
        left_out += 1
    for t in targets:
        kept = len(t.linked_entries)
        if kept < t.returned:
            # Continue at the first entry left out, in EBI Search's own list.
            positions = t._positions
            t.next_start = positions[kept] if kept < len(positions) else t.start + kept
            t.returned = kept
    note = _left_out_note(
        left_out,
        max_chars,
        "get more linked entries with that ID's `next_start`, and more entries "
        "mentioning an ID with ebi_ebisearch_get_matching_entries",
    )
    return fitted.model_copy(update={"notes": [*result.notes, note]})


def fit_global_search(result: GlobalSearchResult, max_chars: int) -> GlobalSearchResult:
    """The result, with domain descriptions shortened until it fits in
    `max_chars`; every domain stays."""
    if answer_chars(result) <= max_chars:
        return result
    fitted = result
    for length in _DESCRIPTION_LENGTHS:
        fitted = result.model_copy(
            update={
                "domains": [
                    d.model_copy(update={"description": shorten(d.description, length)})
                    for d in result.domains
                ],
                "unavailable_domains": [
                    d.model_copy(update={"description": shorten(d.description, length)})
                    for d in result.unavailable_domains
                ],
            }
        )
        if answer_chars(fitted) <= max_chars - _ROOM:
            break
    note = (
        f"Domain descriptions are shortened to keep this answer under "
        f"{max_chars:,} characters; ebi_ebisearch_get_instructions with a domain "
        "describes it in full."
    )
    return fitted.model_copy(update={"notes": [*result.notes, note]})
