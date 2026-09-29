"""Shared test setup.

Every test starts from the same clean settings, whatever is in the developer's
own environment or .env file, so tests behave identically on every machine and
in CI.
"""

import pytest

from ebisearch_mcp.config import Settings, get_settings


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
