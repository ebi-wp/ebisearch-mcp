"""Tests for the ebi_ebisearch_get_cross_references tool, as an AI client sees it."""

import logging
from collections.abc import Callable

import pytest
from mcp import Client

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.server import create_server
from ebisearch_mcp.tools.cross_references import TOOL_NAME

pytestmark = pytest.mark.anyio

FakeEBI = Callable[..., EBISearchClient]


async def call(fake_ebi: FakeEBI, arguments: dict) -> object:
    async with Client(create_server(Settings(), client=fake_ebi())) as client:
        return await client.call_tool(TOOL_NAME, arguments)


async def test_tool_is_listed_with_its_limits_and_guidance(fake_ebi: FakeEBI) -> None:
    async with Client(create_server(Settings(), client=fake_ebi())) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}

    tool = tools[TOOL_NAME]
    schema = tool.input_schema["properties"]
    assert tool.annotations.read_only_hint is True
    assert set(tool.input_schema["required"]) == {"domain", "ids"}
    assert schema["ids"]["maxItems"] == 10
    assert "ctx" not in schema
    assert "one direction only" in tool.description
    assert "Do not conclude that nothing is related" in tool.description
    assert "results" in tool.output_schema["properties"]


async def test_returns_linked_domains_then_linked_entries(fake_ebi: FakeEBI) -> None:
    overview = await call(fake_ebi, {"domain": "uniprot", "ids": ["P38398"]})
    linked = await call(
        fake_ebi, {"domain": "pdbe", "ids": ["1jm7"], "target_domain": "uniprot"}
    )

    assert overview.is_error is False
    [links] = overview.structured_content["results"]
    assert links["linked_domains"][0]["domain"] == "interpro7_domain"
    assert linked.is_error is False
    target = linked.structured_content["results"][0]["target"]
    assert target["linked_entries"][0]["url"] == (
        "https://www.ebi.ac.uk/ebisearch/search?query=P38398&db=uniprot"
    )


async def test_a_prefixed_id_finds_the_same_links(fake_ebi: FakeEBI) -> None:
    result = await call(fake_ebi, {"domain": "uniprot", "ids": ["uniprot:P38398"]})

    [links] = result.structured_content["results"]
    assert links["id"] == "P38398"
    assert result.structured_content["not_found"] == []


async def test_with_no_links_entries_mentioning_the_id_are_returned(
    fake_ebi: FakeEBI,
) -> None:
    result = await call(
        fake_ebi, {"domain": "uniprot", "ids": ["P38398"], "target_domain": "pdbe"}
    )

    data = result.structured_content
    target = data["results"][0]["target"]
    assert target["total_linked"] == 0
    assert target["mentioned_in"]
    assert any("not confirmed" in note for note in data["notes"])


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"domain": "uniprot", "ids": []}, "ids"),
        ({"domain": "uniprotkb", "ids": ["P38398"]}, "Did you mean"),
        ({"domain": "uniprot", "ids": ["P38398"], "start": 10}, "target_domain"),
        (
            {"domain": "uniprot", "ids": ["P38398"], "target_domain": "pdb"},
            "Target domain",
        ),
    ],
)
async def test_invalid_requests_are_explained_to_the_ai(
    fake_ebi: FakeEBI, arguments: dict, message: str
) -> None:
    result = await call(fake_ebi, arguments)

    assert result.is_error is True
    assert message in result.content[0].text


async def test_every_call_is_logged(
    fake_ebi: FakeEBI, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="ebisearch_mcp"):
        await call(
            fake_ebi,
            {
                "domain": "uniprot",
                "ids": ["P38398", "NOTREAL1"],
                "target_domain": "pdbe",
            },
        )

    [record] = [r for r in caplog.records if r.getMessage() == "tool call"]
    assert record.tool == TOOL_NAME
    assert record.arguments["target_domain"] == "pdbe"
    assert record.entries_found == 1
    assert record.not_found == 1
    assert record.mentions_returned > 0
    assert record.outcome == "success"
