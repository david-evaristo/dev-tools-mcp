"""Hybrid (FTS5 BM25 + vector) code search and incremental indexing MCP tools."""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
import uuid
from pathlib import Path
from typing import Any

from dev_tools_mcp import config
from dev_tools_mcp.code_indexer import embedder, repository
from dev_tools_mcp.code_indexer.chunker import chunk_source
from dev_tools_mcp.code_indexer.collector import collect_files, is_semantic_excluded
from dev_tools_mcp.code_indexer.markdown import build_full_markdown, build_index_markdown

logger = logging.getLogger(__name__)

_BACKGROUND_JOBS: dict[str, dict[str, Any]] = {}


def _embedder_accepts_on_batch(func: Any) -> bool:
    try:
        params = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return False
    return "on_batch" in params or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
    )


def _prepare_index_changes(
    root: Path,
    md_path: Path,
    db_path: str,
    *,
    force_reindex: bool,
    full: bool,
    lexical_only: bool,
) -> dict:
    conn = repository.connect_db(db_path)
    try:
        repository.initialize_db(conn)
        previous = repository.file_hashes(conn)
        legacy_rows = conn.execute("SELECT COUNT(*) FROM code_meta").fetchone()[0]
        stored_signature = repository.stored_embed_signature(conn)
    finally:
        conn.close()

    current_signature = repository.embed_signature()
    has_existing_index = bool(previous) or legacy_rows > 0
    signature_mismatch = (
        not lexical_only
        and has_existing_index
        and stored_signature != current_signature
    )
    if signature_mismatch and not force_reindex:
        return {
            "signature_mismatch": True,
            "stored_signature": stored_signature,
            "embed_signature": current_signature,
        }

    source_files = collect_files(root, output_path=str(md_path))
    indexable_files = [
        item for item in source_files if not is_semantic_excluded(item.relative_path)
    ]
    logger.info(
        "Indexing started: %d files collected (%d indexable) in %s",
        len(source_files),
        len(indexable_files),
        root,
    )

    reset_legacy = not previous and legacy_rows > 0
    current_paths = {item.relative_path for item in indexable_files}
    removed = set(previous) - current_paths
    changed_sources = [
        item for item in indexable_files
        if force_reindex or previous.get(item.relative_path) != item.sha256
    ]

    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(build_index_markdown(source_files, root), encoding="utf-8")

    full_path = None
    if full:
        full_path = Path(db_path).expanduser().resolve().parent / "CODE_INDEX.full.md"
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(build_full_markdown(source_files, root), encoding="utf-8")

    changed: dict[str, tuple] = {}
    all_chunks: list[tuple[str, dict]] = []
    for source in changed_sources:
        chunks = chunk_source(source.relative_path, source.text)
        changed[source.relative_path] = (
            source.sha256,
            chunks,
            [],
            source.mtime_ns,
            source.size_bytes,
        )
        all_chunks.extend((source.relative_path, chunk) for chunk in chunks)

    return {
        "source_files_count": len(source_files),
        "indexable_files_count": len(indexable_files),
        "changed_sources_count": len(changed_sources),
        "removed": removed,
        "reset_legacy": reset_legacy,
        "full_path": full_path,
        "changed": changed,
        "all_chunks": all_chunks,
        "signature_mismatch": False,
        "had_signature_mismatch": signature_mismatch,
        "embed_signature": current_signature,
    }


def _load_cached_vectors(
    db_path: str,
    content_hashes: list[str],
    signature: str,
) -> dict[str, list[float]]:
    conn = repository.connect_db(db_path)
    try:
        repository.initialize_db(conn)
        return repository.existing_chunk_embeddings(conn, content_hashes, signature=signature)
    finally:
        conn.close()


def _checkpoint_vectors(
    db_path: str,
    vectors_by_hash: dict[str, list[float]],
    signature: str,
) -> None:
    if not vectors_by_hash:
        return
    conn = repository.connect_db(db_path)
    try:
        repository.save_cached_embeddings(conn, vectors_by_hash, signature=signature)
    finally:
        conn.close()


