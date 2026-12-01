"""Unit tests for lexical and hybrid code indexing and search."""

from __future__ import annotations

from pathlib import Path

import pytest

from dev_tools_mcp import config
from dev_tools_mcp.code_indexer import embedder
from dev_tools_mcp.tools.vector import refresh_code_index, search_code


@pytest.mark.asyncio
async def test_lexical_index_and_search(tmp_path: Path, monkeypatch) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "greeter.py").write_text(
        'def say_hello_world(name: str) -> str:\n    return f"Hello, {name}!"\n',
        encoding="utf-8",
    )

    db_path = tmp_path / "data" / "code.db"
    md_path = tmp_path / "docs" / "CODE_INDEX.md"

    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(proj))
    monkeypatch.setattr(config, "CODE_INDEX_ROOT", str(proj))
    monkeypatch.setattr(config, "CODE_INDEX_DB_PATH", str(db_path))
    monkeypatch.setattr(config, "CODE_INDEX_MD_PATH", str(md_path))
    monkeypatch.setattr(config, "CODE_INDEX_EMBED_PROVIDER", "none")
    monkeypatch.setattr(config, "CODE_INDEX_EMBED_DIM", 0)

    idx_res = await refresh_code_index(lexical_only=True, background=False)
    assert idx_res["status"] == "ok"
    assert idx_res["files"] == 1
    assert md_path.is_file()

    search_res = await search_code("say_hello_world", limit=5, mode="lexical")
    assert search_res["status"] == "ok"
    assert search_res["mode"] == "lexical"
    assert len(search_res["results"]) == 1
    assert search_res["results"][0]["file_path"] == "greeter.py"


@pytest.mark.asyncio
async def test_hybrid_index_and_search_with_mocked_embeddings(tmp_path: Path, monkeypatch) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "auth.py").write_text(
        "def verify_jwt_token(token: str) -> bool:\n    return token.startswith('jwt_')\n",
        encoding="utf-8",
    )

    db_path = tmp_path / "data" / "code.db"
    md_path = tmp_path / "docs" / "CODE_INDEX.md"

    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(proj))
    monkeypatch.setattr(config, "CODE_INDEX_ROOT", str(proj))
    monkeypatch.setattr(config, "CODE_INDEX_DB_PATH", str(db_path))
    monkeypatch.setattr(config, "CODE_INDEX_MD_PATH", str(md_path))
    monkeypatch.setattr(config, "CODE_INDEX_EMBED_PROVIDER", "fastembed")
    monkeypatch.setattr(config, "CODE_INDEX_EMBED_DIM", 4)

    async def fake_embed_docs(texts, **_kwargs):
        return [[0.1, 0.2, 0.3, 0.4] for _ in texts]

    async def fake_embed_query(_text):
        return [0.1, 0.2, 0.3, 0.4]

    monkeypatch.setattr(embedder, "embed_documents", fake_embed_docs)
    monkeypatch.setattr(embedder, "embed_query", fake_embed_query)

    idx_res = await refresh_code_index(lexical_only=False, background=False)
    assert idx_res["status"] == "ok"
    assert idx_res["stats"]["vectors"] > 0

    search_res = await search_code("verify_jwt_token", limit=5, mode="hybrid")
    assert search_res["status"] == "ok"
    assert search_res["mode"] == "hybrid"
    assert len(search_res["results"]) >= 1
    assert search_res["results"][0]["file_path"] == "auth.py"
