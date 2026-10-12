"""Shared test setup.

Every test starts from the same clean settings, whatever is in the developer's
own environment or .env file, so tests behave identically on every machine and
in CI.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from ebisearch_mcp.config import Settings, get_settings

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove any setting from the environment and ignore the local .env file."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    get_settings.cache_clear()


@pytest.fixture
def anyio_backend() -> str:
    """Run async tests with asyncio, the event loop the server uses."""
    return "asyncio"


@pytest.fixture
def brca1_response() -> Any:
    """A real EBI Search answer for "brca1", saved so tests never call EBI Search."""
    return json.loads((FIXTURES / "global_search_brca1.json").read_text())


@pytest.fixture
def p53_partial_response() -> Any:
    """A real answer where EBI Search could not count some databases (-1)."""
    return json.loads((FIXTURES / "global_search_p53_partial.json").read_text())
