"""Standalone MCP server for sandboxed software engineering tools."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("dev-tools-mcp")
except PackageNotFoundError:
    __version__ = "0.0.0-dev"
