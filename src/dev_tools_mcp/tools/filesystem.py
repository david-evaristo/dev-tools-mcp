"""Safe filesystem inspection and editing tools with partial range reads."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from dev_tools_mcp import config

_LINE_PREFIX_RE = re.compile(r"^\s*\d+\s*\|\s?")
_MAX_TREE_DEPTH = 10
_MAX_TREE_ENTRIES = 200

_SAFE_ENV_FILENAMES: frozenset[str] = frozenset(
    {
        ".env.example",
        ".env.sample",
        ".env.template",
    }
)

_SECRET_FILENAMES: frozenset[str] = frozenset(
    {
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        ".netrc",
        ".npmrc",
        ".pypirc",
    }
)

_SECRET_SUFFIXES: frozenset[str] = frozenset(
    {
        ".pem",
        ".key",
        ".p12",
        ".pfx",
        ".jks",
        ".keystore",
    }
)


def is_secret_file(path: Path) -> bool:
    """Return True if the filename matches a sensitive env/key/credential file pattern."""
    name = path.name.lower()
    if name in _SAFE_ENV_FILENAMES:
        return False
    if name == ".env" or name.startswith(".env."):
        return True
    if name in _SECRET_FILENAMES:
        return True
    return path.suffix.lower() in _SECRET_SUFFIXES


def _check_secret_file(resolved: Path, raw_path: str) -> None:
    if config.allow_secret_files():
        return
    if is_secret_file(resolved) or is_secret_file(Path(raw_path)):
        raise PermissionError(
            f"Access denied to sensitive file '{Path(raw_path).name}'. "
            "Set DEV_ALLOW_SECRET_FILES=true to explicitly allow access."
        )


def is_within_allowed_roots(path: Path) -> bool:
    """Return True if `path` (after symlink resolution) resides inside ALLOWED_PROJECT_PATHS."""
    resolved = path.resolve()
    for auth_root in config.ALLOWED_PROJECT_PATHS:
        auth_path = Path(auth_root).resolve()
        if resolved == auth_path or auth_path in resolved.parents:
            return True
    return False


def _check_allowed_roots(p: Path, raw_path: str) -> Path:
    if is_within_allowed_roots(p):
        return p

    raise PermissionError(
        f"Access denied to path '{raw_path}'. "
        "Path is outside the configured allowed project directories."
    )


def _validate_path(path_str: str, for_write: bool = False) -> Path:
    p = Path(path_str).expanduser()
    if not p.is_absolute():
        target_cand = (Path(config.TARGET_PROJECT_ROOT) / p).resolve()
        local_cand = (Path.cwd() / p).resolve()
        if for_write or target_cand.exists() or not local_cand.exists():
            p = target_cand
        else:
            p = local_cand
    else:
        p = p.resolve()

    _check_allowed_roots(p, path_str)
    if not p.is_dir() or is_secret_file(Path(path_str)):
        _check_secret_file(p, path_str)
    return p


def resolve_allowed_dir(path_str: str | None = None) -> Path:
    """Resolve and validate a target directory against ALLOWED_PROJECT_PATHS.

    When `path_str` is None or empty, returns `Path(config.TARGET_PROJECT_ROOT).resolve()`.
    """
    if not path_str or not path_str.strip():
        default_root = Path(config.TARGET_PROJECT_ROOT).resolve()
        return _check_allowed_roots(default_root, str(default_root))

    p = Path(path_str.strip()).expanduser()
    if not p.is_absolute():
        p = (Path(config.TARGET_PROJECT_ROOT) / p).resolve()
    else:
        p = p.resolve()

    _check_allowed_roots(p, path_str)

    if not p.exists():
        raise ValueError(f"Directory does not exist: {path_str}")
    if not p.is_dir():
        raise ValueError(f"Path is not a directory: {path_str}")
    return p


def read_file_range(path: str, start_line: int = 1, end_line: int | None = None) -> dict[str, Any]:
    """Read a file on disk or a specific line range (partial read).

    Prefer specifying `start_line` and `end_line` for files with more than 100 lines
    to save tokens and keep context focused.

    Args:
        path: Path relative to the target project or an allowed absolute path.
        start_line: Starting line number (1-indexed, default 1).
        end_line: Inclusive ending line number. Defaults to `start_line + DEV_MAX_FILE_READ_LINES - 1`.
    """
    try:
        resolved = _validate_path(path)
        if not resolved.is_file():
            return {"status": "error", "error": f"File not found: {path}"}

        lines = resolved.read_text(encoding="utf-8", errors="replace").splitlines()
        total_lines = len(lines)

        start = max(1, start_line)
        max_allowed = config.DEV_MAX_FILE_READ_LINES
        if end_line is None:
            end = min(total_lines, start + max_allowed - 1)
        else:
            end = min(total_lines, max(start, end_line))
            if (end - start + 1) > max_allowed:
                end = start + max_allowed - 1

        selected_lines = lines[start - 1 : end]
        content_with_numbers = "\n".join(
            f"{i:4d} | {line}" for i, line in enumerate(selected_lines, start=start)
        )

        return {
            "status": "ok",
            "path": str(resolved),
            "relative_path": str(resolved.relative_to(config.TARGET_PROJECT_ROOT))
            if resolved.is_relative_to(config.TARGET_PROJECT_ROOT)
            else str(resolved),
            "start_line": start,
            "end_line": end,
            "total_lines": total_lines,
            "truncated": end < total_lines,
            "content": content_with_numbers,
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def edit_file_content(path: str, target: str, replacement: str) -> dict[str, Any]:
    """Surgically replace an exact code snippet inside an existing file.

    IMPORTANT: NEVER include line-number prefixes (such as '  33 | ') returned by
    `read_file_range` in `target` or `replacement`. Provide only the exact file text.

    Args:
        path: Path to the file to modify.
        target: Exact existing text to replace (without line-number prefixes).
        replacement: New replacement text (without line-number prefixes).
    """
    try:
        resolved = _validate_path(path, for_write=True)
        if not resolved.is_file():
            return {"status": "error", "error": f"File not found for editing: {path}"}

        if not target:
            return {"status": "error", "error": "The 'target' parameter cannot be empty."}

        original_text = resolved.read_text(encoding="utf-8")
        if target not in original_text:
            target_lines = target.splitlines()
            has_line_prefixes = any(_LINE_PREFIX_RE.match(line) for line in target_lines)
            if has_line_prefixes:
                stripped = "\n".join(_LINE_PREFIX_RE.sub("", line, count=1) for line in target_lines)
                extra = (
                    " (The content without line numbers WAS found in the file!)"
                    if stripped in original_text
                    else ""
                )
                return {
                    "status": "error",
                    "error": (
                        "The 'target' parameter contains line-number prefixes (e.g. '  33 | ') "
                        "copied from read_file_range. Remove ALL 'N | ' prefixes from 'target' "
                        f"and 'replacement' and provide only the raw file text.{extra}"
                    ),
                }

            hint = ""
            first_non_empty = next((ln.strip() for ln in target_lines if ln.strip()), "")
            if first_non_empty:
                probe = first_non_empty[:60]
                matches = [
                    idx
                    for idx, orig_ln in enumerate(original_text.splitlines(), start=1)
                    if probe in orig_ln
                ]
                if matches:
                    hint = (
                        f" Hint: similar text appears on line(s) {matches[:5]}. "
                        "Verify exact indentation/whitespace with read_file_range."
                    )

            return {
                "status": "error",
                "error": (
                    "The target snippet was not found in the file exactly as provided. "
                    f"Read the file before editing and preserve exact indentation.{hint}"
                ),
            }

        if replacement and any(_LINE_PREFIX_RE.match(ln) for ln in replacement.splitlines()):
            if not any(_LINE_PREFIX_RE.match(ln) for ln in target.splitlines()):
                return {
                    "status": "error",
                    "error": (
                        "The 'replacement' parameter appears to contain line-number prefixes ('N | '). "
                        "Remove line-number prefixes before writing to disk."
                    ),
                }

        count = original_text.count(target)
        new_text = original_text.replace(target, replacement, 1)
        resolved.write_text(new_text, encoding="utf-8")

        return {
            "status": "ok",
            "path": str(resolved),
            "occurrences_found": count,
            "replaced": 1,
            "message": "File edited successfully.",
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def write_new_file(path: str, content: str, overwrite: bool = False) -> dict[str, Any]:
    """Create a new file or overwrite an existing one when explicitly allowed.

    Args:
        path: Path of the file to create.
        content: Full file content.
        overwrite: If True, overwrite the file if it already exists.
    """
    try:
        resolved = _validate_path(path, for_write=True)
        if resolved.exists() and not overwrite:
            return {
                "status": "error",
                "error": f"File already exists at '{path}'. Use overwrite=True or edit_file_content.",
            }

        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text(content, encoding="utf-8")

        return {
            "status": "ok",
            "path": str(resolved),
            "size_bytes": len(content.encode("utf-8")),
            "message": "File written successfully.",
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def list_project_tree(subpath: str = ".", max_depth: int = 2) -> dict[str, Any]:
    """List the directory and file tree while ignoring build/cache directories.

    Args:
        subpath: Relative or allowed absolute directory path (default ".").
        max_depth: Maximum traversal depth (default 2).
    """
    try:
        base = _validate_path(subpath)
        if not base.is_dir():
            return {"status": "error", "error": f"Not a valid directory: {subpath}"}

        eff_max_depth = max(0, min(int(max_depth), _MAX_TREE_DEPTH))
        entries: list[str] = []
        visited_dirs: set[Path] = {base}
        ignored_names = {".git", ".venv", "venv", "__pycache__", "node_modules", ".pytest_cache", ".adk"}

        def _walk(curr: Path, depth: int) -> None:
            if depth > eff_max_depth or len(entries) > _MAX_TREE_ENTRIES:
                return
            try:
                for item in sorted(curr.iterdir()):
                    if item.name in ignored_names:
                        continue
                    try:
                        resolved_item = item.resolve()
                    except OSError:
                        continue
                    if not is_within_allowed_roots(resolved_item):
                        continue
                    is_dir = resolved_item.is_dir()
                    entries.append(f"{'  ' * depth}{item.name}{'/' if is_dir else ''}")
                    if len(entries) > _MAX_TREE_ENTRIES:
                        return
                    if is_dir and resolved_item not in visited_dirs:
                        visited_dirs.add(resolved_item)
                        _walk(item, depth + 1)
            except PermissionError:
                pass

        _walk(base, 0)
        shown = entries[:_MAX_TREE_ENTRIES]
        return {
            "status": "ok",
            "root": str(base),
            "entries_count": len(shown),
            "tree": "\n".join(shown),
            "truncated": len(entries) > _MAX_TREE_ENTRIES,
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
