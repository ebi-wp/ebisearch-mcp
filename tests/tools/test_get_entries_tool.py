"""Tests for the ebi_ebisearch_get_entries_by_id tool, as an AI client sees it."""

import logging
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from mcp import Client

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.server import create_server
from ebisearch_mcp.tools.errors import CODE_KEY
from ebisearch_mcp.tools.get_entries import TOOL_NAME

pytestmark = pytest.mark.anyio

FakeEBI = Callable[..., EBISearchClient]


async def call(client: EBISearchClient, arguments: dict[str, Any]) -> Any:
    async with Client(create_server(Settings(), client=client)) as mcp_client:
        return await mcp_client.call_tool(TOOL_NAME, arguments)


async def test_tool_is_listed_as_read_only_with_its_limit(fake_ebi: FakeEBI) -> None:
    async with Client(create_server(Settings(), client=fake_ebi())) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}

    tool = tools[TOOL_NAME]
    assert tool.annotations.read_only_hint is True
    assert set(tool.input_schema["required"]) == {"domain", "ids"}
    assert tool.input_schema["properties"]["ids"]["maxItems"] == 20
    assert "Text is never shortened" in tool.description
    assert set(tool.input_schema["properties"]) == {"domain", "ids", "field", "start"}


async def test_returns_whole_entries_and_ids_not_found(fake_ebi: FakeEBI) -> None:
    result = await call(
        fake_ebi(), {"domain": "europepmc", "ids": ["27325824", "NOTREAL1"]}
    )

    data = result.structured_content
    assert result.is_error is False
    [entry] = data["entries"]
    assert entry["id"] == "27325824"
    assert entry["fields_continued"] == {}
    assert len(entry["fields"]["description"]) > 300
    assert data["not_found"] == ["NOTREAL1"]


async def test_a_prefixed_id_finds_the_same_entry(fake_ebi: FakeEBI) -> None:
    result = await call(fake_ebi(), {"domain": "uniprot", "ids": ["uniprot:P38398"]})

    data = result.structured_content
    [entry] = data["entries"]
    assert entry["id"] == "P38398"
    assert entry["curie"] == "uniprot:P38398"
    assert data["not_found"] == []


async def test_a_prefix_of_another_database_is_explained(fake_ebi: FakeEBI) -> None:
    result = await call(fake_ebi(), {"domain": "uniprot", "ids": ["pdb:1JM7"]})

    assert result.is_error is True
    assert result.meta[CODE_KEY] == "not_found"
    assert "belongs to the domain pdbe" in result.content[0].text


async def test_some_ids_missing_is_not_an_error(fake_ebi: FakeEBI) -> None:
    result = await call(
        fake_ebi(), {"domain": "uniprot", "ids": ["P38398", "pdb:1JM7"]}
    )

    data = result.structured_content
    assert result.is_error is False
    assert data["not_found"] == ["pdb:1JM7"]
    assert any("pdbe" in note for note in data["notes"])


async def test_no_ids_found_is_a_not_found_error(fake_ebi: FakeEBI) -> None:
    # Asking for records that do not exist is an error (guidelines §6).
    result = await call(fake_ebi(), {"domain": "uniprot", "ids": ["NOPE1", "NOPE2"]})

    assert result.is_error is True
    assert result.meta[CODE_KEY] == "not_found"
    assert result.content[0].text.startswith(
        "None of these IDs exist in uniprot: NOPE1, NOPE2."
    )


async def test_long_text_can_be_read_to_the_end_in_parts(fake_ebi: FakeEBI) -> None:
    client = fake_ebi(get_entries_max_chars=1_000)
    arguments: dict[str, Any] = {"domain": "europepmc", "ids": ["27325824"]}

    parts = []
    while True:
        result = await call(client, arguments)
        [entry] = result.structured_content["entries"]
        parts.append(entry["fields"].get("description", ""))
        if "description" not in entry["fields_continued"]:
            break
        arguments = {
            "domain": "europepmc",
            "ids": ["27325824"],
            "field": "description",
            "start": entry["fields_continued"]["description"],
        }

    whole = await call(fake_ebi(), {"domain": "europepmc", "ids": ["27325824"]})
    [full] = whole.structured_content["entries"]
    assert "".join(parts) == full["fields"]["description"]
    assert len(parts) > 1


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"domain": "uniprotkb", "ids": ["P38398"]}, "Did you mean"),
        ({"domain": "uniprot", "ids": []}, "ids"),
        (
            {"domain": "uniprot", "ids": ["P38398"], "field": "nope"},
            "not a field of uniprot",
        ),
    ],
)
async def test_invalid_requests_are_explained_to_the_ai(
    fake_ebi: FakeEBI, arguments: dict[str, Any], message: str
) -> None:
    result = await call(fake_ebi(), arguments)

    assert result.is_error is True
    assert message in result.content[0].text


async def test_unavailable_ebi_is_explained_to_the_ai(fake_ebi: FakeEBI) -> None:
    client = fake_ebi(lambda request: httpx2.Response(503))

    result = await call(client, {"domain": "uniprot", "ids": ["P38398"]})

    assert result.is_error is True
    assert "try again in a moment" in result.content[0].text


async def test_every_call_is_logged(
    fake_ebi: FakeEBI, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="ebisearch_mcp"):
        await call(fake_ebi(), {"domain": "uniprot", "ids": ["P38398", "NOTREAL1"]})

    [record] = [r for r in caplog.records if r.getMessage() == "tool call"]
    assert record.tool == TOOL_NAME
    assert record.arguments["ids"] == ["P38398", "NOTREAL1"]
    assert record.entries_returned == 1
    assert record.not_found == 1
    assert record.not_included == 0
    assert record.chars_returned > 0
