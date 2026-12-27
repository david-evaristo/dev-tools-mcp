"""MCPServer entrypoint and CLI for dev-tools-mcp."""

from __future__ import annotations

import argparse
import logging
import os
import sys

from mcp.server.mcpserver import MCPServer
from mcp.types import Icon, ToolAnnotations
from starlette.requests import Request
from starlette.responses import JSONResponse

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
from dev_tools_mcp.tools.search import (
    find_files,
    grep_search,
)
from dev_tools_mcp.tools.terminal import (
    execute_command,
    run_lint,
    run_tests,
)

REPO_URL = "https://github.com/david-evaristo/dev-tools-mcp"
ICON_URL = (
    "https://raw.githubusercontent.com/david-evaristo/dev-tools-mcp/main/docs/assets/logo-96.png"
)

SERVER_INSTRUCTIONS = (
    "Sandboxed MCP server exposing 17 software engineering tools across 6 domains:\n"
    "- Filesystem: read_file_range, edit_file_content, write_new_file, list_project_tree\n"
    "- Live Search: grep_search, find_files\n"
    "- Git: git_status, git_diff, git_log, git_add, git_commit\n"
    "- Terminal: execute_command, run_tests, run_lint\n"
    "- Dependencies: inspect_dependencies\n"
    "- Observability: inspect_service_logs, check_services_health\n\n"
    "Operational rules:\n"
    "1. All paths and working directories are sandboxed to ALLOWED_PROJECT_PATHS "
    "(defaulting to TARGET_PROJECT_ROOT).\n"
    "2. Pass repo_path (git_*, inspect_dependencies) or cwd (execute_command, run_tests, run_lint) "
    "when operating across multiple repositories, and always verify the returned cwd field.\n"
    "3. Prefer read_file_range with start_line/end_line and NEVER copy 'N | ' line-number prefixes "
    "into edit_file_content.\n"
    "4. execute_command runs a single command with shell=False (no &&, ||, ;, |, >, or newlines); "
    "configure DEV_SHELL_ALLOWED_COMMANDS as the primary allowlist in strict environments.\n"
    "5. Secret files (.env, .env.*, private keys) are blocked by default (preserving .env.example) "
    "unless DEV_ALLOW_SECRET_FILES=true is explicitly set.\n"
    "6. Troubleshooting: ensure TARGET_PROJECT_ROOT and ALLOWED_PROJECT_PATHS include your target "
    "workspace, ripgrep (rg) is optional (Python fallback included), DEV_LOG_DIR must sit inside "
    "ALLOWED_PROJECT_PATHS, and DEV_HEALTH_ENDPOINTS configures HTTP(S) probes for check_services_health."
)

ALL_TOOLS = (
    read_file_range,
    edit_file_content,
    write_new_file,
    list_project_tree,
    grep_search,
    find_files,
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
        title="Dev Tools MCP Server",
        version=__version__,
        website_url=REPO_URL,
        icons=[Icon(src=ICON_URL, mime_type="image/png", sizes=["96x96"])],
        instructions=SERVER_INSTRUCTIONS,
    )
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )(read_file_range)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        )
    )(edit_file_content)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )(write_new_file)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )(list_project_tree)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )(grep_search)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )(find_files)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )(git_status)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )(git_diff)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )(git_log)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )(git_add)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        )
    )(git_commit)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=False,
            open_world_hint=True,
        )
    )(execute_command)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )(run_tests)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )(run_lint)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )(inspect_dependencies)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )(inspect_service_logs)
    server.tool(
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=True,
        )
    )(check_services_health)

    @server.custom_route("/health", methods=["GET"])  # type: ignore[untyped-decorator]
    async def health_check(_request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "status": "ok",
                "server": "dev-tools-mcp",
                "version": __version__,
                "tools": len(ALL_TOOLS),
            }
        )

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
