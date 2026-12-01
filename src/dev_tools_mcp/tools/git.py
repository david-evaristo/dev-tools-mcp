"""Safe Git integration tools executed in TARGET_PROJECT_ROOT."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from dev_tools_mcp import config


def _run_git(args: list[str]) -> dict[str, Any]:
    cwd = Path(config.TARGET_PROJECT_ROOT).resolve()
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            shell=False,
            check=False,
            timeout=30,
        )
        return {
            "status": "ok" if proc.returncode == 0 else "error",
            "returncode": proc.returncode,
            "output": proc.stdout if proc.returncode == 0 else proc.stderr,
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def git_status() -> dict[str, Any]:
    """Check the current Git repository status (modified, staged, and untracked files)."""
    return _run_git(["status", "-sb"])


def git_diff(cached: bool = False, file_path: str | None = None) -> dict[str, Any]:
    """Inspect Git changes before or after editing code.

    Args:
        cached: If True, show diff of staged files (`git diff --cached`).
        file_path: Optional file path to filter the diff.
    """
    args = ["diff"]
    if cached:
        args.append("--cached")
    if file_path:
        args.extend(["--", file_path])
    res = _run_git(args)
    diff_text = res.get("output", "")
    max_chars = config.DEV_TRUNCATION_CHARS
    if len(diff_text) > max_chars:
        res["output"] = diff_text[:max_chars] + "\n... [diff truncated]"
        res["truncated"] = True
    return res


def git_log(limit: int = 5) -> dict[str, Any]:
    """Inspect recent commits to understand project history and recent decisions.

    Args:
        limit: Number of commits to return (clamped between 1 and 20, default 5).
    """
    return _run_git(["log", f"-n{max(1, min(limit, 20))}", "--oneline"])


def git_add(paths: list[str] | None = None, all_changes: bool = False) -> dict[str, Any]:
    """Stage specific files or all changes in Git.

    Args:
        paths: List of repository-relative paths to stage.
        all_changes: If True, run `git add -A` (ignores `paths`).
    """
    if all_changes:
        res = _run_git(["add", "-A"])
    else:
        clean_paths = [p.strip() for p in (paths or []) if p and p.strip()]
        if not clean_paths:
            return {
                "status": "error",
                "error": "Provide at least one path in 'paths' or set all_changes=True.",
            }
        res = _run_git(["add", "--", *clean_paths])

    if res.get("status") == "ok":
        st = _run_git(["status", "-sb"])
        res["git_status"] = st.get("output", "")
    return res


def git_commit(message: str, stage_all: bool = False) -> dict[str, Any]:
    """Create a Git commit safely without chaining shell commands.

    Args:
        message: Non-empty commit message.
        stage_all: If True, run `git add -A` before committing.
    """
    clean_msg = (message or "").strip()
    if not clean_msg:
        return {"status": "error", "error": "Commit message cannot be empty."}

    if stage_all:
        add_res = _run_git(["add", "-A"])
        if add_res.get("status") != "ok":
            return add_res

    staged_check = _run_git(["diff", "--cached", "--name-only"])
    if staged_check.get("status") == "ok" and not staged_check.get("output", "").strip():
        return {
            "status": "error",
            "error": (
                "No staged files to commit. Use git_add(paths=[...]) "
                "or git_commit(message=..., stage_all=True)."
            ),
        }

    return _run_git(["commit", "-m", clean_msg])
