"""Helpers for cleaning up text from EBI Search."""

import html
import re
from typing import Any

_TAG = re.compile(r"<[^>]+>")
_SPACES = re.compile(r"\s+")


def clean_text(text: str) -> str:
    """Plain text: no HTML tags or entities, single spaces."""
    return _SPACES.sub(" ", html.unescape(_TAG.sub(" ", text))).strip()


def first_text(values: Any) -> str | None:
    """EBI Search gives field values as lists; join them into one text, or None.

    Empty and repeated values are dropped.
    """
    if not values:
        return None
    if isinstance(values, str):
        values = [values]
    texts = dict.fromkeys(clean_text(str(value)) for value in values)
    return "; ".join(text for text in texts if text) or None


def shorten(text: str | None, max_chars: int) -> str | None:
    """Cut long text at a word boundary, marking the cut with an ellipsis."""
    if text is None or len(text) <= max_chars:
        return text
    cut = text[: max_chars - 1].rsplit(" ", 1)[0].rstrip(" ,;:.")
    return f"{cut}…"
