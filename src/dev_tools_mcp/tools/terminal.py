"""Safe terminal command execution tools in TARGET_PROJECT_ROOT or an allowed cwd."""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path
from typing import Any

from dev_tools_mcp import config
from dev_tools_mcp.tools.filesystem import resolve_allowed_dir

_STRIP_ENV_KEYS = (
    "UV_PROJECT_ENVIRONMENT",
    "VIRTUAL_ENV",
    "VIRTUAL_ENV_PROMPT",
    "PYTHONPATH",
)


def _sanitized_env() -> dict[str, str]:
    """Strip parent virtualenv variables so they do not leak into the target project."""
    return {k: v for k, v in os.environ.items() if k not in _STRIP_ENV_KEYS}


def _validate_command_safety(command_tokens: list[str]) -> str | None:
    """Validate that the command does not violate basic safety policies."""
    if not command_tokens:
        return "Empty command."

    prog = Path(command_tokens[0]).name

    blocked_commands = {"rm", "shutdown", "reboot", "mkfs", "dd", "format", "sudo"}
    if prog in blocked_commands:
        return f"Command '{prog}' is blocked by security policy."

    if prog in {"bash", "sh", "zsh", "python", "python3"} and any(
        arg in {"-c", "--command"} for arg in command_tokens[1:]
    ):
        return "Inline code execution (-c) is blocked. Write a script in the project and execute it."

    if config.DEV_SHELL_ALLOWED_COMMANDS and prog not in config.DEV_SHELL_ALLOWED_COMMANDS:
        return (
            f"Command '{prog}' is not in the allowed commands list: "
            f"{sorted(config.DEV_SHELL_ALLOWED_COMMANDS)}"
        )
    return None


_SHELL_OPERATORS = {"&&", "||", ";", "|", ">", ">>", "<", "2>", "2>&1"}


def execute_command(
    command: str,
    timeout: int | None = None,
    cwd: str | None = None,
) -> dict[str, Any]:
    """Execute a SINGLE terminal command inside TARGET_PROJECT_ROOT (or `cwd`) with shell=False.

    IMPORTANT: Do NOT chain commands with `&&`, `||`, `;`, `|`, or newlines (`\\n`),
    because `shell=False` does not interpret shell operators. Make one call per command,
    or use `git_add` / `git_commit` for Git operations.

    Args:
        command: Single command string with arguments (e.g. 'uv run pytest tests/unit').
        timeout: Optional timeout in seconds (capped at 300s).
        cwd: Optional working directory (defaults to TARGET_PROJECT_ROOT, validated against
            ALLOWED_PROJECT_PATHS).
    """
    if "\n" in command or "\r" in command:
        return {
            "status": "error",
            "error": (
                "execute_command runs only ONE command per call (shell=False) and does not "
                "accept multiple newline-separated commands. Make separate calls "
                "(or use git_add / git_commit for Git)."
            ),
        }

    try:
        tokens = shlex.split(command)
    except Exception as exc:
        return {"status": "error", "error": f"Command syntax error: {exc}"}

    if any(tok in _SHELL_OPERATORS for tok in tokens) or any(
        tok.endswith(";") and len(tok) > 1 for tok in tokens
    ):
        return {
            "status": "error",
            "error": (
                "execute_command runs with shell=False and does NOT support chaining or "
                "redirection operators ('&&', '||', ';', '|', '>', '<'). Run only ONE command "
                "per call (for Git, use git_add and git_commit)."
            ),
        }

    err = _validate_command_safety(tokens)
    if err:
        return {"status": "forbidden", "error": err}

    try:
        cwd_dir = resolve_allowed_dir(cwd)
    except PermissionError as exc:
        return {"status": "forbidden", "error": str(exc)}
    except ValueError as exc:
        return {"status": "error", "error": str(exc)}

    eff_timeout = min(timeout or config.DEV_SHELL_TIMEOUT, 300)

    try:
        proc = subprocess.run(
            tokens,
            cwd=str(cwd_dir),
            env=_sanitized_env(),
            capture_output=True,
            text=True,
            timeout=eff_timeout,
            shell=False,
            check=False,
        )

        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        max_chars = config.DEV_SHELL_MAX_OUTPUT_CHARS

        truncated = False
        if len(stdout) > max_chars:
            stdout = stdout[:max_chars] + f"\n... [truncated at {max_chars} chars]"
            truncated = True
        if len(stderr) > max_chars:
            stderr = stderr[:max_chars] + f"\n... [truncated at {max_chars} chars]"
            truncated = True

        return {
            "status": "ok" if proc.returncode == 0 else "error",
            "returncode": proc.returncode,
            "stdout": stdout,
            "stderr": stderr,
            "truncated": truncated,
            "cwd": str(cwd_dir),
        }
    except subprocess.TimeoutExpired:
        return {
            "status": "timeout",
            "error": f"Command timed out after {eff_timeout} seconds.",
            "cwd": str(cwd_dir),
        }
    except FileNotFoundError:
        return {
            "status": "error",
            "error": f"Executable '{tokens[0]}' not found in PATH.",
            "cwd": str(cwd_dir),
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc), "cwd": str(cwd_dir)}


def run_tests(
    test_target: str = "tests",
    extra_args: str = "",
    cwd: str | None = None,
) -> dict[str, Any]:
    """Run pytest via uv and return structured diagnostics.

    Args:
        test_target: Test path or pattern (default "tests").
        extra_args: Optional extra pytest CLI arguments.
        cwd: Optional working directory (defaults to TARGET_PROJECT_ROOT, validated against
            ALLOWED_PROJECT_PATHS).
    """
    cmd = f"uv run pytest {test_target} {extra_args}".strip()
    return execute_command(cmd, timeout=180, cwd=cwd)


def run_lint(
    target: str = ".",
    fix: bool = False,
    cwd: str | None = None,
) -> dict[str, Any]:
    """Run static analysis and linting with ruff via uv.

    Args:
        target: File or directory path to lint (default ".").
        fix: If True, pass `--fix` to ruff.
        cwd: Optional working directory (defaults to TARGET_PROJECT_ROOT, validated against
            ALLOWED_PROJECT_PATHS).
    """
    flag = "--fix" if fix else ""
    cmd = f"uv run ruff check {target} {flag}".strip()
    return execute_command(cmd, timeout=60, cwd=cwd)
