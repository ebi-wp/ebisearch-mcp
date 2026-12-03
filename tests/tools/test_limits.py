"""Every tool says its limits, taken from the settings, so the description is
always what the server does (guidelines §4.4, §5.4, §9.3)."""

from collections.abc import Callable

import pytest
from mcp import Client

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.server import create_server, instructions

pytestmark = pytest.mark.anyio

FakeEBI = Callable[..., EBISearchClient]


async def descriptions(settings: Settings, fake_ebi: FakeEBI) -> dict[str, str]:
    async with Client(create_server(settings, client=fake_ebi())) as client:
        return {
            tool.name: tool.description for tool in (await client.list_tools()).tools
        }


async def test_every_tool_ends_with_its_limits_and_the_rate_limit(
    fake_ebi: FakeEBI,
) -> None:
    for name, text in (await descriptions(Settings(), fake_ebi)).items():
        limits = text.split("\n\nLimits: ")[1]
        assert "at most 30 tool calls a minute from one caller" in limits, name


async def test_the_limits_follow_the_settings(fake_ebi: FakeEBI) -> None:
    settings = Settings(
        multi_search_max_entries=40,
        multi_search_max_domains=7,
        get_entries_max_ids=12,
        rate_limit_per_minute=25,
    )
    text = await descriptions(settings, fake_ebi)

    assert "up to 7 domains" in text["ebi_ebisearch_get_matching_entries"]
    assert (
        "at most 40 (and at most 200 in all"
        in text["ebi_ebisearch_get_matching_entries"]
    )
    assert "up to 12 IDs" in text["ebi_ebisearch_get_entries_by_id"]
    assert (
        "at most 25 tool calls a minute" in text["ebi_ebisearch_get_matching_domains"]
    )


async def test_inputs_state_their_default_and_maximum(fake_ebi: FakeEBI) -> None:
    async with Client(create_server(Settings(), client=fake_ebi())) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}

    def described(tool: str, argument: str) -> str:
        return tools[tool].input_schema["properties"][argument]["description"]

    assert "(default 10, at most 50)" in described(
        "ebi_ebisearch_get_matching_entries", "entries_per_domain"
    )
    assert "(at most 10)" in described("ebi_ebisearch_get_matching_entries", "domains")
    assert "at most 20" in described("ebi_ebisearch_get_entries_by_id", "ids")
    assert "at most 10" in described("ebi_ebisearch_get_cross_references", "ids")
    assert "(default 10, at most 50)" in described(
        "ebi_ebisearch_get_cross_references", "entries_per_page"
    )


def test_instructions_give_the_rate_limit_unless_there_is_none() -> None:
    assert "at most 30 tool calls a minute" in instructions(Settings())
    assert "tool calls a minute" not in instructions(Settings(rate_limit_per_minute=0))
