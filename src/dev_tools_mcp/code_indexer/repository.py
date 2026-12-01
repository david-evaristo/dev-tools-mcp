"""Hybrid SQLite persistence (FTS5 BM25 + sqlite-vec + B-tree embedding cache) for code search."""

from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
import struct
import unicodedata
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import sqlite_vec

from dev_tools_mcp import config

logger = logging.getLogger(__name__)

_SCHEMA_VERSION = "2"
_EMBED_CONFIG_KEY = "embed_config"
_SCHEMA_VERSION_KEY = "schema_version"

_CAMEL_BOUNDARY_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_TOKEN_RE = re.compile(r"[A-Za-z0-9_À-ÖØ-öø-ÿ]+")

_STOPWORDS = frozenset({
    # Portuguese
    "a", "as", "o", "os", "um", "uma", "uns", "umas", "de", "da", "do", "das", "dos",
    "em", "na", "no", "nas", "nos", "por", "para", "pra", "com", "sem", "sob", "sobre",
    "que", "qual", "quais", "onde", "como", "quando", "porque", "porquê", "se", "ao",
    "aos", "e", "ou", "mas", "é", "eh", "são", "foi", "ser", "está", "estao", "esta",
    "tem", "têm", "há", "ha", "existe", "existem", "esse", "essa", "este", "isso", "isto",
    "aqui", "ali", "la", "lá", "meu", "minha", "seu", "sua",
    # English
    "the", "an", "in", "on", "at", "to", "for", "of", "with", "by", "from",
    "is", "are", "was", "were", "be", "been", "being", "have", "has", "had",
    "does", "did", "how", "where", "what", "which", "who", "when", "why",
    "and", "or", "not", "this", "that", "these", "those", "it", "its",
})


def _embed_provider() -> str:
    return str(getattr(config, "CODE_INDEX_EMBED_PROVIDER", "fastembed")).lower()


def _embed_dim() -> int:
    if _embed_provider() == "none":
        return 0
    return int(getattr(config, "CODE_INDEX_EMBED_DIM", 384))


def embed_signature() -> str:
    """Return the vector space identity (provider, model, and task_type)."""
    provider = _embed_provider()
    if provider == "none":
        return "none:-:-"
    model = str(getattr(config, "CODE_INDEX_EMBED_MODEL", ""))
    task = "RETRIEVAL_DOCUMENT" if provider == "gemini" else "-"
    return f"{provider}:{model}:{task}"


def stored_embed_signature(conn: sqlite3.Connection) -> str | None:
    """Return the signature recorded during the last full rebuild, or None."""
    row = conn.execute(
        "SELECT value FROM code_index_info WHERE key=?", (_EMBED_CONFIG_KEY,)
    ).fetchone()
    return row["value"] if row else None


def save_embed_signature(conn: sqlite3.Connection, signature: str) -> None:
    """Persist the index embedding signature after a successful indexing run."""
    conn.execute(
        """
        INSERT INTO code_index_info(key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value=excluded.value
        """,
        (_EMBED_CONFIG_KEY, signature),
    )


def _load(conn: sqlite3.Connection) -> None:
    conn.enable_load_extension(True)
    try:
        sqlite_vec.load(conn)
    finally:
        conn.enable_load_extension(False)


def connect_db(db_path: str | None = None) -> sqlite3.Connection:
    """Open a WAL-mode SQLite connection with sqlite-vec loaded."""
    path = Path(db_path or config.CODE_INDEX_DB_PATH).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    _load(conn)
    return conn


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name=?", (name,)
    ).fetchone()
    return row is not None


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_code_for_fts(text: str) -> str:
    """Normalize code/text for FTS5 while expanding camelCase and snake_case identifiers."""
    if not text:
        return ""
    extra_parts: list[str] = []
    seen_extra: set[str] = set()
    for match in _TOKEN_RE.finditer(text):
        tok = match.group(0)
        if "_" in tok or any(c.isupper() for c in tok[1:]):
            expanded = _CAMEL_BOUNDARY_RE.sub(" ", tok).replace("_", " ")
            for sub in expanded.split():
                low = sub.lower()
                if len(low) >= 2 and low != tok.lower() and low not in seen_extra:
                    seen_extra.add(low)
                    extra_parts.append(sub)
    if not extra_parts:
        return text
    return f"{text}\n{' '.join(extra_parts)}"


