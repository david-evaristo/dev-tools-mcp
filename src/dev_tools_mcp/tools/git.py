"""Safe Git integration tools executed in TARGET_PROJECT_ROOT or an allowed repo_path."""

from __future__ import annotations

import subprocess  # nosec B404
from typing import Any

from dev_tools_mcp import config
from dev_tools_mcp.tools.filesystem import resolve_allowed_dir


def _run_git(args: list[str], repo_path: str | None = None) -> dict[str, Any]:
    try:
        cwd = resolve_allowed_dir(repo_path)
    except PermissionError as exc:
        return {"status": "forbidden", "error": str(exc)}
    except ValueError as exc:
        return {"status": "error", "error": str(exc)}

    try:
        proc = subprocess.run(  # nosec B603 B607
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
            "cwd": str(cwd),
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc), "cwd": str(cwd)}


def git_status(repo_path: str | None = None) -> dict[str, Any]:
    """Check the current Git repository status (modified, staged, and untracked files).

    Args:
        repo_path: Optional path to the target Git repository (defaults to TARGET_PROJECT_ROOT,
            validated against ALLOWED_PROJECT_PATHS).
    """
    try:
        return _run_git(["status", "-sb"], repo_path=repo_path)
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def git_diff(
    cached: bool = False,
    file_path: str | None = None,
    repo_path: str | None = None,
) -> dict[str, Any]:
    """Inspect Git changes before or after editing code.

    Args:
        cached: If True, show diff of staged files (`git diff --cached`).
        file_path: Optional file path to filter the diff.
        repo_path: Optional path to the target Git repository (defaults to TARGET_PROJECT_ROOT,
            validated against ALLOWED_PROJECT_PATHS).
    """
    try:
        args = ["diff"]
        if cached:
            args.append("--cached")
        if file_path:
            args.extend(["--", file_path])
        res = _run_git(args, repo_path=repo_path)
        diff_text = res.get("output", "")
        max_chars = config.DEV_TRUNCATION_CHARS
        if len(diff_text) > max_chars:
            res["output"] = diff_text[:max_chars] + "\n... [diff truncated]"
            res["truncated"] = True
        return res
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def git_log(limit: int = 5, repo_path: str | None = None) -> dict[str, Any]:
    """Inspect recent commits to understand project history and recent decisions.

    Args:
        limit: Number of commits to return (clamped between 1 and 20, default 5).
        repo_path: Optional path to the target Git repository (defaults to TARGET_PROJECT_ROOT,
            validated against ALLOWED_PROJECT_PATHS).
    """
    try:
        return _run_git(["log", f"-n{max(1, min(limit, 20))}", "--oneline"], repo_path=repo_path)
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def git_add(
    paths: list[str] | None = None,
    all_changes: bool = False,
    repo_path: str | None = None,
) -> dict[str, Any]:
    """Stage specific files or all changes in Git.

    Args:
        paths: List of repository-relative paths to stage.
        all_changes: If True, run `git add -A` (ignores `paths`).
        repo_path: Optional path to the target Git repository (defaults to TARGET_PROJECT_ROOT,
            validated against ALLOWED_PROJECT_PATHS).
    """
    try:
        if all_changes:
            res = _run_git(["add", "-A"], repo_path=repo_path)
        else:
            clean_paths = [p.strip() for p in (paths or []) if p and p.strip()]
            if not clean_paths:
                return {
                    "status": "error",
                    "error": "Provide at least one path in 'paths' or set all_changes=True.",
                }
            res = _run_git(["add", "--", *clean_paths], repo_path=repo_path)

        if res.get("status") == "ok":
            st = _run_git(["status", "-sb"], repo_path=repo_path)
            res["git_status"] = st.get("output", "")
        return res
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def git_commit(
    message: str,
    stage_all: bool = False,
    repo_path: str | None = None,
) -> dict[str, Any]:
    """Create a Git commit safely without chaining shell commands.

    Args:
        message: Non-empty commit message.
        stage_all: If True, run `git add -A` before committing.
        repo_path: Optional path to the target Git repository (defaults to TARGET_PROJECT_ROOT,
            validated against ALLOWED_PROJECT_PATHS).
    """
    try:
        clean_msg = (message or "").strip()
        if not clean_msg:
            return {"status": "error", "error": "Commit message cannot be empty."}

        if stage_all:
            add_res = _run_git(["add", "-A"], repo_path=repo_path)
            if add_res.get("status") != "ok":
                return add_res

        staged_check = _run_git(["diff", "--cached", "--name-only"], repo_path=repo_path)
        if staged_check.get("status") != "ok":
            return staged_check
        if not staged_check.get("output", "").strip():
            return {
                "status": "error",
                "error": (
                    "No staged files to commit. Use git_add(paths=[...]) "
                    "or git_commit(message=..., stage_all=True)."
                ),
                "cwd": staged_check.get("cwd"),
            }

        return _run_git(["commit", "-m", clean_msg], repo_path=repo_path)
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
