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
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(tmp_path)])
    assert git_add(paths=[])["status"] == "error"
    assert git_commit(message="   ")["status"] == "error"


def test_git_workflow_add_commit_status_diff_log(tmp_path: Path, monkeypatch) -> None:
    _init_git_repo(tmp_path)
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(tmp_path)])

    f = tmp_path / "app.py"
    f.write_text("print('v1')\n", encoding="utf-8")

    st = git_status()
    assert st["status"] == "ok"
    assert st["cwd"] == str(tmp_path.resolve())
    assert "app.py" in st["output"]

    add_res = git_add(paths=["app.py"])
    assert add_res["status"] == "ok"
    assert add_res["cwd"] == str(tmp_path.resolve())

    commit_res = git_commit(message="initial commit")
    assert commit_res["status"] == "ok"
    assert commit_res["cwd"] == str(tmp_path.resolve())

    f.write_text("print('v2')\n", encoding="utf-8")
    diff_res = git_diff()
    assert diff_res["status"] == "ok"
    assert diff_res["cwd"] == str(tmp_path.resolve())
    assert "v2" in diff_res["output"]

    log_res = git_log(limit=5)
    assert log_res["status"] == "ok"
    assert log_res["cwd"] == str(tmp_path.resolve())
    assert "initial commit" in log_res["output"]


def test_git_multi_repo_and_sandbox_validation(tmp_path: Path, monkeypatch) -> None:
    repo_main = tmp_path / "main-repo"
    repo_sat = tmp_path / "sat-repo"
    outside_repo = tmp_path / "outside-repo"
    for d in (repo_main, repo_sat, outside_repo):
        d.mkdir()
        _init_git_repo(d)

    (repo_main / "main.py").write_text("main = 1\n", encoding="utf-8")
    (repo_sat / "sat.py").write_text("sat = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo_sat, check=True)
    subprocess.run(["git", "commit", "-m", "sat initial"], cwd=repo_sat, check=True)
    (repo_sat / "sat.py").write_text("sat = 2\n", encoding="utf-8")

    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(repo_main))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(repo_main), str(repo_sat)])

    st_sat = git_status(repo_path=str(repo_sat))
    assert st_sat["status"] == "ok"
    assert st_sat["cwd"] == str(repo_sat.resolve())
    assert "sat.py" in st_sat["output"]
    assert "main.py" not in st_sat["output"]

    diff_sat = git_diff(repo_path=str(repo_sat))
    assert diff_sat["status"] == "ok"
    assert diff_sat["cwd"] == str(repo_sat.resolve())
    assert "sat = 2" in diff_sat["output"]

    log_sat = git_log(repo_path=str(repo_sat))
    assert log_sat["status"] == "ok"
    assert log_sat["cwd"] == str(repo_sat.resolve())
    assert "sat initial" in log_sat["output"]

    # Outside ALLOWED_PROJECT_PATHS -> forbidden
    forbidden_res = git_status(repo_path=str(outside_repo))
    assert forbidden_res["status"] == "forbidden"
    assert "Access denied" in forbidden_res["error"]

    # Nonexistent directory -> error
    missing_res = git_status(repo_path=str(repo_sat / "missing"))
    assert missing_res["status"] == "error"
    assert "does not exist" in missing_res["error"]

    # File instead of directory -> error
    file_res = git_status(repo_path=str(repo_sat / "sat.py"))
    assert file_res["status"] == "error"
    assert "not a directory" in file_res["error"]
