"""Start the ebi-search MCP server.

Run with `uv run ebisearch-mcp` or `uv run python -m ebisearch_mcp`.
"""

import uvicorn

from ebisearch_mcp.config import get_settings
from ebisearch_mcp.observability import setup_logging
from ebisearch_mcp.server import create_server


def main() -> None:
    settings = get_settings()
    setup_logging(settings)
    server = create_server(settings)

    if settings.transport == "stdio":
        server.run("stdio")
        return

    app = server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        host=settings.host,
    )
    # log_config=None makes uvicorn use our JSON logging instead of its own.
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
        log_config=None,
    )


if __name__ == "__main__":
    main()