def _apply_index_changes(
    db_path: str,
    changed: dict[str, tuple],
    removed: set[str],
    reset_legacy: bool,
    embed_signature: str,
    *,
    save_signature: bool = True,
) -> tuple[int, dict]:
    conn = repository.connect_db(db_path)
    try:
        repository.initialize_db(conn)
        inserted = repository.replace_files(
            conn, changed, removed, reset_existing=reset_legacy
        )
        if save_signature:
            repository.save_embed_signature(conn, embed_signature)
            conn.commit()
        stats = repository.stats(conn)
        return inserted, stats
    finally:
        conn.close()


def _inspect_search_state(db_path: str, mode: str) -> dict:
    conn = repository.connect_db(db_path)
    try:
        repository.initialize_db(conn)
        current_signature = repository.embed_signature()
        stored_signature = repository.stored_embed_signature(conn)
        stats = repository.stats(conn)
        provider = str(getattr(config, "CODE_INDEX_EMBED_PROVIDER", "fastembed")).lower()
        needs_vec = mode != "lexical" and provider != "none"
        has_vectors = stats["vectors"] > 0 or stats["chunks"] > 0
        if needs_vec and has_vectors and stored_signature != current_signature:
            return {
                "status": "error",
                "detail": (
                    "Existing index was built with a different embedding model/task_type "
                    f"({stored_signature or 'unknown'} != {current_signature}). "
                    "Run refresh_code_index with force_reindex=true (or delete code.db if "
                    "the dimension changed), or use mode='lexical'."
                ),
                "force_reindex_required": True,
                "results": [],
            }
        return {
            "status": "ok",
            "needs_vec": needs_vec and stats["vectors"] > 0,
            "stats": stats,
        }
    finally:
        conn.close()


def _run_search_sync(
    db_path: str,
    query: str,
    vector: list[float] | None,
    limit: int,
    *,
    mode: str = "hybrid",
    path_prefix: str | None = None,
) -> dict:
    conn = repository.connect_db(db_path)
    try:
        repository.initialize_db(conn)
        results = repository.search_hybrid(
            conn,
            query,
            query_vec=vector,
            limit=limit,
            path_prefix=path_prefix,
            mode=mode,
        )
        return {"status": "ok", "results": results}
    finally:
        conn.close()


