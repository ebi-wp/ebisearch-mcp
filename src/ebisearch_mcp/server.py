"""The ebi-search MCP server: creates the server and plugs in the tools.

This is the only module that sets up MCP itself. Everything about talking to
EBI Search lives in client.py.
"""

from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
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

    @server.custom_route(
        f"{settings.path_prefix}/health", methods=["GET"], include_in_schema=False
    )
    async def health(request: Request) -> JSONResponse:
        """Tell Kubernetes the server is up."""
        return JSONResponse(
            {"status": "ok", "version": VERSION, "environment": settings.environment}
        )

    return server


def create_http_app(settings: Settings) -> Starlette:
    """Build the web app used in HTTP mode, as deployed on Kubernetes."""
    security = None
    if settings.allowed_hosts:
        security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=settings.allowed_hosts,
            allowed_origins=[f"https://{host}" for host in settings.allowed_hosts],
        )

    return create_server(settings).streamable_http_app(
        streamable_http_path=f"{settings.path_prefix}/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=security,
        host=settings.host,
    )
