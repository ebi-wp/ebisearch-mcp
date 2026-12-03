"""Tests for the ebi_ebisearch_get_matching_entries tool, as an AI client sees it."""

import logging
from collections.abc import Callable

import pytest
from mcp import Client

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.server import create_server
from ebisearch_mcp.tools.multi_search import TOOL_NAME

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
    assert set(tool.input_schema["required"]) == {"query", "domains"}
    assert schema["domains"]["maxItems"] == 10
    assert "ctx" not in schema
    assert "do not conclude that nothing exists" in tool.description
    assert "not by how many hits" in tool.description
    assert "results" in tool.output_schema["properties"]


async def test_returns_entries_with_ids_fields_and_links(fake_ebi: FakeEBI) -> None:
    result = await call(
        fake_ebi,
        {"query": "brca1", "domains": ["uniprot", "hgnc"], "entries_per_domain": 3},
    )

    assert result.is_error is False
    uniprot, hgnc = result.structured_content["results"]
    assert uniprot["domain_name"] == "UniProtKB"
    assert uniprot["returned"] == len(uniprot["entries"])
    assert uniprot["entries"][0]["url"] == (
        "https://www.ebi.ac.uk/ebisearch/search?query=P38398&db=uniprot"
    )
    assert hgnc["entries"][0]["fields"]["gd_app_sym"] == "BRCA1"
    assert hgnc["field_descriptions"]["gd_app_sym"] == "Approved symbol"


async def test_failures_are_reported_alongside_results(fake_ebi: FakeEBI) -> None:
    result = await call(fake_ebi, {"query": "brca1", "domains": ["pdbe", "uniref"]})

    data = result.structured_content
    assert result.is_error is False
    assert [r["domain"] for r in data["results"]] == ["pdbe"]
    assert data["failures"][0]["domain"] == "uniref"


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"query": "", "domains": ["uniprot"]}, "search text is empty"),
        ({"query": "brca1", "domains": []}, "domains"),
        ({"query": "brca1", "domains": ["uniprot"], "start": -1}, "start"),
        (
            {"query": "brca1", "domains": ["uniprot"], "entries_per_domain": 99},
            "entries_per_domain",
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
        await call(fake_ebi, {"query": "brca1", "domains": ["uniprot", "uniref"]})

    [record] = [r for r in caplog.records if r.getMessage() == "tool call"]
    assert record.tool == TOOL_NAME
    assert record.arguments["domains"] == ["uniprot", "uniref"]
    assert record.entries_returned == 10
    assert record.domains_failed == 1
    assert record.outcome == "partial"


async def test_the_answer_says_how_long_it_took_and_how_much_was_ebi_search(
    fake_ebi: FakeEBI,
) -> None:
    async with Client(create_server(Settings(), client=fake_ebi())) as client:
        first = await client.call_tool(
            TOOL_NAME, {"query": "brca1", "domains": ["uniprot"]}
        )
        again = await client.call_tool(
            TOOL_NAME, {"query": "brca1", "domains": ["uniprot"]}
        )

    timing = first.structured_content["source"]["timing"]
    assert 0 <= timing["ebi_search_ms"] <= timing["server_ms"]
    # The same search again comes from the server's cache: no EBI Search wait.
    assert again.structured_content["source"]["timing"]["ebi_search_ms"] == 0


async def test_each_domain_says_which_release_was_searched(fake_ebi: FakeEBI) -> None:
    async with Client(create_server(Settings(), client=fake_ebi())) as client:
        result = await client.call_tool(
            "ebi_ebisearch_get_matching_entries",
            {"query": "brca1", "domains": ["uniprot", "pdbe"]},
        )

    releases = {r["domain"]: r["release"] for r in result.structured_content["results"]}
    assert releases["uniprot"]["version"] == "2026_04"
    assert releases["uniprot"]["home_page"] == "https://www.uniprot.org"
    # The saved domain list has no release facts for PDBe.
    assert releases["pdbe"] is None
