"""Live filesystem code discovery tools (`grep_search` via ripgrep + `find_files` via glob)."""

from __future__ import annotations

import asyncio
import fnmatch
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from dev_tools_mcp import config
from dev_tools_mcp.tools.filesystem import (
    _validate_path,
    is_secret_file,
    is_within_allowed_roots,
    resolve_allowed_dir,
)

_SECRET_RIPGREP_GLOBS: tuple[str, ...] = (
    "!.env",
    "!*.pem",
    "!*.key",
    "!*.p12",
    "!*.pfx",
    "!*.jks",
    "!*.keystore",
    "!id_rsa",
    "!id_dsa",
    "!id_ecdsa",
    "!id_ed25519",
    "!.netrc",
    "!.npmrc",
    "!.pypirc",
)

DEFAULT_IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        ".pytest_cache",
        ".ruff_cache",
        ".adk",
        "dist",
        "build",
        ".next",
        "coverage",
    }
)

_MAX_LINE_PREVIEW_CHARS = 300
_MAX_FILE_BYTES = 512 * 1024


def _format_rel_path(file_path: Path, root: Path) -> str:
    try:
        return file_path.resolve().relative_to(root).as_posix()
    except ValueError:
        return file_path.as_posix()


def _truncate_line(text: str) -> str:
    cleaned = text.rstrip("\r\n")
    if len(cleaned) <= _MAX_LINE_PREVIEW_CHARS:
        return cleaned
    return cleaned[: _MAX_LINE_PREVIEW_CHARS - 3] + "..."


def _resolve_search_target(path: str | None) -> tuple[Path, Path]:
    """Return `(target_path, base_root)` for either a directory or a single file."""
    if not path or not path.strip():
        root = resolve_allowed_dir(None)
        return root, root

    validated = _validate_path(path.strip())
    if not validated.exists():
        raise ValueError(f"Path does not exist: {path}")
    if validated.is_file():
        return validated, validated.parent
    return validated, validated


def _matches_pattern(relative_posix: str, filename: str, pattern: str) -> bool:
    """Match a relative path or filename against a glob pattern."""
    norm_pattern = pattern.strip().replace("\\", "/")
    if not norm_pattern or norm_pattern == "*":
        return True
    if "/" not in norm_pattern:
        return fnmatch.fnmatch(filename, norm_pattern) or fnmatch.fnmatch(
            relative_posix, norm_pattern
        )
    if fnmatch.fnmatch(relative_posix, norm_pattern):
        return True
    # Handle leading `**/` matching root-level files as well (e.g. `**/foo.py` -> `foo.py`).
    if norm_pattern.startswith("**/") and fnmatch.fnmatch(relative_posix, norm_pattern[3:]):
        return True
    return False


async def _grep_with_ripgrep(
    rg_bin: str,
    query: str,
    target: Path,
    base_root: Path,
    *,
    glob: str | None,
    is_regex: bool,
    case_sensitive: bool,
    max_results: int,
    context_lines: int,
) -> dict[str, Any]:
    cmd: list[str] = [
        rg_bin,
        "--json",
        "--color=never",
        "--max-filesize",
        "512K",
    ]
    if not is_regex:
        cmd.append("--fixed-strings")
    cmd.append("--case-sensitive" if case_sensitive else "--ignore-case")
    if context_lines > 0:
        cmd.extend(["--context", str(context_lines)])
    allow_secrets = config.allow_secret_files()
    if glob and glob.strip():
        cmd.extend(["--glob", glob.strip()])
    for ignored in sorted(DEFAULT_IGNORED_DIRS):
        cmd.extend(["--glob", f"!{ignored}/**"])
    if not allow_secrets:
        for secret_glob in _SECRET_RIPGREP_GLOBS:
            cmd.extend(["--glob", secret_glob])

    cmd.extend(["--", query, str(target)])

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout_bytes, stderr_bytes = await asyncio.wait_for(proc.communicate(), timeout=30.0)

    # ripgrep exit codes: 0 = matches found, 1 = no matches, 2 = error
    if proc.returncode not in (0, 1):
        err = stderr_bytes.decode("utf-8", errors="replace").strip()
        return {
            "status": "error",
            "error": err or f"ripgrep exited with code {proc.returncode}",
            "results": [],
        }

    results: list[dict[str, Any]] = []
    truncated = False
    for raw_line in stdout_bytes.decode("utf-8", errors="replace").splitlines():
        if not raw_line:
            continue
        try:
            event = json.loads(raw_line)
        except json.JSONDecodeError:
            continue
        event_type = event.get("type")
        if event_type not in ("match", "context"):
            continue
        data = event.get("data") or {}
        path_text = (data.get("path") or {}).get("text")
        line_number = data.get("line_number")
        line_text = (data.get("lines") or {}).get("text", "")
        if not path_text or line_number is None:
            continue
        path_obj = Path(path_text)
        try:
            resolved_path = path_obj.resolve()
        except OSError:
            continue
        if not is_within_allowed_roots(resolved_path):
            continue
        if not allow_secrets and (is_secret_file(path_obj) or is_secret_file(resolved_path)):
            continue

        if event_type == "match":
            if len(results) >= max_results:
                truncated = True
                break
            results.append(
                {
                    "file": _format_rel_path(Path(path_text), base_root),
                    "line": int(line_number),
                    "text": _truncate_line(line_text),
                }
            )
        elif context_lines > 0 and results:
            # Attach context lines only while under the match cap.
            ctx_list = results[-1].setdefault("context", [])
            ctx_list.append(f"{int(line_number)}: {_truncate_line(line_text)}")

    return {
        "status": "ok",
        "engine": "ripgrep",
        "root": str(base_root),
        "query": query,
        "total_matches": len(results),
        "truncated": truncated,
        "results": results,
    }


