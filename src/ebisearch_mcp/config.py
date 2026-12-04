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
    # Path of the MCP endpoint, e.g. "/ebisearch/mcp" on www.ebi.ac.uk. The health
    # check is next to it, at <mcp_path>/health.
    mcp_path: str = Field(default="/mcp", pattern=r"^(/[a-z0-9-]+)+$")
    # Hostnames the server may be reached at, e.g. ["www.ebi.ac.uk"]. Protects
    # against DNS rebinding attacks. Empty means local use only.
    allowed_hosts: list[str] = []

    # EBI Search
    ebisearch_base_url: HttpUrl = HttpUrl("https://www.ebi.ac.uk/ebisearch/ws/rest/")
    http_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    # Global search counts across every domain and can be slow for a word EBI
    # Search has not seen recently, so it gets longer.
    global_search_timeout_seconds: float = Field(default=24.0, gt=0, le=300)
    # Most time one tool call may take, retries included. In the 19-20 Nov and
    # 23 Nov 2026 runs, calls through www.ebi.ac.uk that took about 30 seconds
    # got no reply from this server (the cause, most likely EBI's front door,
    # is not confirmed). Answering well within that, the server's own message
    # and cause (e.g. EBI Search did not answer in time) always reach the caller.
    tool_time_limit_seconds: float = Field(default=25.0, gt=0, le=300)
    # Retries after a timeout, server error or "too many requests" from EBI
    # Search. EBI Search keeps working on a request after this server stops
    # waiting (seen in Kibana, Nov 2026), so a retry adds to its load.
    http_retries: int = Field(default=1, ge=0, le=3)
    retry_delay_seconds: float = Field(default=1.0, ge=0, le=30)
    max_concurrent_requests: int = Field(default=10, ge=1, le=100)
    # Global search counts across every domain: the heaviest request. The
    # SEAR-41 load test showed EBI Search slowing down for everyone with 10 of
    # ours at once, so fewer run at once, separately from other requests.
    max_concurrent_global_searches: int = Field(default=3, ge=1, le=100)
    # A request that would wait longer than this for its turn is answered
    # "busy" at once, instead of waiting until the caller gives up.
    max_queue_wait_seconds: float = Field(default=10.0, gt=0, le=120)
    # Tool calls one caller (internet address) may make per minute, in each
    # copy of the server; 0 means no limit. docs/rate-limits.md explains 30.
    rate_limit_per_minute: int = Field(default=30, ge=0)
    # Addresses or networks never limited, e.g. ["10.42.28.188",
    # "10.42.0.0/16"]: this project's own test machines (docs/rate-limits.md).
    rate_limit_exempt: list[str] = []
    max_query_length: int = Field(default=500, ge=1)
    max_response_bytes: int = Field(default=1_000_000, ge=1)
    # Longest answer (JSON text) the entry-listing tools send. MCP apps limit
    # how much of one tool answer they read in one go: 62,000 characters was too
    # much for one app in testing. Above this, entries are left out and the
    # rest is one call away (models/answer_size.py).
    answer_max_chars: int = Field(default=30_000, ge=5_000)
    # How long answers are reused. EBI Search's data changes about once a day,
    # so 6 hours keeps answers current while sparing EBI Search repeated work.
    # At most 500 answers are kept per copy of the server (oldest dropped first),
    # about 30-65 MB measured in December 2026. 0 turns all caching off.
    cache_ttl_seconds: int = Field(default=21_600, ge=0)
    # Global search counts, the heaviest work for EBI Search; also 6 hours.
    global_search_cache_ttl_seconds: int = Field(default=21_600, ge=0)

    # Domain catalogue (names and descriptions of EBI Search domains)
    catalogue_ttl_seconds: int = Field(default=86_400, ge=0)
    catalogue_max_bytes: int = Field(default=10_000_000, ge=1)

    # Multi-search
    multi_search_max_domains: int = Field(default=10, ge=1, le=50)
    multi_search_default_entries: int = Field(default=10, ge=1, le=100)
    multi_search_max_entries: int = Field(default=50, ge=1, le=100)
    multi_search_max_total_entries: int = Field(default=200, ge=1, le=1000)
    text_max_chars: int = Field(default=300, ge=50)

    # Get entries (EBI Search accepts at most 100 IDs per request)
    get_entries_max_ids: int = Field(default=20, ge=1, le=100)
    # Most text returned per call; longer text continues in the next call. Kept
    # below ANSWER_MAX_CHARS, which the whole answer must fit in.
    get_entries_max_chars: int = Field(default=25_000, ge=1_000)
    # Some entries are very large (e.g. OMIM articles), so this answer gets its
    # own, larger limit; what is returned is limited by GET_ENTRIES_MAX_CHARS.
    get_entries_max_response_bytes: int = Field(default=10_000_000, ge=1)

    # Cross-references (EBI Search answers for one entry ID at a time, so IDs
    # are fetched in parallel)
    cross_references_max_ids: int = Field(default=10, ge=1, le=50)
    cross_references_default_entries: int = Field(default=10, ge=1, le=100)
    cross_references_max_entries: int = Field(default=50, ge=1, le=100)
    cross_references_max_total_entries: int = Field(default=200, ge=1, le=1000)

    @model_validator(mode="after")
    def _check_entry_limits(self) -> Self:
        if self.multi_search_default_entries > self.multi_search_max_entries:
            raise ValueError(
                "MULTI_SEARCH_DEFAULT_ENTRIES cannot be larger than "
                "MULTI_SEARCH_MAX_ENTRIES"
            )
        if self.cross_references_default_entries > self.cross_references_max_entries:
            raise ValueError(
                "CROSS_REFERENCES_DEFAULT_ENTRIES cannot be larger than "
                "CROSS_REFERENCES_MAX_ENTRIES"
            )
        if self.get_entries_max_chars >= self.answer_max_chars:
            raise ValueError(
                "GET_ENTRIES_MAX_CHARS must be smaller than ANSWER_MAX_CHARS, "
                "which the whole answer must fit in"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Load the settings once, then reuse them."""
    return Settings()
