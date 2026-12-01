"""Unit tests for Git tools."""

from __future__ import annotations

import subprocess
from pathlib import Path

from dev_tools_mcp import config
from dev_tools_mcp.tools.git import git_add, git_commit, git_diff, git_log, git_status


def _init_git_repo(repo_dir: Path) -> None:
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_dir, check=True)


def test_git_validation_errors(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    assert git_add(paths=[])["status"] == "error"
    assert git_commit(message="   ")["status"] == "error"


def test_git_workflow_add_commit_status_diff_log(tmp_path: Path, monkeypatch) -> None:
    _init_git_repo(tmp_path)
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))

    f = tmp_path / "app.py"
    f.write_text("print('v1')\n", encoding="utf-8")

    st = git_status()
    assert st["status"] == "ok"
    assert "app.py" in st["output"]

    add_res = git_add(paths=["app.py"])
    assert add_res["status"] == "ok"

    commit_res = git_commit(message="initial commit")
    assert commit_res["status"] == "ok"

    f.write_text("print('v2')\n", encoding="utf-8")
    diff_res = git_diff()
    assert diff_res["status"] == "ok"
    assert "v2" in diff_res["output"]

    log_res = git_log(limit=5)
    assert log_res["status"] == "ok"
    assert "initial commit" in log_res["output"]
