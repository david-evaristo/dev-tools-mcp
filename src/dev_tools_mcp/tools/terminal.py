"""Safe terminal command execution tools in TARGET_PROJECT_ROOT or an allowed cwd."""

from __future__ import annotations

import os
import re
import shlex
import subprocess  # nosec B404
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

_SENSITIVE_ENV_RE = re.compile(
    r"(?:^|_)(?:SECRET|SECRETS|TOKEN|TOKENS|PASSWORD|PASSWD|MYSQL_PWD|PGPASSWORD"
    r"|API_KEY|APIKEY|PRIVATE_KEY|ACCESS_KEY|CREDENTIAL|CREDENTIALS|AUTH_TOKEN|AUTH_KEY"
    r"|COOKIE|COOKIES|SESSION_SECRET|SIGNING_KEY|CLIENT_SECRET|MASTER_KEY|ENCRYPTION_KEY"
    r"|DATABASE_URL|DB_URL|DB_PASS|DSN)(?:$|_)",
    re.IGNORECASE,
)

_BLOCKED_COMMANDS: frozenset[str] = frozenset(
    {
        "rm",
        "shred",
        "shutdown",
        "reboot",
        "poweroff",
        "halt",
        "mkfs",
        "dd",
        "format",
        "sudo",
        "su",
        "doas",
    }
)

_FIND_BLOCKED_FLAGS: frozenset[str] = frozenset(
    {"-delete", "-exec", "-execdir", "-ok", "-okdir"}
)

_SHELL_INTERP_RE = re.compile(r"^(?:ba|z|da|k|c|tc|fi)?sh$")
_PYTHON_INTERP_RE = re.compile(r"^python(?:\d+(?:\.\d+)*)?$")
_NODE_INTERP_RE = re.compile(r"^node(?:js)?$")
_PERL_RUBY_INTERP_RE = re.compile(r"^(?:perl|ruby)(?:\d+(?:\.\d+)*)?$")
_PHP_INTERP_RE = re.compile(r"^php(?:\d+(?:\.\d+)*)?$")

_RUNNER_VALUE_FLAGS: frozenset[str] = frozenset(
    {
        "--from",
        "--package",
        "--script",
        "--config-file",
        "--index-url",
        "--default-index",
        "--index",
        "--extra-index-url",
        "--find-links",
        "--cache-dir",
        "--python-preference",
        "--python-fetch",
        "--resolution",
        "--prerelease",
        "--exclude-newer",
        "--env",
        "--with",
        "--with-editable",
        "--with-requirements",
        "--python",
        "--directory",
        "--project",
        "--group",
        "--extra",
        "--env-file",
        "-C",
        "-e",
        "-f",
        "-i",
        "-p",
        "-w",
    }
)

_ENV_VALUE_FLAGS: frozenset[str] = frozenset({"-u", "--unset", "-C", "--chdir"})
_TIMEOUT_VALUE_FLAGS: frozenset[str] = frozenset({"-k", "--kill-after", "-s", "--signal"})
_NICE_VALUE_FLAGS: frozenset[str] = frozenset({"-n", "--adjustment"})


def _sanitized_env() -> dict[str, str]:
    """Strip parent virtualenv and sensitive credential variables before spawning subprocesses."""
    return {
        k: v
        for k, v in os.environ.items()
        if k not in _STRIP_ENV_KEYS and not _SENSITIVE_ENV_RE.search(k)
    }


def _skip_runner_flags(tokens: list[str], start: int) -> list[str]:
    idx = start
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "--":
            idx += 1
            break
        if tok in _RUNNER_VALUE_FLAGS:
            idx += 2
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        break
    return tokens[idx:]


def _short_flag_present(
    arg: str,
    target_chars: frozenset[str],
    stop_chars: frozenset[str] = frozenset(),
) -> bool:
    if not arg.startswith("-") or arg.startswith("--") or len(arg) < 2:
        return False
    for ch in arg[1:]:
        if ch in target_chars:
            return True
        if ch in stop_chars:
            return False
    return False


def _unwrap_command_tokens(tokens: list[str]) -> tuple[list[str], str | None]:
    """Peel common command wrappers (env, nohup, nice, timeout, uvx, uv/poetry/pipenv/pdm/hatch run)."""
    current = list(tokens)
    for _ in range(5):
        if not current:
            break
        prog = Path(current[0]).name

        if prog == "env":
            idx = 1
            while idx < len(current):
                tok = current[idx]
                if tok == "--":
                    idx += 1
                    break
                if (
                    tok in {"-S", "--split-string"}
                    or tok.startswith("--split-string=")
                    or _short_flag_present(
                        tok, frozenset({"S"}), stop_chars=frozenset({"u", "C"})
                    )
                ):
                    return [], "Option '-S'/'--split-string' on 'env' is blocked by security policy."
                if tok in _ENV_VALUE_FLAGS:
                    idx += 2
                    continue
                if tok.startswith("-") or ("=" in tok and not tok.startswith("=")):
                    idx += 1
                    continue
                break
            current = current[idx:]
            continue

        if prog == "nohup":
            current = current[1:]
            continue

        if prog == "nice":
            idx = 1
            while idx < len(current):
                tok = current[idx]
                if tok == "--":
                    idx += 1
                    break
                if tok in _NICE_VALUE_FLAGS:
                    idx += 2
                    continue
                if tok.startswith("-"):
                    idx += 1
                    continue
                break
            current = current[idx:]
            continue

        if prog == "timeout":
            idx = 1
            while idx < len(current):
                tok = current[idx]
                if tok == "--":
                    idx += 1
                    break
                if tok in _TIMEOUT_VALUE_FLAGS:
                    idx += 2
                    continue
                if tok.startswith("-"):
                    idx += 1
                    continue
                break
            # Skip the duration positional argument (even after `--`).
            if idx < len(current):
                idx += 1
            current = current[idx:]
            continue

        if prog == "uvx":
            current = _skip_runner_flags(current, 1)
            continue

        if prog in {"uv", "poetry", "pipenv", "pdm", "hatch"}:
            idx = 1
            while idx < len(current) and current[idx].startswith("-"):
                if current[idx] in _RUNNER_VALUE_FLAGS:
                    idx += 2
                else:
                    idx += 1
            if idx < len(current) and current[idx] == "run":
                current = _skip_runner_flags(current, idx + 1)
                continue
            if (
                prog == "uv"
                and idx + 1 < len(current)
                and current[idx] == "tool"
                and current[idx + 1] == "run"
            ):
                current = _skip_runner_flags(current, idx + 2)
                continue

        break

    return current, None


