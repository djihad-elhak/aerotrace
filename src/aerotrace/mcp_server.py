"""MCP server: lets an AI agent call AeroTrace as three tools (stdio transport)."""

from __future__ import annotations

from functools import lru_cache

from mcp.server.mcpserver import MCPServer

from .service import Service

server = MCPServer("aerotrace")


@lru_cache(maxsize=1)
def service() -> Service:
    return Service()


@server.tool()
def ask_regulation(question: str) -> dict:
    """Answer a question about airworthiness rules with verified citations, or refuse."""
    a = service().ask(question)
    return {k: a[k] for k in ("status", "text", "claims", "confidence")}


@server.tool()
def change_impact(citation: str) -> dict:
    """List requirements and test sheets affected by a change to e.g. "25.1309(b)"."""
    return service().impact(citation)


@server.tool()
def read_section(section_id: str) -> dict:
    """Return the full official text of one section, e.g. "25.1309"."""
    return service().section(section_id)


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
