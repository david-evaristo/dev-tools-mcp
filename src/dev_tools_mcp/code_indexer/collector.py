"""Source file collection and filtering for code indexing."""

from __future__ import annotations

import fnmatch
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

from dev_tools_mcp import config


@dataclass(frozen=True, slots=True)
class SourceFile:
    """In-memory representation of a collected source file."""

    path: Path
    relative_path: str
    text: str
    sha256: str
    mtime_ns: int = 0
    size_bytes: int = 0


def is_semantic_excluded(relative_path: str) -> bool:
    """Return True if extension should appear in CODE_INDEX.md only, outside the vector/FTS DB."""
    excluded_exts = getattr(config, "CODE_INDEX_SEMANTIC_EXCLUDE_EXTENSIONS", None) or set()
    return Path(relative_path).suffix.lower() in excluded_exts


def _excluded_file(relative: str, filename: str) -> bool:
    excluded_files = getattr(config, "CODE_INDEX_EXCLUDE_FILES", set()) or set()
    if filename in excluded_files:
        return True
    excluded_globs = getattr(config, "CODE_INDEX_EXCLUDE_GLOBS", set()) or set()
    for pattern in excluded_globs:
        if fnmatch.fnmatch(relative, pattern):
            return True
    # Any generated index dump must not index itself.
    return fnmatch.fnmatch(filename, "CODE_INDEX*.md")


def collect_files(root: Path, output_path: str | None = None) -> list[SourceFile]:
    """Walk `root` and collect indexable text source files."""
    root = root.expanduser().resolve()
    excluded = set(getattr(config, "CODE_INDEX_EXCLUDE_DIRS", set()))
    extensions = {ext.lower() for ext in config.CODE_INDEX_EXTENSIONS}
    max_bytes = int(config.CODE_INDEX_MAX_FILE_BYTES)
    collected: list[SourceFile] = []

    skip_paths: set[Path] = set()
    if output_path:
        try:
            skip_paths.add(Path(output_path).expanduser().resolve())
        except (OSError, ValueError):
            pass
    try:
        skip_paths.add(Path(config.CODE_INDEX_MD_PATH).expanduser().resolve())
    except (OSError, ValueError):
        pass

    for directory, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            name for name in dirnames
            if name not in excluded and name not in {".git", ".venv", "__pycache__"}
        )
        for filename in sorted(filenames):
            path = Path(directory) / filename
            if path.suffix.lower() not in extensions:
                continue
            try:
                stat = path.stat()
                if stat.st_size > max_bytes:
                    continue
                raw = path.read_bytes()
            except OSError:
                continue
            if len(raw) > max_bytes or b"\0" in raw[:4096]:
                continue
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                try:
                    text = raw.decode("latin-1")
                except UnicodeDecodeError:
                    continue
            try:
                resolved = path.resolve()
            except OSError:
                resolved = path
            if resolved in skip_paths:
                continue
            relative = path.relative_to(root).as_posix()
            if _excluded_file(relative, filename):
                continue
            collected.append(
                SourceFile(
                    path=path,
                    relative_path=relative,
                    text=text,
                    sha256=hashlib.sha256(raw).hexdigest(),
                    mtime_ns=stat.st_mtime_ns,
                    size_bytes=len(raw),
                )
            )
    return collected
