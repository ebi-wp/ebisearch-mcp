"""Settings for the ebisearch-mcp server.

Every setting can be changed with an environment variable of the same name in
capitals (for example LOG_LEVEL), or locally in a .env file. Invalid values
stop the server at startup with a clear error.
"""

from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, HttpUrl, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Deployment
    environment: Literal["dev", "test", "prod"] = "dev"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Server
    transport: Literal["stdio", "streamable-http"] = "streamable-http"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    # Public path the server lives under, e.g. "/ebisearch-mcp" on www.ebi.ac.uk.
    path_prefix: str = Field(default="", pattern=r"^(/[a-z0-9-]+)*$")
    # Hostnames the server may be reached at, e.g. ["www.ebi.ac.uk"]. Protects
    # against DNS rebinding attacks. Empty means local use only.
    allowed_hosts: list[str] = []

    # EBI Search
    ebisearch_base_url: HttpUrl = HttpUrl("https://www.ebi.ac.uk/ebisearch/ws/rest/")
    http_timeout_seconds: float = Field(default=30.0, gt=0, le=120)
    max_concurrent_requests: int = Field(default=10, ge=1, le=100)
    max_query_length: int = Field(default=500, ge=1)
    max_response_bytes: int = Field(default=1_000_000, ge=1)
    cache_ttl_seconds: int = Field(default=60, ge=0)

    # Domain catalogue (names and descriptions of EBI Search domains)
    catalogue_ttl_seconds: int = Field(default=86_400, ge=0)
    catalogue_max_bytes: int = Field(default=10_000_000, ge=1)

    # Multi-search
    multi_search_max_domains: int = Field(default=10, ge=1, le=50)
    multi_search_default_records: int = Field(default=10, ge=1, le=100)
    multi_search_max_records: int = Field(default=50, ge=1, le=100)
    multi_search_max_total_records: int = Field(default=200, ge=1, le=1000)
    text_max_chars: int = Field(default=300, ge=50)

    @model_validator(mode="after")
    def _check_record_limits(self) -> Self:
        if self.multi_search_default_records > self.multi_search_max_records:
            raise ValueError(
                "MULTI_SEARCH_DEFAULT_RECORDS cannot be larger than "
                "MULTI_SEARCH_MAX_RECORDS"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Load the settings once, then reuse them."""
    return Settings()
