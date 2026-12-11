"""CleverDog MCP Server package exposing digital twin & physical hardware tools to AI agents."""

from __future__ import annotations

__all__ = ["create_server"]


def __getattr__(name: str):
    if name == "create_server":
        from ai_mcp.server import create_server

        return create_server
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
