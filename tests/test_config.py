"""Tests for the settings in config.py."""

import pytest
from pydantic import ValidationError
from pydantic_settings import SettingsError

from ebisearch_mcp.config import Settings, get_settings


def test_defaults_are_safe_for_local_development() -> None:
    settings = Settings()

    assert settings.environment == "dev"
    assert settings.host == "127.0.0.1"
    assert settings.port == 8000
    assert (
        str(settings.ebisearch_base_url) == "https://www.ebi.ac.uk/ebisearch/ws/rest/"
    )


def test_environment_variables_override_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("PORT", "9000")
    monkeypatch.setenv("HTTP_TIMEOUT_SECONDS", "12.5")

    settings = Settings()

    assert settings.environment == "prod"
    assert settings.port == 9000
    assert settings.http_timeout_seconds == 12.5


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ENVIRONMENT", "prd"),
        ("LOG_LEVEL", "LOUD"),
        ("TRANSPORT", "carrier-pigeon"),
        ("PORT", "99999"),
        ("EBISEARCH_BASE_URL", "not a url"),
        ("HTTP_TIMEOUT_SECONDS", "0"),
        ("MAX_CONCURRENT_REQUESTS", "0"),
        ("CACHE_TTL_SECONDS", "-1"),
        ("MCP_PATH", "ebisearch/mcp"),
        ("MCP_PATH", "/ebisearch/mcp/"),
        ("MCP_PATH", ""),
        ("ALLOWED_HOSTS", "www.ebi.ac.uk"),
    ],
)
def test_invalid_values_are_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises((ValidationError, SettingsError)):
        Settings()


def test_allowed_hosts_are_read_as_a_json_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ALLOWED_HOSTS", '["wwwdev.ebi.ac.uk", "www.ebi.ac.uk"]')

    assert Settings().allowed_hosts == ["wwwdev.ebi.ac.uk", "www.ebi.ac.uk"]


def test_default_entries_cannot_exceed_the_maximum(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MULTI_SEARCH_DEFAULT_ENTRIES", "60")

    with pytest.raises(ValidationError, match="cannot be larger"):
        Settings()


def test_get_settings_loads_once() -> None:
    assert get_settings() is get_settings()


def test_whole_entries_must_fit_in_an_answer() -> None:
    with pytest.raises(ValidationError, match="smaller than ANSWER_MAX_CHARS"):
        Settings(get_entries_max_chars=30_000, answer_max_chars=30_000)
