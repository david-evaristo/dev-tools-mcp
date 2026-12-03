"""Environment-driven configuration for dev-tools-mcp."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent
ENV_FILE = Path(os.getenv("DEV_AGENT_ENV_FILE", str(BASE_DIR / ".env")))
load_dotenv(ENV_FILE, override=False)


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
