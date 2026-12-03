"""Every tool's description ends with its limits (guidelines §4.4, §5.4, §9.3).

The numbers come from the settings, so a description always says what the
server really does.
"""

from ebisearch_mcp.config import Settings


def with_limits(description: str, settings: Settings, *limits: str) -> str:
    """The tool's description, followed by its limits and the rate limit."""
    items = [*limits]
    if settings.rate_limit_per_minute:
        items.append(
            f"at most {settings.rate_limit_per_minute} tool calls a minute from "
            "one caller; above that, wait the seconds the error gives"
        )
    if not items:
        return description
    return f"{description}\n\nLimits: {'; '.join(items)}."


def answer_limit(settings: Settings) -> str:
    return (
        f"answers up to {settings.answer_max_chars:,} characters: when more entries "
        "would not fit, the rest are left out and `next_start` continues from them"
    )


def query_limit(settings: Settings) -> str:
    return f"search text up to {settings.max_query_length} characters"