async def _execute_index(
    root: Path,
    md_path: Path,
    db_path: str,
    *,
    force_reindex: bool,
    full: bool,
    lexical_only: bool,
) -> dict:
    started = time.perf_counter()
    provider = str(getattr(config, "CODE_INDEX_EMBED_PROVIDER", "fastembed")).lower()
    skip_embeddings = lexical_only or provider == "none"

    prep = await asyncio.to_thread(
        _prepare_index_changes,
        root,
        md_path,
        db_path,
        force_reindex=force_reindex,
        full=full,
        lexical_only=skip_embeddings,
    )
    if prep.get("signature_mismatch"):
        return {
            "status": "error",
            "detail": (
                "Existing index was built with a different embedding model/task_type "
                f"({prep['stored_signature'] or 'unknown'} != {prep['embed_signature']}). "
                "Re-run with force_reindex=true to rebuild (delete code.db first if dimension changed)."
            ),
            "force_reindex_required": True,
            "db_path": db_path,
        }

    changed = prep["changed"]
    all_chunks = prep["all_chunks"]
    current_sig = prep["embed_signature"]

    chunks_embedded = 0
    chunks_reused = 0
    chunks_deduped = 0

    if all_chunks and not skip_embeddings:
        use_cache = (
            not prep.get("reset_legacy")
            and (not force_reindex or prep.get("had_signature_mismatch", False))
        )
        all_hashes = [repository.content_hash(chunk["content"]) for _, chunk in all_chunks]
        existing_vectors: dict[str, list[float]] = {}
        if use_cache:
            existing_vectors = await asyncio.to_thread(
                _load_cached_vectors, db_path, all_hashes, current_sig
            )

        unique_missing_hashes: list[str] = []
        unique_missing_texts: list[str] = []
        seen_missing: set[str] = set()
        total_missing_occurrences = 0
        for (_, chunk), chash in zip(all_chunks, all_hashes, strict=True):
            if chash not in existing_vectors:
                total_missing_occurrences += 1
                if chash not in seen_missing:
                    seen_missing.add(chash)
                    unique_missing_hashes.append(chash)
                    unique_missing_texts.append(chunk["content"])

        chunks_embedded = len(unique_missing_texts)
        chunks_deduped = total_missing_occurrences - chunks_embedded
        chunks_reused = len(all_chunks) - total_missing_occurrences

        if unique_missing_texts:
            checkpoint_buf: dict[str, list[float]] = {}
            checkpoint_every = max(1, int(getattr(config, "CODE_INDEX_CHECKPOINT_BATCH", 64)))

            def _on_batch(start_idx: int, batch_vecs: list[list[float]]) -> None:
                for offset, vec in enumerate(batch_vecs):
                    idx = start_idx + offset
                    if idx < len(unique_missing_hashes):
                        checkpoint_buf[unique_missing_hashes[idx]] = vec
                if len(checkpoint_buf) >= checkpoint_every:
                    to_flush = dict(checkpoint_buf)
                    checkpoint_buf.clear()
                    try:
                        _checkpoint_vectors(db_path, to_flush, current_sig)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Incremental checkpoint failed (continuing): %s", exc)

            if _embedder_accepts_on_batch(embedder.embed_documents):
                fresh_vectors = embedder.embed_documents(
                    unique_missing_texts, on_batch=_on_batch
                )
            else:
                fresh_vectors = embedder.embed_documents(unique_missing_texts)

            if inspect.isawaitable(fresh_vectors):
                fresh_vectors = await fresh_vectors
            if len(fresh_vectors) != len(unique_missing_texts):
                raise RuntimeError(
                    f"Inconsistent embeddings: {len(fresh_vectors)} vectors for "
                    f"{len(unique_missing_texts)} chunks"
                )
            if checkpoint_buf:
                await asyncio.to_thread(
                    _checkpoint_vectors, db_path, dict(checkpoint_buf), current_sig
                )
                checkpoint_buf.clear()

            for chash, vector in zip(unique_missing_hashes, fresh_vectors, strict=True):
                existing_vectors[chash] = vector

        offsets: dict[str, list[list[float]]] = {}
        for (file_path, _), chash in zip(all_chunks, all_hashes, strict=True):
            offsets.setdefault(file_path, []).append(existing_vectors[chash])

        for file_path, (source_hash, chunks, _, mtime_ns, size_bytes) in list(changed.items()):
            changed[file_path] = (
                source_hash,
                chunks,
                offsets.get(file_path, []),
                mtime_ns,
                size_bytes,
            )

    inserted, stats = await asyncio.to_thread(
        _apply_index_changes,
        db_path,
        changed,
        prep["removed"],
        prep["reset_legacy"] or (force_reindex and prep.get("had_signature_mismatch", False)),
        current_sig,
        save_signature=not lexical_only,
    )
    elapsed = time.perf_counter() - started

    result = {
        "status": "ok",
        "root": str(root),
        "files": prep["source_files_count"],
        "indexable_files": prep["indexable_files_count"],
        "changed_files": prep["changed_sources_count"],
        "removed_files": len(prep["removed"]),
        "chunks_embedded": chunks_embedded,
        "chunks_reused": chunks_reused,
        "chunks_deduped": chunks_deduped,
        "chunks_written": inserted,
        "skipped_files": prep["indexable_files_count"] - prep["changed_sources_count"],
        "lexical_only": skip_embeddings,
        "md_path": str(md_path),
        "full_path": str(prep["full_path"]) if prep["full_path"] else None,
        "db_path": db_path,
        "embed_signature": current_sig,
        "stats": stats,
        "elapsed_seconds": round(elapsed, 2),
    }
    logger.info("Indexing completed: %s", result)
    return result


