"""Unit tests for terminal execution tools."""

from __future__ import annotations

from pathlib import Path

from dev_tools_mcp import config
from dev_tools_mcp.tools import terminal


def test_execute_command_blocks_shell_chaining(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))

    res_and = terminal.execute_command('git add . && git commit -m "test"')
    assert res_and["status"] == "error"
    assert "shell=False" in res_and["error"]

    res_nl = terminal.execute_command('git add .\ngit commit -m "test"')
    assert res_nl["status"] == "error"
    assert "newline" in res_nl["error"]


def test_execute_command_blocks_dangerous_and_inline_python(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))

    res_rm = terminal.execute_command("rm -rf /tmp/something")
    assert res_rm["status"] == "forbidden"

    res_py = terminal.execute_command("python3 -c 'print(1)'")
    assert res_py["status"] == "forbidden"


def test_sanitized_env_strips_virtualenv_vars(monkeypatch) -> None:
    monkeypatch.setenv("VIRTUAL_ENV", "/some/dev-agent/.venv")
    monkeypatch.setenv("UV_PROJECT_ENVIRONMENT", "/some/dev-agent/.venv")
    monkeypatch.setenv("VIRTUAL_ENV_PROMPT", "(dev-agent)")
    monkeypatch.setenv("PYTHONPATH", "/some/dev-agent")

    env = terminal._sanitized_env()
    assert "VIRTUAL_ENV" not in env
    assert "UV_PROJECT_ENVIRONMENT" not in env
    assert "VIRTUAL_ENV_PROMPT" not in env
    assert "PYTHONPATH" not in env


def test_execute_command_runs_echo(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    res = terminal.execute_command("echo hello-mcp")
    assert res["status"] == "ok"
    assert res["returncode"] == 0
    assert "hello-mcp" in res["stdout"]