def _grep_with_python(
    query: str,
    target: Path,
    base_root: Path,
    *,
    glob: str | None,
    is_regex: bool,
    case_sensitive: bool,
    max_results: int,
    context_lines: int,
) -> dict[str, Any]:
    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        pattern = re.compile(query if is_regex else re.escape(query), flags)
    except re.error as exc:
        return {"status": "error", "error": f"Invalid regex pattern: {exc}", "results": []}

    allow_secrets = config.allow_secret_files()
    files_to_scan: list[Path] = []
    if target.is_file():
        if is_within_allowed_roots(target) and (
            allow_secrets or not (is_secret_file(target) or is_secret_file(target.resolve()))
        ):
            files_to_scan.append(target)
    else:
        for directory, dirnames, filenames in os.walk(target):
            dirnames[:] = sorted(
                d for d in dirnames if d not in DEFAULT_IGNORED_DIRS and not d.startswith(".")
            )
            for fname in sorted(filenames):
                fpath = Path(directory) / fname
                try:
                    resolved_fpath = fpath.resolve()
                except OSError:
                    continue
                if not is_within_allowed_roots(resolved_fpath):
                    continue
                if not allow_secrets and (
                    is_secret_file(fpath) or is_secret_file(resolved_fpath)
                ):
                    continue
                rel = _format_rel_path(fpath, base_root)
                if glob and not _matches_pattern(rel, fname, glob):
                    continue
                files_to_scan.append(fpath)

    results: list[dict[str, Any]] = []
    truncated = False

    for fpath in files_to_scan:
        try:
            if fpath.stat().st_size > _MAX_FILE_BYTES:
                continue
            raw = fpath.read_bytes()
        except OSError:
            continue
        if b"\0" in raw[:4096]:
            continue
        text = raw.decode("utf-8", errors="replace")
        lines = text.splitlines()
        rel = _format_rel_path(fpath, base_root)

        for idx, line in enumerate(lines):
            if pattern.search(line):
                if len(results) >= max_results:
                    truncated = True
                    break
                entry: dict[str, Any] = {
                    "file": rel,
                    "line": idx + 1,
                    "text": _truncate_line(line),
                }
                if context_lines > 0:
                    start = max(0, idx - context_lines)
                    end = min(len(lines), idx + context_lines + 1)
                    entry["context"] = [
                        f"{i + 1}: {_truncate_line(lines[i])}"
                        for i in range(start, end)
                        if i != idx
                    ]
                results.append(entry)
        if truncated:
            break

    return {
        "status": "ok",
        "engine": "python",
        "root": str(base_root),
        "query": query,
        "total_matches": len(results),
        "truncated": truncated,
        "results": results,
    }


