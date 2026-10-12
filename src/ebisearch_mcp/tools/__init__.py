"""The MCP tools. Each tool module has a `register(server)` function."""

from mcp.server import MCPServer

from ebisearch_mcp.tools import global_search


def register_tools(server: MCPServer) -> None:
    """Add every tool to the server."""
    global_search.register(server)
