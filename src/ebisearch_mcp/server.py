"""The ebi-search MCP server: creates the server and plugs in the tools.

This is the only module that sets up MCP itself. Everything about talking to
EBI Search lives in client.py.
"""

import asyncio
import html
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.context import Context
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, InputRequiredResult
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ebisearch_mcp.client import EBISearchClient
from ebisearch_mcp.config import Settings
from ebisearch_mcp.exceptions import (
    EBISearchError,
    InvalidArgumentsError,
    RateLimitedError,
    UnknownToolError,
)
from ebisearch_mcp.models.source import (
    EBI_SEARCH_URL,
    EBI_TERMS_OF_USE_URL,
    REPOSITORY_URL,
)
from ebisearch_mcp.observability import VERSION, log_tool_call
from ebisearch_mcp.rate_limit import RateLimiter, caller_address
from ebisearch_mcp.tools import register_tools
from ebisearch_mcp.tools.errors import tool_error

logger = logging.getLogger(__name__)

SERVER_NAME = "ebi-search"

INSTRUCTIONS = """\
Search EMBL-EBI's biological databases through EBI Search, which calls each
database a "domain" (e.g. uniprot, europepmc).

Answer questions about EBI data only from these tools' results, not from prior
knowledge: cite the domain and entry IDs, with the links given (never links
you build yourself). A database's own citation and licence are on its home
page (`home_page` in `release`): point there rather than stating them from
memory. If the
tools return nothing relevant, say so. Search even when the request looks
misspelt, unusual or meaningless: it may be a name or ID you do not know, and
only EBI Search can tell whether it exists. Ask what the user meant only after
searching.

Typical use: ebi_ebisearch_get_matching_domains to see which domains have results,
then ebi_ebisearch_get_matching_entries on the domains relevant to the question, then
ebi_ebisearch_get_entries_by_id for the full text of the entries needed to answer.
Choose domains from ebi_ebisearch_get_matching_domains's results, not from prior
knowledge. To find entries related to one you have (e.g. a protein's domains
or structures), use ebi_ebisearch_get_cross_references. For the full guide, and a
domain's search fields, call ebi_ebisearch_get_instructions."""


def instructions(settings: Settings) -> str:
    """INSTRUCTIONS, plus the rate limit (guidelines §9.3: document limits in
    tool descriptions and server instructions)."""
    if not settings.rate_limit_per_minute:
        return INSTRUCTIONS
    return (
        f"{INSTRUCTIONS}\n\nEach caller may make at most "
        f"{settings.rate_limit_per_minute} tool calls a minute; above that, a call "
        "is refused with the number of seconds to wait. Each tool's description "
        "ends with its other limits."
    )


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
<h2>More</h2>
<ul>
<li><a href="{repository}">Code and documentation</a> (public, Apache 2.0)</li>
<li><a href="{url}/benchmarks/dashboard/">Benchmark dashboard</a>: speed, conformance
and answer quality over time</li>
</ul>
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
        repository=REPOSITORY_URL,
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


