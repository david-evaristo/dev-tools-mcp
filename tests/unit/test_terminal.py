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
    assert res["cwd"] == str(tmp_path.resolve())
    assert "hello-mcp" in res["stdout"]


def test_terminal_custom_cwd_and_sandbox_validation(tmp_path: Path, monkeypatch) -> None:
    main_dir = tmp_path / "main"
    sat_dir = tmp_path / "sat"
    outside_dir = tmp_path / "outside"
    for d in (main_dir, sat_dir, outside_dir):
        d.mkdir()
    sample_file = sat_dir / "file.txt"
    sample_file.write_text("hi", encoding="utf-8")

    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(main_dir))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(main_dir), str(sat_dir)])

    res_pwd = terminal.execute_command("pwd", cwd=str(sat_dir))
    assert res_pwd["status"] == "ok"
    assert res_pwd["cwd"] == str(sat_dir.resolve())
    assert str(sat_dir.resolve()) in res_pwd["stdout"]

    res_forbidden = terminal.execute_command("pwd", cwd=str(outside_dir))
    assert res_forbidden["status"] == "forbidden"
    assert "Access denied" in res_forbidden["error"]

    res_missing = terminal.execute_command("pwd", cwd=str(sat_dir / "missing"))
    assert res_missing["status"] == "error"
    assert "does not exist" in res_missing["error"]

    res_file = terminal.execute_command("pwd", cwd=str(sample_file))
    assert res_file["status"] == "error"
    assert "not a directory" in res_file["error"]


def test_run_tests_and_run_lint_forward_cwd(tmp_path: Path, monkeypatch) -> None:
    sat_dir = tmp_path / "sat"
    sat_dir.mkdir()
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(tmp_path)])

    captured: list[tuple[str, int | None, str | None]] = []

    def _fake_execute(command: str, timeout: int | None = None, cwd: str | None = None):
        captured.append((command, timeout, cwd))
        return {"status": "ok", "cwd": cwd}

    monkeypatch.setattr(terminal, "execute_command", _fake_execute)

    res_tests = terminal.run_tests(test_target="tests/unit", extra_args="-q", cwd=str(sat_dir))
    assert res_tests["status"] == "ok"
    assert res_tests["cwd"] == str(sat_dir)

    res_lint = terminal.run_lint(target="src", fix=True, cwd=str(sat_dir))
    assert res_lint["status"] == "ok"
    assert res_lint["cwd"] == str(sat_dir)

    assert captured == [
        ("uv run pytest tests/unit -q", 180, str(sat_dir)),
        ("uv run ruff check src --fix", 60, str(sat_dir)),
    ]
