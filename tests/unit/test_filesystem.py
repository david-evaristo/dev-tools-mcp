"""Unit tests for filesystem tools."""

from __future__ import annotations

from pathlib import Path

from dev_tools_mcp import config
from dev_tools_mcp.tools.filesystem import (
    edit_file_content,
    list_project_tree,
    read_file_range,
    write_new_file,
)


def test_read_file_range_and_line_limits(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(tmp_path)])
    monkeypatch.setattr(config, "DEV_MAX_FILE_READ_LINES", 5)

    sample = tmp_path / "sample.py"
    sample.write_text("\n".join(f"line {i}" for i in range(1, 11)), encoding="utf-8")

    res = read_file_range("sample.py", start_line=2, end_line=4)
    assert res["status"] == "ok"
    assert res["start_line"] == 2
    assert res["end_line"] == 4
    assert res["total_lines"] == 10
    assert res["truncated"] is True
    assert "   2 | line 2" in res["content"]
    assert "   4 | line 4" in res["content"]


def test_edit_file_content_detects_line_number_prefixes(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(tmp_path)])

    sample = tmp_path / "sample.py"
    sample.write_text("line one\nline two\nline three\n", encoding="utf-8")

    res_prefix = edit_file_content(str(sample), "   2 | line two", "line two updated")
    assert res_prefix["status"] == "error"
    assert "line-number prefixes" in res_prefix["error"]
    assert "WAS found" in res_prefix["error"]

    res_rep = edit_file_content(str(sample), "line two", "   2 | line two updated")
    assert res_rep["status"] == "error"
    assert "replacement" in res_rep["error"]

    res_ok = edit_file_content(str(sample), "line two", "line two updated")
    assert res_ok["status"] == "ok"
    assert "line two updated" in sample.read_text(encoding="utf-8")


def test_write_new_file_respects_overwrite_flag(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(tmp_path)])

    res1 = write_new_file("nested/hello.txt", "hello")
    assert res1["status"] == "ok"
    assert (tmp_path / "nested" / "hello.txt").read_text(encoding="utf-8") == "hello"

    res2 = write_new_file("nested/hello.txt", "world", overwrite=False)
    assert res2["status"] == "error"

    res3 = write_new_file("nested/hello.txt", "world", overwrite=True)
    assert res3["status"] == "ok"
    assert (tmp_path / "nested" / "hello.txt").read_text(encoding="utf-8") == "world"


def test_list_project_tree_ignores_venv_and_git(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(tmp_path)])

    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("pass", encoding="utf-8")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".git").mkdir()

    res = list_project_tree(".", max_depth=2)
    assert res["status"] == "ok"
    assert "src/" in res["tree"]
    assert "main.py" in res["tree"]
    assert ".venv" not in res["tree"]
    assert ".git" not in res["tree"]


def test_path_outside_allowed_roots_is_rejected(tmp_path: Path, monkeypatch) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")

    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(allowed))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(allowed)])

    res = read_file_range(str(outside))
    assert res["status"] == "error"
    assert "Access denied" in res["error"]