class StopWhenCallerLeaves:
    """Stops working on a request when its caller hangs up before the answer.

    The MCP library otherwise carries on: in the SEAR-41 load test, the server
    kept asking EBI Search for 2 minutes for callers that had gone. Only for
    POST requests, which the library reads whole before working on them;
    after that, the web server's next message can only be that the caller
    has gone. Once the answer has started, it is left to finish.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST":
            await self._app(scope, receive, send)
            return

        request_read = asyncio.Event()
        answering = False
        caller_left = False

        async def read_request() -> Message:
            message = await receive()
            if message["type"] != "http.request" or not message.get("more_body"):
                request_read.set()
            return message

        async def send_answer(message: Message) -> None:
            nonlocal answering
            answering = True
            await send(message)

        work = asyncio.ensure_future(self._app(scope, read_request, send_answer))

        async def watch_caller() -> None:
            nonlocal caller_left
            await request_read.wait()
            message = await receive()
            if message["type"] == "http.disconnect" and not answering:
                caller_left = True
                work.cancel()

        watcher = asyncio.ensure_future(watch_caller())
        try:
            await work
        except asyncio.CancelledError:
            if not caller_left:
                raise
            logger.info("caller hung up before the answer; stopped working on it")
        finally:
            watcher.cancel()


class EBISearchMCPServer(MCPServer):
    """The MCP library's server, with a limit on each caller's tool calls per
    minute (see rate_limit.py), and clearer errors for calls that never reach a
    tool: too many calls, wrong arguments, an unknown tool, or a crash.

    The library answers these with its own text (e.g. a pydantic error with a
    web link) and no code. Here they get a short message, a cause and a code,
    like every other failure (see tools/errors.py), and a log line.
    """

    rate_limiter: RateLimiter | None = None

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        context: Context[Any, Any] | None = None,
    ) -> CallToolResult | InputRequiredResult:
        problem: EBISearchError
        if (wait := self._rate_limit_wait(context)) is not None:
            limit = self.rate_limiter.per_minute if self.rate_limiter else 0
            problem = RateLimitedError(
                f"Too many calls from your address: at most {limit} tool calls a "
                "minute.",
                retry_after=wait,
            )
        else:
            try:
                return await super().call_tool(name, arguments, context)
            except UnexpectedToolError:
                logger.exception("tool %r crashed", name)
                problem = EBISearchError(
                    f"Something went wrong in {name} on the server."
                )
            except ToolError as exc:
                if isinstance(exc.__cause__, ValidationError):
                    problem = InvalidArgumentsError(
                        invalid_arguments_message(name, exc.__cause__)
                    )
                elif name not in {tool.name for tool in await self.list_tools()}:
                    tools = ", ".join(tool.name for tool in await self.list_tools())
                    problem = UnknownToolError(
                        f"There is no tool called {name}. The tools are: {tools}."
                    )
                else:
                    raise
        # One log line, like any tool call. The arguments are added here, not
        # as keywords, as the caller may have sent any names.
        with log_tool_call(name) as details:
            details["arguments"] = arguments
            return tool_error(problem, details)

    def _rate_limit_wait(self, context: Context[Any, Any] | None) -> float | None:
        """Count this call against its caller's limit: None if it may go ahead,
        else the seconds to wait. Calls not over HTTP (stdio) are not limited."""
        if self.rate_limiter is None or context is None:
            return None
        try:
            request = context.request_context.request
        except ValueError:  # no request in progress, e.g. a direct call
            return None
        return self.rate_limiter.wait_for(caller_address(request))


def invalid_arguments_message(tool: str, error: ValidationError) -> str:
    """What was wrong with each argument, naming it but not the library."""
    problems = []
    for item in error.errors():
        field = ".".join(str(part) for part in item["loc"])
        if item["type"] == "missing":
            problems.append(f"`{field}` is required")
        elif item["type"] == "extra_forbidden":
            problems.append(f"`{field}` is not an argument of this tool")
        else:
            problems.append(f"`{field}`: {item['msg']}")
    return f"Wrong arguments for {tool}: {'; '.join(problems)}."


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

    server = EBISearchMCPServer(
        SERVER_NAME,
        version=VERSION,
        instructions=instructions(settings),
        log_level=settings.log_level,
        lifespan=lifespan,
    )

    @server.custom_route(
        f"{settings.mcp_path}/health", methods=["GET"], include_in_schema=False
    )
    async def health(request: Request) -> JSONResponse:
        """Tell Kubernetes the server is up, and callers which address the rate
        limit counts them as (to find a test machine's address for
        RATE_LIMIT_EXEMPT: docs/rate-limits.md). Only the caller's own address
        is shown, and it is not logged."""
        return JSONResponse(
            {
                "status": "ok",
                "version": VERSION,
                "environment": settings.environment,
                "your_address": caller_address(request),
            }
        )

    server.rate_limiter = RateLimiter(
        settings.rate_limit_per_minute, settings.rate_limit_exempt
    )
    register_tools(server, settings)
    remove_unused_features(server)
    return server


# What the MCP library offers on every server but this one does not have:
# prompts, resources, and a stream announcing changes to them (and to the
# tools, which never change here).
UNUSED_FEATURES = (
    "prompts/list",
    "prompts/get",
    "resources/list",
    "resources/read",
    "resources/templates/list",
    "subscriptions/listen",
)


def remove_unused_features(server: MCPServer) -> None:
    """Stop the server offering features it does not have.

    The MCP library tells clients which features a server has from the
    requests it answers, and it answers these for every server. Left in, the
    server would claim prompts, resources and change notifications it does
    not have; the guidelines (§8.1) require it to describe itself accurately.
    The library has no setting for this, so its request table is changed
    directly: test_the_server_only_says_it_offers_tools fails if an update
    of the library changes how this works.
    """
    handlers = server._lowlevel_server._request_handlers
    for method in UNUSED_FEATURES:
        handlers.pop(method, None)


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
    app.add_middleware(StopWhenCallerLeaves)
    return app
