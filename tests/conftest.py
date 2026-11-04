"""Shared test setup.

Every test starts from the same clean settings, whatever is in the developer's
own environment or .env file, so tests behave identically on every machine and
in CI. EBI Search is never called: a fake answers from saved real answers.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx2
import pytest

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings, get_settings

FIXTURES = Path(__file__).parent / "fixtures"
SAVED_DOMAINS = ["uniprot", "hgnc", "europepmc", "ensembl_gene", "pdbe"]
# Saved cross-reference answers: (domain, entry ID, target domain) -> file.
SAVED_LINKS = {
    ("uniprot", "p38398", None): "xref_uniprot_P38398.json",
    ("uniprot", "p38398", "pdbe"): "xref_uniprot_P38398_pdbe.json",
    ("pdbe", "1jm7", "uniprot"): "xref_pdbe_1jm7_uniprot.json",
}

Handler = Callable[[httpx2.Request], Any]


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove any setting from the environment and ignore the local .env file.

    Retries happen without a pause, so tests of failures stay fast.
    """
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("RETRY_DELAY_SECONDS", "0")
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make any attempt to reach the real network fail loudly."""

    async def refuse(self: Any, request: httpx2.Request) -> httpx2.Response:
        raise RuntimeError(f"Tests must not call the real network: {request.url}")

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", refuse)


@pytest.fixture
def anyio_backend() -> str:
    """Run async tests with asyncio, the event loop the server uses."""
    return "asyncio"


@pytest.fixture
def brca1_response() -> Any:
    """A real EBI Search answer for "brca1", saved so tests never call EBI Search."""
    return load_fixture("global_search_brca1.json")


@pytest.fixture
def p53_partial_response() -> Any:
    """A real answer where EBI Search could not count some domains (-1)."""
    return load_fixture("global_search_p53_partial.json")


@pytest.fixture
def catalogue_response() -> Any:
    """EBI Search's list of domains, with field details for the saved domains."""
    return load_fixture("catalogue.json")


@pytest.fixture
def domain_responses() -> dict[str, Any]:
    """Real answers for "brca1" from single domains, 10 entries each."""
    return {
        domain: load_fixture(f"domain_{domain}_brca1.json") for domain in SAVED_DOMAINS
    }


@pytest.fixture
def link_responses() -> dict[str, Any]:
    """Real cross-reference answers, by file name: BRCA1's linked domains, its
    (missing) links to PDBe, and PDBe structure 1JM7's links to UniProt."""
    return {
        name.removesuffix(".json"): load_fixture(name) for name in SAVED_LINKS.values()
    }


@pytest.fixture
def fake_ebi(
    catalogue_response: Any, brca1_response: Any, domain_responses: dict[str, Any]
) -> Callable[..., EBISearchClient]:
    """Build a client whose requests go to a fake EBI Search.

    The fake answers the domain list, global searches, single-domain searches,
    requests for entries by ID and cross-references from saved real answers.
    Pass `handler` to answer searches and entry requests yourself, and
    `catalogue=False` to make the domain list unavailable.
    """

    def saved_entries(request: httpx2.Request) -> httpx2.Response:
        """Answer an entry request with the matching saved entries, if any."""
        domain, _, ids = request.url.path.rsplit("/", 3)[-3:]
        wanted = {entry_id.lower() for entry_id in ids.split(",")}
        entries = [
            entry
            for entry in domain_responses.get(domain, {}).get("entries", [])
            if {entry["id"].lower(), entry.get("acc", "").lower()} & wanted
        ]
        return httpx2.Response(200, json={"entries": entries})

    def saved_links(request: httpx2.Request) -> httpx2.Response:
        """Answer a cross-reference request from the saved answers, if any."""
        before, _, after = request.url.path.partition("/xref")
        domain, _, entry_id = before.rsplit("/", 3)[-3:]
        target = after.strip("/") or None
        name = SAVED_LINKS.get((domain, entry_id.lower(), target))
        if name is not None:
            return httpx2.Response(200, json=load_fixture(name))
        return httpx2.Response(
            200, json={"domains": []} if target is None else {"entries": []}
        )

    def build(
        handler: Handler | None = None, *, catalogue: bool = True, **settings: Any
    ) -> EBISearchClient:
        def answer(request: httpx2.Request) -> Any:
            if "/entry/" in request.url.path:
                if handler is not None:
                    return handler(request)
                if "/xref" in request.url.path:
                    return saved_links(request)
                return saved_entries(request)
            if "query" not in request.url.params:
                if catalogue:
                    return httpx2.Response(200, json=catalogue_response)
                return httpx2.Response(503)
            if handler is not None:
                return handler(request)
            domain = request.url.path.rstrip("/").rsplit("/", 1)[-1]
            if domain == "rest":
                return httpx2.Response(200, json=brca1_response)
            if domain in domain_responses:
                return httpx2.Response(200, json=domain_responses[domain])
            return httpx2.Response(200, json={"hitCount": 0, "entries": []})

        config = Settings(**settings)
        http = httpx2.AsyncClient(
            base_url=str(config.ebisearch_base_url),
            transport=httpx2.MockTransport(answer),
        )
        return EBISearchClient(config, http=http)

    return build
