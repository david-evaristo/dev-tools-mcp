"""Unit tests verifying MCPServer metadata, all 17 tools, and /health endpoint."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from dev_tools_mcp import __version__
from dev_tools_mcp.server import ALL_TOOLS, REPO_URL, create_server

EXPECTED_TOOL_NAMES = {
    "read_file_range",
    "edit_file_content",
    "write_new_file",
    "list_project_tree",
    "grep_search",
    "find_files",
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
}


@pytest.mark.asyncio
async def test_server_registers_all_17_tools_and_metadata() -> None:
    assert __version__
    assert len(ALL_TOOLS) == 17
    server = create_server()
    assert server.name == "dev-tools-mcp"
    assert server.website_url == REPO_URL
    assert server.icons
    assert server.icons[0].sizes == ["96x96"]
    assert server.instructions is not None
    for tool_name in EXPECTED_TOOL_NAMES:
        assert tool_name in server.instructions

    tools = await server.list_tools()
    registered = {t.name for t in tools}
    assert registered == EXPECTED_TOOL_NAMES


def test_server_health_endpoint() -> None:
    server = create_server()
    app = server.streamable_http_app()
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "server": "dev-tools-mcp",
        "version": __version__,
        "tools": 17,
    }
