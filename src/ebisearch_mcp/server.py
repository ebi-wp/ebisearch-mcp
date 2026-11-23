"""The ebi-search MCP server: creates the server and plugs in the tools.

This is the only module that sets up MCP itself. Everything about talking to
EBI Search lives in client.py.
"""

import html
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.models.source import EBI_SEARCH_URL, EBI_TERMS_OF_USE_URL
from ebisearch_mcp.observability import VERSION
from ebisearch_mcp.tools import register_tools

SERVER_NAME = "ebi-search"

INSTRUCTIONS = """\
Search EMBL-EBI's biological databases through EBI Search, which calls each
database a "domain" (e.g. uniprot, europepmc).

Answer questions about EBI data only from these tools' results, not from prior
knowledge: cite the domain and entry IDs, with links where given. If the
tools return nothing relevant, say so. Search even when the request looks
misspelt, unusual or meaningless: it may be a name or ID you do not know, and
only EBI Search can tell whether it exists. Ask what the user meant only after
searching.

Typical use: ebisearch_global_search to see which domains have results,
then ebisearch_multi_search on the domains relevant to the question, then
ebisearch_get_entries for the full text of the entries needed to answer.
Choose domains from ebisearch_global_search's results, not from prior
knowledge. To find entries related to one you have (e.g. a protein's domains
or structures), use ebisearch_get_cross_references."""


# What a person sees on opening the MCP address in a browser, instead of the
# open stream of "ping" messages an AI app gets there.
BROWSER_PAGE = """\
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>EBI Search MCP server</title>
<style>
body {{ font-family: system-ui, sans-serif; max-width: 42rem; margin: 3rem auto;
  padding: 0 1rem; line-height: 1.5; color: #222; background: #fff; }}
pre {{ background: #f2f2f2; padding: 0.75rem; overflow-x: auto; }}
</style>
</head>
<body>
<h1>EBI Search MCP server</h1>
<p>This address is for MCP clients, not web browsers. Through it, any
application that supports the Model Context Protocol (MCP) can search
EMBL-EBI's biological databases using <a href="{ebi_search}">EBI Search</a>.</p>
<h2>Connect</h2>
<p>Add this address to your MCP client as a remote server (transport:
Streamable HTTP):</p>
<pre>{url}</pre>
<p>Status: <a href="{url}/health">{url}/health</a> (version {version})</p>
<p>The data is subject to the <a href="{terms}">EMBL-EBI terms of use</a>.</p>
</body>
</html>
"""


def browser_page(url: str) -> str:
    """The page for browsers, for the MCP server at this address."""
    return BROWSER_PAGE.format(
        url=html.escape(url),
        version=html.escape(VERSION),
        ebi_search=EBI_SEARCH_URL,
        terms=EBI_TERMS_OF_USE_URL,
    )


def wants_web_page(accept: str) -> bool:
    """Whether a request comes from a browser: browsers ask for a web page
    (text/html), AI apps for JSON or a stream of messages (text/event-stream)."""
    return "text/html" in accept and "text/event-stream" not in accept


class BrowserPage:
    """Answers browsers that open the MCP address with BROWSER_PAGE, and passes
    every other request on to the MCP server unchanged."""

    def __init__(self, app: ASGIApp, mcp_path: str) -> None:
        self._app = app
        self._path = mcp_path.rstrip("/")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope["method"] == "GET"
            and scope["path"].rstrip("/") == self._path
        ):
            request = Request(scope)
            if wants_web_page(request.headers.get("accept", "")):
                # Deployed, the server is only reached over https, but the
                # request may arrive here as http from EBI's front door; only a
                # server on one's own computer uses http.
                host = request.url.netloc
                local = request.url.hostname in ("localhost", "127.0.0.1")
                url = f"{'http' if local else 'https'}://{host}{self._path}"
                await HTMLResponse(browser_page(url))(scope, receive, send)
                return
        await self._app(scope, receive, send)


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
            # Start loading the domain list now, in the background, so the
            # server is ready at once and the first users rarely wait for it.
            shared_client.start_loading_catalogue()
            yield shared_client

    server = MCPServer(
        SERVER_NAME,
        version=VERSION,
        instructions=INSTRUCTIONS,
        log_level=settings.log_level,
        lifespan=lifespan,
    )

    @server.custom_route(
        f"{settings.mcp_path}/health", methods=["GET"], include_in_schema=False
    )
    async def health(request: Request) -> JSONResponse:
        """Tell Kubernetes the server is up."""
        return JSONResponse(
            {"status": "ok", "version": VERSION, "environment": settings.environment}
        )

    register_tools(server, settings)
    return server


def create_http_app(
    settings: Settings, client: EBISearchClient | None = None
) -> Starlette:
    """Build the web app used in HTTP mode, as deployed on Kubernetes.

    Tests can pass in their own client, as for create_server.
    """
    security = None
    if settings.allowed_hosts:
        security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=settings.allowed_hosts,
            allowed_origins=[f"https://{host}" for host in settings.allowed_hosts],
        )

    app = create_server(settings, client).streamable_http_app(
        streamable_http_path=settings.mcp_path,
        stateless_http=True,
        json_response=True,
        transport_security=security,
        host=settings.host,
    )
    app.add_middleware(BrowserPage, mcp_path=settings.mcp_path)
    return app
