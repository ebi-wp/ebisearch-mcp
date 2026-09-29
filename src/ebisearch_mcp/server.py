"""The ebi-search MCP server: creates the server and plugs in the tools.

This is the only module that sets up MCP itself. Everything about talking to
EBI Search lives in client.py.
"""

from mcp.server import MCPServer
from starlette.requests import Request
from starlette.responses import JSONResponse

from ebisearch_mcp.config import Settings
from ebisearch_mcp.observability import VERSION

SERVER_NAME = "ebi-search"


def create_server(settings: Settings) -> MCPServer:
    """Build a new, independent ebi-search server."""
    server = MCPServer(
        SERVER_NAME,
        version=VERSION,
        instructions="Search EMBL-EBI's biological databases through EBI Search.",
        log_level=settings.log_level,
    )

    @server.custom_route("/health", methods=["GET"], include_in_schema=False)
    async def health(request: Request) -> JSONResponse:
        """Tell Kubernetes the server is up."""
        return JSONResponse(
            {"status": "ok", "version": VERSION, "environment": settings.environment}
        )

    return server
