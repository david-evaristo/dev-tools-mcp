"""Unit tests for dependency inspection tools."""

from __future__ import annotations

from pathlib import Path

from dev_tools_mcp import config
from dev_tools_mcp.tools.dependencies import inspect_dependencies


def test_inspect_dependencies_reads_pyproject(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo-app"\nrequires-python = ">=3.11"\ndependencies = ["httpx>=0.27"]\n',
        encoding="utf-8",
    )

    res = inspect_dependencies()
    assert res["status"] == "ok"
    assert res["project_name"] == "demo-app"
    assert res["python_requires"] == ">=3.11"
    assert "httpx>=0.27" in res["core_dependencies"]


def test_inspect_dependencies_missing_file(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    res = inspect_dependencies()
    assert res["status"] == "error"
    assert "pyproject.toml not found" in res["error"]