def _extract_query_tokens(query: str) -> list[str]:
    """Extract clean tokens for FTS5 (expanding camelCase/snake_case and removing stopwords)."""
    normalized = unicodedata.normalize("NFC", query or "")
    raw_tokens: list[str] = []
    seen: set[str] = set()
    for match in _TOKEN_RE.finditer(normalized):
        tok = match.group(0)
        low = tok.lower()
        if low not in seen:
            seen.add(low)
            raw_tokens.append(low)
        if "_" in tok or any(c.isupper() for c in tok[1:]):
            expanded = _CAMEL_BOUNDARY_RE.sub(" ", tok).replace("_", " ")
            for sub in expanded.split():
                sub_low = sub.lower()
                if len(sub_low) >= 2 and sub_low not in seen:
                    seen.add(sub_low)
                    raw_tokens.append(sub_low)

    significant = [
        t for t in raw_tokens
        if t not in _STOPWORDS and _strip_accents(t) not in _STOPWORDS and len(t) >= 2
    ]
    return significant or raw_tokens


def _escape_fts_token(token: str) -> str:
    escaped = token.replace('"', '""')
    return f'"{escaped}"'


def _ensure_fts_populated(conn: sqlite3.Connection) -> None:
    """Populate `code_fts` from `code_meta` if migrating a legacy DB."""
    meta_count = conn.execute("SELECT COUNT(*) FROM code_meta").fetchone()[0]
    if meta_count == 0:
        return
    fts_count = conn.execute("SELECT COUNT(*) FROM code_fts").fetchone()[0]
    if fts_count > 0:
        return
    rows = conn.execute(
        "SELECT rowid, file_path, symbols, content FROM code_meta"
    ).fetchall()
    conn.executemany(
        "INSERT INTO code_fts(rowid, file_path, symbols, content) VALUES (?, ?, ?, ?)",
        [
            (
                row["rowid"],
                normalize_code_for_fts(row["file_path"]),
                normalize_code_for_fts(row["symbols"] or ""),
                normalize_code_for_fts(row["content"]),
            )
            for row in rows
        ],
    )


