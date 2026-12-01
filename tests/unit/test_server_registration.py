"""Unit tests verifying MCPServer registration of all 17 dev-tools-mcp tools."""

from __future__ import annotations

import pytest

from dev_tools_mcp.server import ALL_TOOLS, create_server

EXPECTED_TOOL_NAMES = {
    "read_file_range",
    "edit_file_content",
    "write_new_file",
    "list_project_tree",
    "git_status",
    "git_diff",
    "git_log",
    "git_add",
    "git_commit",
    "execute_command",
    "run_tests",
    "run_lint",
    "inspect_dependencies",
    "inspect_service_logs",
    "check_services_health",
    "search_code",
    "refresh_code_index",
}


@pytest.mark.asyncio
async def test_server_registers_all_17_tools() -> None:
    assert len(ALL_TOOLS) == 17
    server = create_server()
    tools = await server.list_tools()
    registered = {t.name for t in tools}
    assert registered == EXPECTED_TOOL_NAMES
