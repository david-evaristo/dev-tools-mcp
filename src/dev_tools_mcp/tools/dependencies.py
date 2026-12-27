"""Python project dependency inspection tools."""

from __future__ import annotations

import tomllib
from typing import Any

from dev_tools_mcp.tools.filesystem import resolve_allowed_dir


def inspect_dependencies(repo_path: str | None = None) -> dict[str, Any]:
    """Inspect a project's `pyproject.toml` and list configured dependencies.

    Args:
        repo_path: Optional repository directory path (defaults to TARGET_PROJECT_ROOT,
            validated against ALLOWED_PROJECT_PATHS).
    """
    try:
        root = resolve_allowed_dir(repo_path)
    except PermissionError as exc:
        return {"status": "forbidden", "error": str(exc)}
    except ValueError as exc:
        return {"status": "error", "error": str(exc)}

    try:
        pyproject_file = root / "pyproject.toml"
        if not pyproject_file.is_file():
            return {
                "status": "error",
                "cwd": str(root),
                "error": f"pyproject.toml not found in {root}",
            }

        with open(pyproject_file, "rb") as f:
            data = tomllib.load(f)

        project = data.get("project", {})
        dependencies = project.get("dependencies", [])
        optional_deps = project.get("optional-dependencies", {})
        dependency_groups = data.get("dependency-groups", {})

        return {
            "status": "ok",
            "cwd": str(root),
            "project_name": project.get("name", "unknown"),
            "python_requires": project.get("requires-python", "unknown"),
            "core_dependencies": dependencies,
            "optional_dependencies": optional_deps,
            "dependency_groups": dependency_groups,
        }
    except Exception as exc:
        return {"status": "error", "cwd": str(root), "error": str(exc)}