async def search_code(
    query: str,
    limit: int = 5,
    mode: str = "hybrid",
    path_prefix: str | None = None,
) -> dict[str, Any]:
    """Hybrid search (FTS5 BM25 + vector similarity) over the indexed project codebase.

    Always use this as the primary discovery tool for finding where classes, functions,
    dependencies, modules, and docs live before reading arbitrary files.

    Args:
        query: Natural language query or exact symbol/function/class name.
        limit: Maximum number of snippets to return (1 to 20, default 5).
        mode: Search mode: 'hybrid' (default: FTS5 + vector RRF), 'lexical' (instant FTS5), or 'semantic' (vector only).
        path_prefix: Optional relative path filter (e.g. 'app/tools/').
    """
    query = (query or "").strip()
    if not query:
        return {"status": "error", "detail": "Query cannot be empty", "results": []}

    limit = max(1, min(int(limit or 5), 20))
    normalized_mode = (mode or "hybrid").strip().lower()
    if normalized_mode not in {"hybrid", "lexical", "semantic"}:
        normalized_mode = "hybrid"

    try:
        state = await asyncio.to_thread(
            _inspect_search_state, config.CODE_INDEX_DB_PATH, normalized_mode
        )
        if state["status"] != "ok":
            return {**state, "query": query, "limit": limit}

        vector: list[float] | None = None
        mode_used = normalized_mode
        warning: str | None = None

        if state.get("needs_vec"):
            try:
                raw_vec = embedder.embed_query(query)
                if inspect.isawaitable(raw_vec):
                    raw_vec = await raw_vec
                vector = raw_vec or None
            except Exception as exc:
                if normalized_mode == "semantic":
                    raise
                logger.warning(
                    "Embedder unavailable in hybrid search (%s); falling back to FTS5 lexical.",
                    exc,
                )
                mode_used = "lexical"
                warning = f"Search degraded to FTS5 lexical (embedder unavailable: {exc})"
        elif normalized_mode == "hybrid":
            mode_used = "lexical"

        search_res = await asyncio.to_thread(
            _run_search_sync,
            config.CODE_INDEX_DB_PATH,
            query,
            vector,
            limit,
            mode=mode_used,
            path_prefix=path_prefix,
        )
        if search_res["status"] != "ok":
            return {**search_res, "query": query, "limit": limit}
        payload: dict[str, Any] = {
            "status": "ok",
            "query": query,
            "limit": limit,
            "mode": mode_used,
            "results": search_res["results"],
        }
        if path_prefix:
            payload["path_prefix"] = path_prefix
        if warning:
            payload["warning"] = warning
        return payload
    except Exception as exc:
        logger.exception("Code search failed")
        return {"status": "error", "detail": str(exc), "results": []}


async def refresh_code_index(
    lexical_only: bool = True,
    background: bool = True,
    force_reindex: bool = False,
) -> dict[str, Any]:
    """Incrementally update the project's lexical/vector code index after edits.

    Args:
        lexical_only: If True, updates FTS5 and CODE_INDEX.md in <0.3s without embeddings.
        background: If True, schedules indexing asynchronously without blocking the call.
        force_reindex: If True, forces a full reindex regardless of file hashes.
    """
    root = Path(config.CODE_INDEX_ROOT).expanduser().resolve()
    md_path = Path(config.CODE_INDEX_MD_PATH).expanduser().resolve()
    db_path = config.CODE_INDEX_DB_PATH

    if not root.is_dir():
        return {"status": "error", "detail": f"Directory not found: {root}"}

    if background:
        job_id = uuid.uuid4().hex[:12]
        _BACKGROUND_JOBS[job_id] = {
            "job_id": job_id,
            "status": "running",
            "started_at": time.time(),
            "root": str(root),
        }

        async def _runner() -> None:
            try:
                res = await _execute_index(
                    root,
                    md_path,
                    db_path,
                    force_reindex=force_reindex,
                    full=False,
                    lexical_only=lexical_only,
                )
                _BACKGROUND_JOBS[job_id] = {
                    "job_id": job_id,
                    "status": res.get("status", "ok"),
                    "result": res,
                    "finished_at": time.time(),
                }
            except Exception as exc:
                logger.exception("Background indexing failed (%s)", job_id)
                _BACKGROUND_JOBS[job_id] = {
                    "job_id": job_id,
                    "status": "error",
                    "detail": str(exc),
                    "finished_at": time.time(),
                }

        asyncio.create_task(_runner())
        return {
            "status": "started",
            "job_id": job_id,
            "detail": (
                "Background indexing started without blocking. "
                "Lexical search (FTS5) remains immediately available."
            ),
        }

    try:
        return await _execute_index(
            root,
            md_path,
            db_path,
            force_reindex=force_reindex,
            full=False,
            lexical_only=lexical_only,
        )
    except Exception as exc:
        logger.exception("Code indexing failed")
        return {"status": "error", "detail": str(exc)}
