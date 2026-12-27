"""Unit tests for filesystem tools."""

from __future__ import annotations

from pathlib import Path

import pytest

from dev_tools_mcp import config
from dev_tools_mcp.tools.filesystem import (
    edit_file_content,
    list_project_tree,
    read_file_range,
    resolve_allowed_dir,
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


def test_secret_files_blocked_by_default_and_env_example_allowed(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(tmp_path)])
    monkeypatch.delenv("DEV_ALLOW_SECRET_FILES", raising=False)

    env_file = tmp_path / ".env"
    env_file.write_text("SECRET_KEY=topsecret\n", encoding="utf-8")
    env_local = tmp_path / ".env.local"
    env_local.write_text("TOKEN=abc\n", encoding="utf-8")
    env_example = tmp_path / ".env.example"
    env_example.write_text("SECRET_KEY=replace-me\n", encoding="utf-8")
    pem_file = tmp_path / "cert.pem"
    pem_file.write_text("PEMDATA", encoding="utf-8")
    key_file = tmp_path / "private.key"
    key_file.write_text("KEYDATA", encoding="utf-8")
    ssh_key = tmp_path / "id_ed25519"
    ssh_key.write_text("SSHDATA", encoding="utf-8")
    symlink_env = tmp_path / "alias.txt"
    symlink_env.symlink_to(env_file)

    for blocked in (".env", ".env.local", "cert.pem", "private.key", "id_ed25519", "alias.txt"):
        res = read_file_range(blocked)
        assert res["status"] == "error", f"Expected {blocked} to be blocked"
        assert "sensitive file" in res["error"]

    edit_res = edit_file_content(".env", "topsecret", "changed")
    assert edit_res["status"] == "error"
    assert "sensitive file" in edit_res["error"]

    write_res = write_new_file(".env.prod", "FOO=bar")
    assert write_res["status"] == "error"
    assert "sensitive file" in write_res["error"]

    example_res = read_file_range(".env.example")
    assert example_res["status"] == "ok"
    assert "replace-me" in example_res["content"]

    # Directory listing itself still works inside allowed root.
    tree_res = list_project_tree(".", max_depth=1)
    assert tree_res["status"] == "ok"

    # Explicit opt-in allows reading/editing secret files.
    monkeypatch.setenv("DEV_ALLOW_SECRET_FILES", "true")
    allowed_res = read_file_range(".env")
    assert allowed_res["status"] == "ok"
    assert "topsecret" in allowed_res["content"]


def test_resolve_allowed_dir_validates_default_root(tmp_path: Path, monkeypatch) -> None:
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()

    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(outside))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(allowed)])

    with pytest.raises(PermissionError, match="Access denied"):
        resolve_allowed_dir(None)


def test_list_project_tree_blocks_symlink_escape_cycles_and_bounds(
    tmp_path: Path, monkeypatch
) -> None:
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    (outside / "secret_dir").mkdir()
    (outside / "secret_dir" / "leak.txt").write_text("TOP_SECRET", encoding="utf-8")
    (outside / "outside_file.txt").write_text("SECRET", encoding="utf-8")

    (allowed / "ok.txt").write_text("ok", encoding="utf-8")
    (allowed / "link_dir").symlink_to(outside / "secret_dir")
    (allowed / "link_file.txt").symlink_to(outside / "outside_file.txt")
    # Symlink cycle inside allowed root.
    sub = allowed / "sub"
    sub.mkdir()
    (sub / "loop").symlink_to(allowed)

    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(allowed))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(allowed)])

    res = list_project_tree(".", max_depth=99)
    assert res["status"] == "ok"
    assert "ok.txt" in res["tree"]
    assert "link_dir" not in res["tree"]
    assert "leak.txt" not in res["tree"]
    assert "link_file.txt" not in res["tree"]
    assert "loop/" in res["tree"]

    # Truncation cap at 200 entries.
    many_dir = tmp_path / "many"
    many_dir.mkdir()
    for i in range(215):
        (many_dir / f"f_{i:03d}.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(many_dir))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(many_dir)])

    capped = list_project_tree(".", max_depth=1)
    assert capped["status"] == "ok"
    assert capped["entries_count"] == 200
    assert capped["truncated"] is True
    assert len(capped["tree"].splitlines()) == 200

    # Negative max_depth clamps to 0 (shows top-level only).
    nested_dir = many_dir / "nested"
    nested_dir.mkdir()
    (nested_dir / "deep.txt").write_text("x", encoding="utf-8")
    depth0 = list_project_tree(".", max_depth=-5)
    assert depth0["status"] == "ok"
    assert "deep.txt" not in depth0["tree"]
