"""Environment-driven configuration for dev-tools-mcp."""

from __future__ import annotations

import os
from pathlib import Path


def env_bool(name: str, default: bool = True) -> bool:
    """Parse a boolean environment variable."""
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def _resolve_path(value: str, base_dir: Path) -> str:
    p = Path(value).expanduser()
    if not p.is_absolute():
        p = base_dir / p
    return str(p.resolve())


DEFAULT_TARGET_ROOT = str(Path.cwd().resolve())
TARGET_PROJECT_ROOT = _resolve_path(
    os.getenv("TARGET_PROJECT_ROOT", DEFAULT_TARGET_ROOT),
    Path.cwd(),
)

_base_path = Path(TARGET_PROJECT_ROOT)

ALLOWED_PROJECT_PATHS: list[str] = [
    _resolve_path(p.strip(), _base_path)
    for p in os.getenv(
        "ALLOWED_PROJECT_PATHS",
        f"{TARGET_PROJECT_ROOT},/tmp",
    ).split(",")
    if p.strip()
]

# --- Hybrid code index settings ----------------------------------------------
CODE_INDEX_DB_PATH = _resolve_path(
    os.getenv(
        "CODE_INDEX_DB_PATH",
        str(_base_path / "data" / "code-index" / "code.db"),
    ),
    _base_path,
)
CODE_INDEX_MD_PATH = _resolve_path(
    os.getenv(
        "CODE_INDEX_MD_PATH",
        str(_base_path / "docs" / "CODE_INDEX.md"),
    ),
    _base_path,
)
CODE_INDEX_ROOT = _resolve_path(
    os.getenv("CODE_INDEX_ROOT", TARGET_PROJECT_ROOT),
    _base_path,
)
CODE_INDEX_EMBED_PROVIDER = os.getenv("CODE_INDEX_EMBED_PROVIDER", "fastembed").lower()
_default_embed_model_map = {
    "fastembed": "BAAI/bge-small-en-v1.5",
    "ollama": "nomic-embed-text",
    "gemini": "gemini-embedding-001",
    "none": "",
}
_default_embed_model = _default_embed_model_map.get(
    CODE_INDEX_EMBED_PROVIDER, "BAAI/bge-small-en-v1.5"
)
CODE_INDEX_EMBED_MODEL = os.getenv("CODE_INDEX_EMBED_MODEL") or _default_embed_model

_default_dim_map = {
    "fastembed": "384",
    "ollama": "768",
    "gemini": "768",
    "none": "0",
}
_default_dim = _default_dim_map.get(CODE_INDEX_EMBED_PROVIDER, "384")
CODE_INDEX_EMBED_DIM = int(os.getenv("CODE_INDEX_EMBED_DIM", _default_dim))
CODE_INDEX_AUTO_INCREMENTAL = env_bool("CODE_INDEX_AUTO_INCREMENTAL", True)

CODE_INDEX_FASTEMBED_BATCH_SIZE = int(os.getenv("CODE_INDEX_FASTEMBED_BATCH_SIZE", "32"))
CODE_INDEX_FASTEMBED_THREADS = int(os.getenv("CODE_INDEX_FASTEMBED_THREADS", "0"))
CODE_INDEX_FASTEMBED_CACHE_DIR = os.getenv("CODE_INDEX_FASTEMBED_CACHE_DIR", "")

CODE_INDEX_OLLAMA_URL = os.getenv("CODE_INDEX_OLLAMA_URL", "http://localhost:11434")
CODE_INDEX_OLLAMA_BATCH_SIZE = int(os.getenv("CODE_INDEX_OLLAMA_BATCH_SIZE", "16"))
CODE_INDEX_OLLAMA_TIMEOUT = int(os.getenv("CODE_INDEX_OLLAMA_TIMEOUT", "300"))
CODE_INDEX_OLLAMA_KEEP_ALIVE = os.getenv("CODE_INDEX_OLLAMA_KEEP_ALIVE", "10m")
CODE_INDEX_OLLAMA_RETRIES = int(os.getenv("CODE_INDEX_OLLAMA_RETRIES", "3"))
CODE_INDEX_OLLAMA_CONCURRENCY = int(os.getenv("CODE_INDEX_OLLAMA_CONCURRENCY", "1"))
CODE_INDEX_OLLAMA_TRUNCATE = env_bool("CODE_INDEX_OLLAMA_TRUNCATE", True)
CODE_INDEX_NOMIC_PREFIXES = env_bool("CODE_INDEX_NOMIC_PREFIXES", True)

CODE_INDEX_CHECKPOINT_BATCH = int(os.getenv("CODE_INDEX_CHECKPOINT_BATCH", "64"))
CODE_INDEX_CHUNK_SIZE = int(os.getenv("CODE_INDEX_CHUNK_SIZE", "2000"))
CODE_INDEX_CHUNK_OVERLAP = int(os.getenv("CODE_INDEX_CHUNK_OVERLAP", "200"))
CODE_INDEX_MAX_FILE_BYTES = int(os.getenv("CODE_INDEX_MAX_FILE_BYTES", "200000"))

CODE_INDEX_EXTENSIONS = {
    ".py", ".md", ".json", ".toml", ".yaml", ".yml", ".sh",
    ".js", ".ts", ".tsx", ".jsx", ".css", ".html", ".sql",
}
_semantic_excl_env = os.getenv("CODE_INDEX_SEMANTIC_EXCLUDE_EXTENSIONS")
CODE_INDEX_SEMANTIC_EXCLUDE_EXTENSIONS: set[str] = (
    {ext.strip().lower() for ext in _semantic_excl_env.split(",") if ext.strip()}
    if _semantic_excl_env is not None
    else {".json", ".css", ".html"}
)
CODE_INDEX_EXCLUDE_DIRS = {
    ".git", ".venv", "venv", "__pycache__", "node_modules", "data", ".adk",
    "artifacts", "screenshots", "dist", "build", ".next", "coverage",
    ".pytest_cache", ".ruff_cache",
}
CODE_INDEX_EXCLUDE_FILES = {
    "package-lock.json", "uv.lock", "poetry.lock", "yarn.lock", "pnpm-lock.yaml",
    "package-lock.yaml", ".services_state.json",
}
CODE_INDEX_EXCLUDE_GLOBS = {
    "docs/plan/**", "scripts/docs/**", "**/CODE_INDEX*.md", "**/*.min.js",
    "**/*.min.css", "**/*.evalset.json",
}

# --- Shell & execution limits ------------------------------------------------
DEV_SHELL_TIMEOUT = int(os.getenv("DEV_SHELL_TIMEOUT", "120"))
DEV_SHELL_MAX_OUTPUT_CHARS = int(os.getenv("DEV_SHELL_MAX_OUTPUT_CHARS", "20000"))
_allowed_cmds_raw = os.getenv("DEV_SHELL_ALLOWED_COMMANDS", "")
DEV_SHELL_ALLOWED_COMMANDS: set[str] = (
    {c.strip() for c in _allowed_cmds_raw.split(",") if c.strip()}
    if _allowed_cmds_raw
    else set()
)

# --- Filesystem read & truncation limits -------------------------------------
DEV_MAX_FILE_READ_LINES = int(os.getenv("DEV_MAX_FILE_READ_LINES", "300"))
DEV_TRUNCATION_CHARS = int(os.getenv("DEV_TRUNCATION_CHARS", "8000"))
