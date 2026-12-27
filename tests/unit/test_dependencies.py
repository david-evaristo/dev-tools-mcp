"""Unit tests for dependency inspection tools."""

from __future__ import annotations

from pathlib import Path

from dev_tools_mcp import config
from dev_tools_mcp.tools.dependencies import inspect_dependencies


def test_inspect_dependencies_reads_pyproject(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(tmp_path)])
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo-app"\nrequires-python = ">=3.11"\ndependencies = ["httpx>=0.27"]\n',
        encoding="utf-8",
    )

    res = inspect_dependencies()
    assert res["status"] == "ok"
    assert res["cwd"] == str(tmp_path.resolve())
    assert res["project_name"] == "demo-app"
    assert res["python_requires"] == ">=3.11"
    assert "httpx>=0.27" in res["core_dependencies"]


def test_inspect_dependencies_missing_file(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(tmp_path)])
    res = inspect_dependencies()
    assert res["status"] == "error"
    assert res["cwd"] == str(tmp_path.resolve())
    assert "pyproject.toml not found" in res["error"]


def test_inspect_dependencies_multi_repo_and_sandbox(tmp_path: Path, monkeypatch) -> None:
    main_repo = tmp_path / "main"
    other_repo = tmp_path / "other"
    outside_repo = tmp_path / "outside"
    for d in (main_repo, other_repo, outside_repo):
        d.mkdir()
    (other_repo / "pyproject.toml").write_text(
        '[project]\nname = "other-app"\nrequires-python = ">=3.12"\ndependencies = ["pydantic>=2"]\n',
        encoding="utf-8",
    )

    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(main_repo))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(main_repo), str(other_repo)])

    ok = inspect_dependencies(repo_path=str(other_repo))
    assert ok["status"] == "ok"
    assert ok["cwd"] == str(other_repo.resolve())
    assert ok["project_name"] == "other-app"
    assert "pydantic>=2" in ok["core_dependencies"]

    forbidden = inspect_dependencies(repo_path=str(outside_repo))
    assert forbidden["status"] == "forbidden"
    assert "outside the configured allowed project directories" in forbidden["error"]
    assert str(main_repo) not in forbidden["error"]

    missing = inspect_dependencies(repo_path=str(other_repo / "does-not-exist"))
    assert missing["status"] == "error"
    assert "does not exist" in missing["error"]