def initialize_db(conn: sqlite3.Connection) -> None:
    """Create or migrate the code index SQLite schema."""
    dim = _embed_dim()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS code_index_info (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)
    row = conn.execute(
        "SELECT value FROM code_index_info WHERE key='dim'"
    ).fetchone()
    stored_dim = int(row["value"]) if row else None

    if dim > 0 and stored_dim is not None and stored_dim > 0 and stored_dim != dim:
        raise RuntimeError(
            f"Existing index dimension ({stored_dim}) differs from configured dimension "
            f"({dim}). Rebuild explicitly (delete code.db) or use another database path."
        )

    if dim > 0:
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS code_chunks USING vec0(
                id TEXT PRIMARY KEY,
                embedding FLOAT[DIM_PLACEHOLDER] distance_metric=cosine
            )
            """.replace("DIM_PLACEHOLDER", str(dim))
        )

    conn.execute("""
        CREATE TABLE IF NOT EXISTS code_meta (
            id TEXT PRIMARY KEY,
            file_path TEXT NOT NULL,
            chunk_index INTEGER NOT NULL,
            content TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            symbols TEXT NOT NULL DEFAULT '',
            start_line INTEGER NOT NULL DEFAULT 0,
            end_line INTEGER NOT NULL DEFAULT 0
        )
    """)
    meta_cols = _table_columns(conn, "code_meta")
    if "symbols" not in meta_cols:
        conn.execute("ALTER TABLE code_meta ADD COLUMN symbols TEXT NOT NULL DEFAULT ''")
    if "start_line" not in meta_cols:
        conn.execute("ALTER TABLE code_meta ADD COLUMN start_line INTEGER NOT NULL DEFAULT 0")
    if "end_line" not in meta_cols:
        conn.execute("ALTER TABLE code_meta ADD COLUMN end_line INTEGER NOT NULL DEFAULT 0")

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_code_meta_file
        ON code_meta(file_path)
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_code_meta_content_hash
        ON code_meta(content_hash)
    """)

    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS code_fts USING fts5(
            file_path,
            symbols,
            content,
            tokenize='unicode61 remove_diacritics 2'
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS embedding_cache (
            content_hash TEXT NOT NULL,
            embed_signature TEXT NOT NULL,
            dim INTEGER NOT NULL,
            embedding BLOB NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (content_hash, embed_signature)
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS code_files (
            file_path TEXT PRIMARY KEY,
            file_hash TEXT NOT NULL,
            indexed_at TEXT NOT NULL,
            mtime_ns INTEGER NOT NULL DEFAULT 0,
            size_bytes INTEGER NOT NULL DEFAULT 0
        )
    """)
    file_cols = _table_columns(conn, "code_files")
    if "mtime_ns" not in file_cols:
        conn.execute("ALTER TABLE code_files ADD COLUMN mtime_ns INTEGER NOT NULL DEFAULT 0")
    if "size_bytes" not in file_cols:
        conn.execute("ALTER TABLE code_files ADD COLUMN size_bytes INTEGER NOT NULL DEFAULT 0")

    if dim > 0:
        conn.execute(
            "INSERT OR IGNORE INTO code_index_info(key, value) VALUES ('dim', ?)",
            (str(dim),),
        )
    conn.execute(
        """
        INSERT INTO code_index_info(key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value=excluded.value
        """,
        (_SCHEMA_VERSION_KEY, _SCHEMA_VERSION),
    )
    _ensure_fts_populated(conn)
    conn.commit()


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """Wrap vector, FTS, metadata, and file hash updates in an atomic transaction."""
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def content_hash(text: str) -> str:
    """Compute SHA-256 hash for chunk content deduplication."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def chunk_id(file_path: str, chunk_index: int, content: str) -> str:
    """Compute a deterministic chunk ID."""
    raw = f"{file_path}\0{chunk_index}\0{content}".encode()
    return hashlib.sha256(raw).hexdigest()[:32]


def serialize_vec(vec: Sequence[float], expected_dim: int | None = None) -> bytes:
    """Pack a float vector into little-endian float32 bytes."""
    if expected_dim is not None and expected_dim > 0 and len(vec) != expected_dim:
        raise ValueError(
            f"Invalid dimension: got {len(vec)}, expected {expected_dim}"
        )
    if not vec:
        raise ValueError("Empty embedding vector")
    values = [float(value) for value in vec]
    return struct.pack(f"{len(values)}f", *values)


def deserialize_vec(blob: bytes, expected_dim: int | None = None) -> list[float]:
    """Unpack little-endian float32 bytes into a list of floats."""
    if not blob:
        return []
    values = struct.unpack(f"{len(blob) // 4}f", blob)
    if expected_dim is not None and expected_dim > 0 and len(values) != expected_dim:
        raise ValueError(
            f"Invalid dimension: got {len(values)}, expected {expected_dim}"
        )
    return list(values)


def save_cached_embeddings(
    conn: sqlite3.Connection,
    vectors_by_hash: dict[str, Sequence[float]],
    signature: str | None = None,
) -> int:
    """Persist embeddings into the B-tree `embedding_cache` table."""
    if not vectors_by_hash:
        return 0
    sig = signature or embed_signature()
    dim = _embed_dim()
    now = datetime.now(UTC).isoformat()
    rows = [
        (chash, sig, len(vec), serialize_vec(vec, dim), now)
        for chash, vec in vectors_by_hash.items()
    ]
    with transaction(conn):
        conn.executemany(
            """
            INSERT INTO embedding_cache(content_hash, embed_signature, dim, embedding, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(content_hash, embed_signature) DO UPDATE SET
                dim=excluded.dim,
                embedding=excluded.embedding,
                updated_at=excluded.updated_at
            """,
            rows,
        )
    return len(rows)


def existing_chunk_embeddings(
    conn: sqlite3.Connection,
    content_hashes: Sequence[str],
    signature: str | None = None,
) -> dict[str, list[float]]:
    """Look up cached embeddings via B-tree index `embedding_cache` (with legacy fallback)."""
    if not content_hashes:
        return {}

    dim = _embed_dim()
    if dim <= 0:
        return {}
    sig = signature or embed_signature()
    results: dict[str, list[float]] = {}
    unique_hashes = list(set(content_hashes))
    batch_size = 500

    for i in range(0, len(unique_hashes), batch_size):
        sub_hashes = unique_hashes[i : i + batch_size]
        placeholders = ",".join("?" for _ in sub_hashes)
        rows = conn.execute(
            f"""
            SELECT content_hash, embedding
            FROM embedding_cache
            WHERE embed_signature = ?
              AND dim = ?
              AND content_hash IN ({placeholders})
            """,
            [sig, dim, *sub_hashes],
        ).fetchall()
        for row in rows:
            chash = row["content_hash"]
            if chash not in results:
                try:
                    results[chash] = deserialize_vec(row["embedding"], dim)
                except (ValueError, struct.error) as exc:
                    logger.debug("Ignored invalid cached embedding (%s): %s", chash[:8], exc)

    if not results and stored_embed_signature(conn) == sig and _table_exists(conn, "code_chunks"):
        wanted = set(unique_hashes)
        id_to_hash = {
            row["id"]: row["content_hash"]
            for row in conn.execute("SELECT id, content_hash FROM code_meta")
            if row["content_hash"] in wanted
        }
        if id_to_hash:
            for row in conn.execute("SELECT id, embedding FROM code_chunks"):
                chash = id_to_hash.get(row["id"])
                if chash and chash not in results:
                    try:
                        results[chash] = deserialize_vec(row["embedding"], dim)
                    except (ValueError, struct.error) as exc:
                        logger.debug("Ignored invalid legacy vector (%s): %s", chash[:8], exc)

    return results


def file_hashes(conn: sqlite3.Connection) -> dict[str, str]:
    """Return mapping of indexed relative file paths to their SHA-256 hashes."""
    return {
        row["file_path"]: row["file_hash"]
        for row in conn.execute("SELECT file_path, file_hash FROM code_files")
    }


def _delete_file_rows(conn: sqlite3.Connection, file_path: str, has_vec: bool) -> None:
    rows = conn.execute(
        "SELECT rowid, id FROM code_meta WHERE file_path=?", (file_path,)
    ).fetchall()
    if rows:
        rowids = [(row["rowid"],) for row in rows]
        conn.executemany("DELETE FROM code_fts WHERE rowid=?", rowids)
        if has_vec:
            ids = [(row["id"],) for row in rows]
            conn.executemany("DELETE FROM code_chunks WHERE id=?", ids)
    conn.execute("DELETE FROM code_meta WHERE file_path=?", (file_path,))


def replace_files(
    conn: sqlite3.Connection,
    changed_files: dict[str, tuple],
    removed_files: set[str],
    reset_existing: bool = False,
) -> int:
    """Apply file additions, updates, and removals across metadata, FTS5, and vector tables."""
    now = datetime.now(UTC).isoformat()
    dim = _embed_dim()
    sig = embed_signature()
    has_vec = dim > 0 and _table_exists(conn, "code_chunks")
    written = 0

    with transaction(conn):
        if reset_existing:
            if has_vec:
                conn.execute("DELETE FROM code_chunks")
            conn.execute("DELETE FROM code_fts")
            conn.execute("DELETE FROM code_meta")
            conn.execute("DELETE FROM code_files")

        for file_path in removed_files:
            _delete_file_rows(conn, file_path, has_vec)
            conn.execute("DELETE FROM code_files WHERE file_path=?", (file_path,))

        for file_path, payload in changed_files.items():
            if len(payload) == 5:
                source_hash, chunks, embeddings, mtime_ns, size_bytes = payload
            else:
                source_hash, chunks, embeddings = payload
                mtime_ns, size_bytes = 0, 0

            has_file_vecs = bool(embeddings) and has_vec
            if embeddings and len(chunks) != len(embeddings):
                raise ValueError(f"Inconsistent embeddings for {file_path}")

            _delete_file_rows(conn, file_path, has_vec)

            vec_rows: list[tuple[str, bytes]] = []
            cache_rows: list[tuple[str, str, int, bytes, str]] = []

            for idx, chunk in enumerate(chunks):
                content = chunk["content"]
                c_idx = int(chunk["chunk_index"])
                symbols = str(chunk.get("symbols", "") or "")
                start_line = int(chunk.get("start_line", 0) or 0)
                end_line = int(chunk.get("end_line", 0) or 0)
                cid = chunk_id(file_path, c_idx, content)
                chash = content_hash(content)

                cur = conn.execute(
                    """
                    INSERT INTO code_meta(
                        id, file_path, chunk_index, content, content_hash,
                        created_at, symbols, start_line, end_line
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (cid, file_path, c_idx, content, chash, now, symbols, start_line, end_line),
                )
                rowid = cur.lastrowid
                conn.execute(
                    "INSERT INTO code_fts(rowid, file_path, symbols, content) VALUES (?, ?, ?, ?)",
                    (
                        rowid,
                        normalize_code_for_fts(file_path),
                        normalize_code_for_fts(symbols),
                        normalize_code_for_fts(content),
                    ),
                )
                if has_file_vecs:
                    vector = serialize_vec(embeddings[idx], dim)
                    vec_rows.append((cid, vector))
                    cache_rows.append((chash, sig, dim, vector, now))
                written += 1

            if vec_rows:
                conn.executemany(
                    "INSERT INTO code_chunks(id, embedding) VALUES (?, ?)",
                    vec_rows,
                )
                conn.executemany(
                    """
                    INSERT INTO embedding_cache(content_hash, embed_signature, dim, embedding, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(content_hash, embed_signature) DO UPDATE SET
                        dim=excluded.dim,
                        embedding=excluded.embedding,
                        updated_at=excluded.updated_at
                    """,
                    cache_rows,
                )

            conn.execute(
                """
                INSERT INTO code_files(file_path, file_hash, indexed_at, mtime_ns, size_bytes)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(file_path) DO UPDATE SET
                    file_hash=excluded.file_hash,
                    indexed_at=excluded.indexed_at,
                    mtime_ns=excluded.mtime_ns,
                    size_bytes=excluded.size_bytes
                """,
                (file_path, source_hash, now, int(mtime_ns), int(size_bytes)),
            )

    return written


def _normalize_prefix(path_prefix: str | None) -> str | None:
    if not path_prefix:
        return None
    cleaned = path_prefix.strip().lstrip("./")
    return cleaned or None


def _row_to_result(row: sqlite3.Row, *, score: float, distance: float | None = None) -> dict:
    keys = row.keys()
    return {
        "id": row["id"] if "id" in keys else "",
        "file_path": row["file_path"],
        "chunk_index": row["chunk_index"],
        "symbols": row["symbols"] if "symbols" in keys else "",
        "start_line": row["start_line"] if "start_line" in keys else 0,
        "end_line": row["end_line"] if "end_line" in keys else 0,
        "content": row["content"],
        "distance": distance,
        "score": round(float(score), 6),
    }


def search_fts(
    conn: sqlite3.Connection,
    query: str,
    limit: int = 5,
    path_prefix: str | None = None,
) -> list[dict]:
    """Lexical and symbol search via SQLite FTS5 with weighted BM25 ranking."""
    k = max(1, min(int(limit), 50))
    tokens = _extract_query_tokens(query)
    if not tokens:
        return []

    prefix = _normalize_prefix(path_prefix)
    escaped = [_escape_fts_token(t) for t in tokens]

    def _run_match(fts_expr: str, fetch_k: int) -> list[sqlite3.Row]:
        where_prefix = " AND m.file_path LIKE ?" if prefix else ""
        params: list = [fts_expr]
        if prefix:
            params.append(f"{prefix}%")
        params.append(fetch_k)
        return conn.execute(
            f"""
            SELECT m.id, m.file_path, m.chunk_index, m.symbols,
                   m.start_line, m.end_line, m.content,
                   bm25(code_fts, 4.0, 6.0, 1.0) AS rank_score
            FROM code_fts
            JOIN code_meta AS m ON m.rowid = code_fts.rowid
            WHERE code_fts MATCH ?{where_prefix}
            ORDER BY rank_score ASC
            LIMIT ?
            """,
            params,
        ).fetchall()

    rows: list[sqlite3.Row] = []
    seen_ids: set[str] = set()

    if 2 <= len(escaped) <= 5:
        for row in _run_match(" AND ".join(escaped), k):
            if row["id"] not in seen_ids:
                seen_ids.add(row["id"])
                rows.append(row)

    if len(rows) < k:
        for row in _run_match(" OR ".join(escaped), k * 2):
            if row["id"] not in seen_ids:
                seen_ids.add(row["id"])
                rows.append(row)
                if len(rows) >= k:
                    break

    results: list[dict] = []
    for row in rows[:k]:
        bm25_val = float(row["rank_score"]) if row["rank_score"] is not None else 0.0
        norm_score = abs(bm25_val) / (1.0 + abs(bm25_val)) if bm25_val < 0 else 0.0
        item = _row_to_result(row, score=norm_score, distance=None)
        item["match_sources"] = ["lexical"]
        results.append(item)
    return results


def search(
    conn: sqlite3.Connection,
    query_vec: list[float],
    limit: int = 5,
    path_prefix: str | None = None,
) -> list[dict]:
    """Semantic vector search via sqlite-vec."""
    k = max(1, min(int(limit), 50))
    dim = _embed_dim()
    if dim <= 0 or not _table_exists(conn, "code_chunks"):
        return []
    prefix = _normalize_prefix(path_prefix)
    fetch_k = min(50, k * 4) if prefix else k
    vector = serialize_vec(query_vec, dim)
    rows = conn.execute(
        """
        SELECT m.id, m.file_path, m.chunk_index, m.symbols,
               m.start_line, m.end_line, m.content, c.distance
        FROM code_chunks AS c
        JOIN code_meta AS m ON m.id = c.id
        WHERE c.embedding MATCH ? AND k = ?
        ORDER BY c.distance
        """,
        (vector, fetch_k),
    ).fetchall()

    results: list[dict] = []
    for row in rows:
        if prefix and not str(row["file_path"]).startswith(prefix):
            continue
        distance = float(row["distance"]) if row["distance"] is not None else None
        score = 1.0 / (1.0 + max(distance or 0.0, 0.0))
        item = _row_to_result(row, score=score, distance=distance)
        item["match_sources"] = ["semantic"]
        results.append(item)
        if len(results) >= k:
            break
    return results


def search_hybrid(
    conn: sqlite3.Connection,
    query: str,
    query_vec: list[float] | None = None,
    *,
    limit: int = 5,
    path_prefix: str | None = None,
    mode: str = "hybrid",
    rrf_k: int = 60,
) -> list[dict]:
    """Hybrid search combining FTS5 BM25 and vector similarity via Reciprocal Rank Fusion (RRF)."""
    k = max(1, min(int(limit), 50))
    normalized_mode = (mode or "hybrid").strip().lower()

    if normalized_mode == "lexical":
        return search_fts(conn, query, limit=k, path_prefix=path_prefix)

    if normalized_mode == "semantic":
        if not query_vec:
            return []
        return search(conn, query_vec, limit=k, path_prefix=path_prefix)

    candidate_k = min(50, max(k * 4, 20))
    lex_hits = search_fts(conn, query, limit=candidate_k, path_prefix=path_prefix)
    vec_hits = (
        search(conn, query_vec, limit=candidate_k, path_prefix=path_prefix)
        if query_vec
        else []
    )

    if not vec_hits:
        return lex_hits[:k]
    if not lex_hits:
        return vec_hits[:k]

    fused: dict[str, dict] = {}
    scores: dict[str, float] = {}
    sources: dict[str, list[str]] = {}

    for rank, item in enumerate(lex_hits, start=1):
        cid = item["id"] or f"{item['file_path']}#{item['chunk_index']}"
        fused.setdefault(cid, dict(item))
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (rrf_k + rank)
        sources.setdefault(cid, []).append("lexical")

    for rank, item in enumerate(vec_hits, start=1):
        cid = item["id"] or f"{item['file_path']}#{item['chunk_index']}"
        if cid not in fused:
            fused[cid] = dict(item)
        elif fused[cid].get("distance") is None and item.get("distance") is not None:
            fused[cid]["distance"] = item["distance"]
        scores[cid] = scores.get(cid, 0.0) + 1.15 / (rrf_k + rank)
        sources.setdefault(cid, []).append("semantic")

    ranked_ids = sorted(fused, key=lambda cid: scores[cid], reverse=True)[:k]
    output: list[dict] = []
    for cid in ranked_ids:
        entry = fused[cid]
        entry["score"] = round(scores[cid], 6)
        entry["match_sources"] = sources[cid]
        output.append(entry)
    return output


def stats(conn: sqlite3.Connection) -> dict:
    """Return row counts for all index tables."""
    chunks = conn.execute("SELECT COUNT(*) FROM code_meta").fetchone()[0]
    files = conn.execute("SELECT COUNT(*) FROM code_files").fetchone()[0]
    vectors = (
        conn.execute("SELECT COUNT(*) FROM code_chunks").fetchone()[0]
        if _table_exists(conn, "code_chunks")
        else 0
    )
    fts_rows = (
        conn.execute("SELECT COUNT(*) FROM code_fts").fetchone()[0]
        if _table_exists(conn, "code_fts")
        else 0
    )
    cached = (
        conn.execute("SELECT COUNT(*) FROM embedding_cache").fetchone()[0]
        if _table_exists(conn, "embedding_cache")
        else 0
    )
    return {
        "chunks": chunks,
        "files": files,
        "vectors": vectors,
        "fts_rows": fts_rows,
        "cached_embeddings": cached,
    }
