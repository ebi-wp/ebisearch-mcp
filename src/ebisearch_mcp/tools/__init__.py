"""The MCP tools. Each tool module has a `register(server, settings)` function."""

from mcp.server import MCPServer

from ebisearch_mcp.config import Settings
from ebisearch_mcp.tools import get_entries, global_search, multi_search


def register_tools(server: MCPServer, settings: Settings) -> None:
    """Add every tool to the server."""
    global_search.register(server, settings)
    multi_search.register(server, settings)
    get_entries.register(server, settings)