async def grep_search(
    query: str,
    path: str | None = None,
    glob: str | None = None,
    is_regex: bool = False,
    case_sensitive: bool = False,
    max_results: int = 50,
    context_lines: int = 0,
) -> dict[str, Any]:
    """Search live source files on disk for exact strings or regex patterns (powered by ripgrep).

    Always reflects the current filesystem state with zero indexing lag. Use this as the primary
    tool to locate symbols, function/class definitions, imports, routes, and references.

    Args:
        query: Exact text or regular expression to search for.
        path: Optional target directory or file (relative to TARGET_PROJECT_ROOT or an allowed absolute path).
        glob: Optional glob filter for files (e.g. '*.py', 'src/**/*.ts').
        is_regex: Treat `query` as a regular expression (default False = literal substring).
        case_sensitive: Enable case-sensitive matching (default False).
        max_results: Maximum number of matching lines to return (1 to 200, default 50).
        context_lines: Number of surrounding lines to include per match (0 to 5, default 0).
    """
    cleaned_query = (query or "").strip()
    if not cleaned_query:
        return {"status": "error", "error": "Query cannot be empty.", "results": []}

    capped_max = max(1, min(int(max_results or 50), 200))
    capped_ctx = max(0, min(int(context_lines or 0), 5))

    try:
        target, base_root = _resolve_search_target(path)
    except Exception as exc:
        return {"status": "error", "error": str(exc), "results": []}

    rg_bin = shutil.which("rg")
    if rg_bin:
        try:
            return await _grep_with_ripgrep(
                rg_bin,
                cleaned_query,
                target,
                base_root,
                glob=glob,
                is_regex=is_regex,
                case_sensitive=case_sensitive,
                max_results=capped_max,
                context_lines=capped_ctx,
            )
        except Exception as exc:
            return {"status": "error", "error": str(exc), "results": []}

    return await asyncio.to_thread(
        _grep_with_python,
        cleaned_query,
        target,
        base_root,
        glob=glob,
        is_regex=is_regex,
        case_sensitive=case_sensitive,
        max_results=capped_max,
        context_lines=capped_ctx,
    )


def _find_files_sync(
    pattern: str,
    root: Path,
    *,
    max_results: int,
    include_hidden: bool,
) -> dict[str, Any]:
    matches: list[str] = []
    truncated = False

    allow_secrets = config.allow_secret_files()
    for directory, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in DEFAULT_IGNORED_DIRS and (include_hidden or not d.startswith("."))
        )
        for fname in sorted(filenames):
            if not include_hidden and fname.startswith("."):
                continue
            fpath = Path(directory) / fname
            try:
                resolved_fpath = fpath.resolve()
            except OSError:
                continue
            if not is_within_allowed_roots(resolved_fpath):
                continue
            if not allow_secrets and (
                is_secret_file(fpath) or is_secret_file(resolved_fpath)
            ):
                continue
            rel = _format_rel_path(fpath, root)
            if _matches_pattern(rel, fname, pattern):
                if len(matches) >= max_results:
                    truncated = True
                    break
                matches.append(rel)
        if truncated:
            break

    return {
        "status": "ok",
        "root": str(root),
        "pattern": pattern,
        "total_matches": len(matches),
        "truncated": truncated,
        "files": matches,
    }


async def find_files(
    pattern: str = "*",
    path: str | None = None,
    max_results: int = 100,
    include_hidden: bool = False,
) -> dict[str, Any]:
    """Find files on disk matching a glob pattern while skipping build/cache directories.

    Use this to quickly locate files by name or path pattern across any allowed repository.

    Args:
        pattern: Filename or relative path glob (e.g. '*.py', '*mcp*', 'tests/**/*.py').
        path: Optional target directory (relative to TARGET_PROJECT_ROOT or an allowed absolute path).
        max_results: Maximum number of file paths to return (1 to 500, default 100).
        include_hidden: Include dot-files and dot-directories outside ignored caches (default False).
    """
    capped_max = max(1, min(int(max_results or 100), 500))
    clean_pattern = (pattern or "*").strip() or "*"

    try:
        root = resolve_allowed_dir(path)
    except Exception as exc:
        return {"status": "error", "error": str(exc), "files": []}

    return await asyncio.to_thread(
        _find_files_sync,
        clean_pattern,
        root,
        max_results=capped_max,
        include_hidden=include_hidden,
    )
