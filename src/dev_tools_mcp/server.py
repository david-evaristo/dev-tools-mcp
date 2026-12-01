"""MCPServer entrypoint and CLI for dev-tools-mcp."""

from __future__ import annotations

import argparse
import logging
import os
import sys

from mcp.server.mcpserver import MCPServer

from dev_tools_mcp import __version__
from dev_tools_mcp.tools.dependencies import inspect_dependencies
from dev_tools_mcp.tools.filesystem import (
    edit_file_content,
    list_project_tree,
    read_file_range,
    write_new_file,
)
from dev_tools_mcp.tools.git import (
    git_add,
    git_commit,
    git_diff,
    git_log,
    git_status,
)
from dev_tools_mcp.tools.observability import (
    check_services_health,
    inspect_service_logs,
)
from dev_tools_mcp.tools.terminal import (
    execute_command,
    run_lint,
    run_tests,
)
from dev_tools_mcp.tools.vector import (
    refresh_code_index,
    search_code,
)

ALL_TOOLS = (
    read_file_range,
    edit_file_content,
    write_new_file,
    list_project_tree,
    git_status,
    git_diff,
    git_log,
    git_add,
    git_commit,
    execute_command,
    run_tests,
    run_lint,
    inspect_dependencies,
    inspect_service_logs,
    check_services_health,
    search_code,
    refresh_code_index,
)


def _configure_logging(level: str = "INFO") -> None:
    """Configure logging strictly to stderr so stdio JSON-RPC stays clean."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
        force=True,
    )


def create_server() -> MCPServer:
    """Create and configure the dev-tools-mcp MCPServer instance."""
    server = MCPServer(
        name="dev-tools-mcp",
        version=__version__,
        instructions=(
            "Standalone MCP server for software engineering workflows: "
            "filesystem inspection and editing, Git operations, safe terminal execution, "
            "Python dependency inspection, service log/health observability, and hybrid code search."
        ),
    )
    for fn in ALL_TOOLS:
        server.tool()(fn)
    return server


def main(argv: list[str] | None = None) -> None:
    """CLI entrypoint supporting stdio (default) and streamable-http transports."""
    parser = argparse.ArgumentParser(description="Run the dev-tools-mcp server.")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default=os.getenv("DEV_MCP_TRANSPORT", "stdio"),
        help="MCP transport protocol (default: stdio).",
    )
    parser.add_argument(
        "--host",
        default=os.getenv("DEV_MCP_HOST", "127.0.0.1"),
        help="Bind host for streamable-http transport (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("DEV_MCP_PORT", "8120")),
        help="Bind port for streamable-http transport (default: 8120).",
    )
    parser.add_argument(
        "--log-level",
        default=os.getenv("DEV_MCP_LOG_LEVEL", "INFO"),
        help="Logging level sent to stderr (default: INFO).",
    )
    args = parser.parse_args(argv)

    _configure_logging(args.log_level)
    server = create_server()

    if args.transport == "streamable-http":
        server.run(transport="streamable-http", host=args.host, port=args.port)
    else:
        server.run(transport="stdio")


if __name__ == "__main__":
    main()
