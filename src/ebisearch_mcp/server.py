"""The ebi-search MCP server: creates the server and plugs in the tools.

This is the only module that sets up MCP itself. Everything about talking to
EBI Search lives in client.py.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.observability import VERSION
from ebisearch_mcp.tools import register_tools

SERVER_NAME = "ebi-search"

INSTRUCTIONS = """\
Search EMBL-EBI's biological databases through EBI Search, which calls each
database a "domain" (e.g. uniprot, europepmc).

Answer questions about EBI data only from these tools' results, not from prior
knowledge: cite the domain and record IDs, with links where given. If the
tools return nothing relevant, say so.

Typical use: ebisearch_global_search to see which domains have results,
then ebisearch_multi_search on the domains relevant to the question."""


def create_server(
    settings: Settings, client: EBISearchClient | None = None
) -> MCPServer:
    """Build a new, independent ebi-search server.

    One EBI Search client is shared by all tools for the server's lifetime.
    Tests can pass in their own client (e.g. one talking to a fake EBI Search).
    """

    @asynccontextmanager
    async def lifespan(_: MCPServer) -> AsyncIterator[EBISearchClient]:
        if client is not None:
            yield client
            return
        async with EBISearchClient(settings) as shared_client:
            # Load the domain list now, so no user waits for it. If EBI Search
            # is unreachable, the server still starts and tries again later.
            await shared_client.catalogue()
            yield shared_client

    server = MCPServer(
        SERVER_NAME,
        version=VERSION,
        instructions=INSTRUCTIONS,
        log_level=settings.log_level,
        lifespan=lifespan,
    )

    @server.custom_route(
        f"{settings.path_prefix}/health", methods=["GET"], include_in_schema=False
    )
    async def health(request: Request) -> JSONResponse:
        """Tell Kubernetes the server is up."""
        return JSONResponse(
            {"status": "ok", "version": VERSION, "environment": settings.environment}
        )

    register_tools(server, settings)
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
