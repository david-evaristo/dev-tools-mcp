"""Unit tests for live code discovery tools (`grep_search` and `find_files`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from dev_tools_mcp import config
from dev_tools_mcp.tools import search


@pytest.fixture
def sample_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    repo = tmp_path / "repo"
    (repo / "src" / "pkg").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)
    (repo / ".git").mkdir()
    (repo / "__pycache__").mkdir()

    (repo / "src" / "pkg" / "auth.py").write_text(
        "def verify_token(token: str) -> bool:\n"
        "    # Validate OAuth token\n"
        "    return token.startswith('valid_')\n",
        encoding="utf-8",
    )
    (repo / "src" / "pkg" / "helpers.py").write_text(
        "def format_user(name: str) -> str:\n"
        "    return name.strip().title()\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_auth.py").write_text(
        "from pkg.auth import verify_token\n\n"
        "def test_verify_token():\n"
        "    assert verify_token('valid_123')\n",
        encoding="utf-8",
    )
    (repo / "README.md").write_text("# Sample Repo\nUses verify_token for auth.\n", encoding="utf-8")
    (repo / ".env").write_text("SECRET=verify_token\n", encoding="utf-8")
    (repo / ".env.local").write_text("SECRET=verify_token\n", encoding="utf-8")
    (repo / ".env.example").write_text("SECRET=verify_token_example\n", encoding="utf-8")
    (repo / "server.key").write_text("verify_token\n", encoding="utf-8")
    (repo / ".git" / "config").write_text("verify_token\n", encoding="utf-8")
    (repo / "__pycache__" / "auth.pyc").write_bytes(b"\x00\x01verify_token")

    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(repo))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(repo)])
    return repo


@pytest.mark.asyncio
async def test_grep_search_literal_and_glob(sample_workspace: Path) -> None:
    res = await search.grep_search("verify_token", glob="*.py")
    assert res["status"] == "ok"
    assert res["total_matches"] >= 3
    files = {r["file"] for r in res["results"]}
    assert "src/pkg/auth.py" in files
    assert "tests/test_auth.py" in files
    assert "README.md" not in files
    assert all(not f.startswith(".git") for f in files)


@pytest.mark.asyncio
async def test_grep_search_regex_and_case_sensitive(sample_workspace: Path) -> None:
    res = await search.grep_search(r"def\s+verify_\w+", is_regex=True, case_sensitive=True)
    assert res["status"] == "ok"
    assert res["total_matches"] == 1
    assert res["results"][0]["file"] == "src/pkg/auth.py"
    assert res["results"][0]["line"] == 1

    miss = await search.grep_search("VERIFY_TOKEN", case_sensitive=True)
    assert miss["status"] == "ok"
    assert miss["total_matches"] == 0


@pytest.mark.asyncio
async def test_grep_search_python_fallback_and_context(
    sample_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(search.shutil, "which", lambda _name: None)
    res = await search.grep_search("Validate OAuth", context_lines=1)
    assert res["status"] == "ok"
    assert res["engine"] == "python"
    assert res["total_matches"] == 1
    hit = res["results"][0]
    assert hit["file"] == "src/pkg/auth.py"
    assert hit["line"] == 2
    assert len(hit["context"]) == 2


@pytest.mark.asyncio
async def test_grep_search_single_file_and_truncation(sample_workspace: Path) -> None:
    res = await search.grep_search("verify_token", path="tests/test_auth.py", max_results=1)
    assert res["status"] == "ok"
    assert res["total_matches"] == 1
    assert res["truncated"] is True


@pytest.mark.asyncio
async def test_grep_search_validation_errors(sample_workspace: Path, tmp_path: Path) -> None:
    empty = await search.grep_search("   ")
    assert empty["status"] == "error"

    outside = tmp_path / "forbidden"
    outside.mkdir()
    blocked = await search.grep_search("x", path=str(outside))
    assert blocked["status"] == "error"
    assert "Access denied" in blocked["error"]


@pytest.mark.asyncio
async def test_find_files_patterns_and_ignores(
    sample_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEV_ALLOW_SECRET_FILES", raising=False)

    py_res = await search.find_files("*.py")
    assert py_res["status"] == "ok"
    assert py_res["files"] == [
        "src/pkg/auth.py",
        "src/pkg/helpers.py",
        "tests/test_auth.py",
    ]

    nested = await search.find_files("src/**/*.py")
    assert nested["status"] == "ok"
    assert nested["files"] == ["src/pkg/auth.py", "src/pkg/helpers.py"]

    hidden_off = await search.find_files(".env*")
    assert hidden_off["files"] == []

    # Secret files stay blocked even with include_hidden=True; .env.example remains visible.
    hidden_on = await search.find_files(".env*", include_hidden=True)
    assert hidden_on["files"] == [".env.example"]

    key_res = await search.find_files("*.key")
    assert key_res["files"] == []

    monkeypatch.setenv("DEV_ALLOW_SECRET_FILES", "true")
    hidden_opt_in = await search.find_files(".env*", include_hidden=True)
    assert hidden_opt_in["files"] == [".env", ".env.example", ".env.local"]


@pytest.mark.asyncio
async def test_grep_search_blocks_secret_files_by_default(
    sample_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEV_ALLOW_SECRET_FILES", raising=False)

    # Direct target on .env / .env.local is blocked by _validate_path.
    direct = await search.grep_search("verify_token", path=".env")
    assert direct["status"] == "error"
    assert "sensitive file" in direct["error"]

    # Ripgrep path filters out .env/.env.local and *.key while preserving .env.example.
    rg_res = await search.grep_search("verify_token", glob=".env*")
    assert rg_res["status"] == "ok"
    rg_files = {r["file"] for r in rg_res["results"]}
    assert ".env" not in rg_files
    assert ".env.local" not in rg_files
    assert ".env.example" in rg_files

    rg_key = await search.grep_search("verify_token", glob="*.key")
    assert rg_key["status"] == "ok"
    assert rg_key["results"] == []

    # Python fallback also skips secret files and preserves .env.example.
    monkeypatch.setattr(search.shutil, "which", lambda _name: None)
    py_res = await search.grep_search("verify_token")
    assert py_res["status"] == "ok"
    assert py_res["engine"] == "python"
    py_files = {r["file"] for r in py_res["results"]}
    assert ".env" not in py_files
    assert ".env.local" not in py_files
    assert "server.key" not in py_files
    assert ".env.example" in py_files

    # Opt-in exposes .env and .env.local.
    monkeypatch.setenv("DEV_ALLOW_SECRET_FILES", "true")
    opt_in = await search.grep_search("verify_token", glob=".env*")
    assert opt_in["status"] == "ok"
    opt_in_files = {r["file"] for r in opt_in["results"]}
    assert ".env" in opt_in_files
    assert ".env.local" in opt_in_files
    assert ".env.example" in opt_in_files


@pytest.mark.asyncio
async def test_find_files_max_results_and_blocked_path(
    sample_workspace: Path, tmp_path: Path
) -> None:
    capped = await search.find_files("*", max_results=2)
    assert capped["status"] == "ok"
    assert len(capped["files"]) == 2
    assert capped["truncated"] is True

    outside = tmp_path / "outside"
    outside.mkdir()
    blocked = await search.find_files("*", path=str(outside))
    assert blocked["status"] == "error"
    assert "Access denied" in blocked["error"]


@pytest.mark.asyncio
async def test_search_skips_symlink_escapes_and_symlinked_secrets(
    sample_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEV_ALLOW_SECRET_FILES", raising=False)
    outside = tmp_path / "outside_secret"
    outside.mkdir()
    outside_file = outside / "secret_outside.txt"
    outside_file.write_text("verify_token LEAK_OUTSIDE\n", encoding="utf-8")

    (sample_workspace / "escape_link.txt").symlink_to(outside_file)
    (sample_workspace / "env_alias.txt").symlink_to(sample_workspace / ".env")

    # find_files skips both outside symlink and symlink to .env.
    found = await search.find_files("*.txt")
    assert found["status"] == "ok"
    assert "escape_link.txt" not in found["files"]
    assert "env_alias.txt" not in found["files"]

    # grep_search with ripgrep (if installed) skips both symlinks.
    rg_res = await search.grep_search("verify_token", glob="*.txt")
    assert rg_res["status"] == "ok"
    rg_files = {r["file"] for r in rg_res["results"]}
    assert "escape_link.txt" not in rg_files
    assert "env_alias.txt" not in rg_files

    # grep_search with Python fallback skips both symlinks.
    monkeypatch.setattr(search.shutil, "which", lambda _name: None)
    py_res = await search.grep_search("verify_token", glob="*.txt")
    assert py_res["status"] == "ok"
    assert py_res["engine"] == "python"
    py_files = {r["file"] for r in py_res["results"]}
    assert "escape_link.txt" not in py_files
    assert "env_alias.txt" not in py_files
