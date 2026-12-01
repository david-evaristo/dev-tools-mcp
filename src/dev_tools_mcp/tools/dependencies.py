"""Python project dependency inspection tools."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from dev_tools_mcp import config


def inspect_dependencies() -> dict[str, Any]:
    """Inspect the target project's pyproject.toml and list configured dependencies."""
    try:
        root = Path(config.TARGET_PROJECT_ROOT).resolve()
        pyproject_file = root / "pyproject.toml"
        if not pyproject_file.is_file():
            return {"status": "error", "error": f"pyproject.toml not found in {root}"}

        with open(pyproject_file, "rb") as f:
            data = tomllib.load(f)

        project = data.get("project", {})
        dependencies = project.get("dependencies", [])
        optional_deps = project.get("optional-dependencies", {})
        dependency_groups = data.get("dependency-groups", {})

        return {
            "status": "ok",
            "project_name": project.get("name", "unknown"),
            "python_requires": project.get("requires-python", "unknown"),
            "core_dependencies": dependencies,
            "optional_dependencies": optional_deps,
            "dependency_groups": dependency_groups,
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
