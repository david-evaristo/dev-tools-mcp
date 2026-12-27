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
    by_name = {t.name: t for t in tools}
    assert set(by_name.keys()) == EXPECTED_TOOL_NAMES

    hint_keys = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")
    for tool in tools:
        assert tool.annotations is not None, f"Missing annotations on {tool.name}"
        dumped = tool.annotations.model_dump(by_alias=True)
        for key in hint_keys:
            assert isinstance(dumped.get(key), bool), (
                f"Expected boolean {key} on {tool.name}, got {dumped.get(key)!r}"
            )

    read_ann = by_name["read_file_range"].annotations
    assert read_ann is not None
    assert read_ann.model_dump(by_alias=True) == {
        "title": None,
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    }

    health_ann = by_name["check_services_health"].annotations
    assert health_ann is not None
    assert health_ann.model_dump(by_alias=True)["readOnlyHint"] is True
    assert health_ann.model_dump(by_alias=True)["openWorldHint"] is True

    write_ann = by_name["write_new_file"].annotations
    assert write_ann is not None
    assert write_ann.model_dump(by_alias=True)["readOnlyHint"] is False
    assert write_ann.model_dump(by_alias=True)["destructiveHint"] is True

    exec_ann = by_name["execute_command"].annotations
    assert exec_ann is not None
    assert exec_ann.model_dump(by_alias=True)["destructiveHint"] is True
    assert exec_ann.model_dump(by_alias=True)["openWorldHint"] is True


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