def _check_tokens_policy(tokens: list[str]) -> str | None:
    if not tokens:
        return "Empty command."

    prog = Path(tokens[0]).name
    args = tokens[1:]

    if prog in _BLOCKED_COMMANDS:
        return f"Command '{prog}' is blocked by security policy."

    if _SHELL_INTERP_RE.match(prog):
        for arg in args:
            if arg == "--":
                break
            if (
                arg in {"-c", "--command"}
                or arg.startswith("--command=")
                or _short_flag_present(arg, frozenset({"c"}), stop_chars=frozenset({"o"}))
            ):
                return "Inline code execution (-c) is blocked. Write a script in the project and execute it."

    if _PYTHON_INTERP_RE.match(prog):
        for arg in args:
            if arg == "--":
                break
            if (
                arg in {"-c", "--command"}
                or arg.startswith("--command=")
                or _short_flag_present(
                    arg, frozenset({"c"}), stop_chars=frozenset({"W", "X", "Q", "m"})
                )
            ):
                return "Inline code execution (-c) is blocked. Write a script in the project and execute it."

    if _NODE_INTERP_RE.match(prog):
        for arg in args:
            if arg == "--":
                break
            if (
                arg in {"-e", "--eval", "-p", "--print"}
                or arg.startswith(("--eval=", "--print="))
                or _short_flag_present(arg, frozenset({"e", "p"}), stop_chars=frozenset({"r", "C"}))
            ):
                return "Inline code execution is blocked. Write a script in the project and execute it."

    if _PERL_RUBY_INTERP_RE.match(prog):
        for arg in args:
            if arg == "--":
                break
            if arg in {"-e", "-E"} or _short_flag_present(
                arg,
                frozenset({"e", "E"}),
                stop_chars=frozenset({"I", "M", "m", "x", "F", "C", "r"}),
            ):
                return "Inline code execution is blocked. Write a script in the project and execute it."

    if _PHP_INTERP_RE.match(prog):
        for arg in args:
            if arg == "--":
                break
            if (
                arg in {"-r", "-R"}
                or arg.startswith("--run=")
                or _short_flag_present(
                    arg, frozenset({"r", "R"}), stop_chars=frozenset({"c", "d", "f", "z"})
                )
            ):
                return "Inline code execution is blocked. Write a script in the project and execute it."

    if prog == "find" and any(arg in _FIND_BLOCKED_FLAGS for arg in args):
        return "Destructive or exec flags on 'find' (-delete, -exec, -ok) are blocked by security policy."

    return None


def _validate_command_safety(command_tokens: list[str]) -> str | None:
    """Validate that the command (and any wrapped inner command) respects safety policies."""
    if not command_tokens:
        return "Empty command."

    prog = Path(command_tokens[0]).name

    if config.DEV_SHELL_ALLOWED_COMMANDS and prog not in config.DEV_SHELL_ALLOWED_COMMANDS:
        return (
            f"Command '{prog}' is not in the allowed commands list: "
            f"{sorted(config.DEV_SHELL_ALLOWED_COMMANDS)}"
        )

    err = _check_tokens_policy(command_tokens)
    if err:
        return err

    inner_tokens, unwrap_err = _unwrap_command_tokens(command_tokens)
    if unwrap_err:
        return unwrap_err

    if inner_tokens and inner_tokens != command_tokens:
        if config.DEV_SHELL_ALLOWED_COMMANDS:
            inner_prog = Path(inner_tokens[0]).name
            if inner_prog not in config.DEV_SHELL_ALLOWED_COMMANDS:
                return (
                    f"Wrapped command '{inner_prog}' is not in the allowed commands list: "
                    f"{sorted(config.DEV_SHELL_ALLOWED_COMMANDS)}"
                )
        return _check_tokens_policy(inner_tokens)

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
    For strict production hardening, configure `DEV_SHELL_ALLOWED_COMMANDS` (allowlist)
    as the primary defense; the built-in blocklist and wrapper checks are defense-in-depth.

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

    raw_timeout = config.DEV_SHELL_TIMEOUT if timeout is None else timeout
    eff_timeout = max(1, min(int(raw_timeout), 300))

    try:
        proc = subprocess.run(  # nosec B603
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
    try:
        cmd = f"uv run pytest {test_target} {extra_args}".strip()
        return execute_command(cmd, timeout=180, cwd=cwd)
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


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
    try:
        flag = "--fix" if fix else ""
        cmd = f"uv run ruff check {target} {flag}".strip()
        return execute_command(cmd, timeout=60, cwd=cwd)
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
