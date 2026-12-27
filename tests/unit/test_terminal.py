"""Unit tests for terminal execution tools."""

from __future__ import annotations

from pathlib import Path

from dev_tools_mcp import config
from dev_tools_mcp.tools import terminal


def test_execute_command_blocks_shell_chaining(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(tmp_path)])

    res_and = terminal.execute_command('git add . && git commit -m "test"')
    assert res_and["status"] == "error"
    assert "shell=False" in res_and["error"]

    res_nl = terminal.execute_command('git add .\ngit commit -m "test"')
    assert res_nl["status"] == "error"
    assert "newline" in res_nl["error"]


def test_execute_command_blocks_dangerous_and_inline_python(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(tmp_path)])
    monkeypatch.setattr(config, "DEV_SHELL_ALLOWED_COMMANDS", set())

    blocked_cmds = [
        "rm -rf /tmp/something",
        "python3 -c 'print(1)'",
        "python3 -c'print(1)'",
        "python3 -uc 'print(1)'",
        "python3.13 -c 'print(1)'",
        "uv run python -c 'print(1)'",
        "uv run --with foo python3.13 -c 'print(1)'",
        "uv run --from foo rm -rf /tmp/x",
        "uv tool run --from foo rm -rf /tmp/x",
        "uvx --from foo rm -rf /tmp/x",
        "poetry run python -c 'print(1)'",
        "pipenv run rm -rf /tmp/x",
        "pdm run rm -rf /tmp/x",
        "hatch run rm -rf /tmp/x",
        "nohup rm -rf /tmp/x",
        "nice -n 5 rm -rf /tmp/x",
        "timeout -- 5 rm -rf /tmp/x",
        "env FOO=1 rm -rf /tmp/x",
        'env -S "rm -rf /tmp/x"',
        'env --split-string="rm -rf /tmp/x"',
        "node -e 'console.log(1)'",
        "node -e'console.log(1)'",
        "node --eval='console.log(1)'",
        "perl -e'print 1'",
        "ruby -e'puts 1'",
        "php -r'echo 1'",
        "bash -lc 'echo hi'",
        "find . -delete",
        "find . -exec echo {} +",
    ]
    for cmd in blocked_cmds:
        res = terminal.execute_command(cmd)
        assert res["status"] == "forbidden", f"Expected '{cmd}' to be forbidden, got {res}"

    # Verify _validate_command_safety also blocks php -r with a trailing semicolon.
    assert terminal._validate_command_safety(["php", "-recho 1;"]) is not None


def test_validate_command_safety_enforces_allowlist_on_wrapped_commands(monkeypatch) -> None:
    monkeypatch.setattr(config, "DEV_SHELL_ALLOWED_COMMANDS", {"git", "uv", "pytest", "ruff"})

    assert terminal._validate_command_safety(["uv", "run", "pytest", "tests/unit"]) is None
    assert terminal._validate_command_safety(["uv", "run", "ruff", "check", "."]) is None

    for disallowed in (
        ["curl", "http://example.com"],
        ["uv", "run", "curl", "http://example.com"],
        ["uv", "run", "cat", ".env"],
        ["uv", "run", "--from", "pkg", "curl", "http://example.com"],
    ):
        err = terminal._validate_command_safety(disallowed)
        assert err is not None, f"Expected {disallowed} to be rejected by allowlist"
        assert "not in the allowed commands list" in err


def test_validate_command_safety_allows_safe_commands(monkeypatch) -> None:
    monkeypatch.setattr(config, "DEV_SHELL_ALLOWED_COMMANDS", set())
    for safe_cmd in (
        ["uv", "run", "pytest", "tests/unit"],
        ["python3", "-m", "pytest"],
        ["python3", "-Wonce", "-m", "pytest"],
        ["node", "-r", "dotenv/config", "app.js"],
        ["php", "-f", "index.php"],
        ["env", "-uSECRET", "echo", "ok"],
        ["find", ".", "-name", "*.py"],
    ):
        assert terminal._validate_command_safety(safe_cmd) is None, f"Should allow {safe_cmd}"


def test_sanitized_env_strips_virtualenv_and_sensitive_vars(monkeypatch) -> None:
    monkeypatch.setenv("VIRTUAL_ENV", "/some/env/.venv")
    monkeypatch.setenv("UV_PROJECT_ENVIRONMENT", "/some/env/.venv")
    monkeypatch.setenv("VIRTUAL_ENV_PROMPT", "(env)")
    monkeypatch.setenv("PYTHONPATH", "/some/env")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-123")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp-test-456")
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@localhost/db")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "aws-secret")
    monkeypatch.setenv("PWD", "/workspace/project")

    env = terminal._sanitized_env()
    for stripped in (
        "VIRTUAL_ENV",
        "UV_PROJECT_ENVIRONMENT",
        "VIRTUAL_ENV_PROMPT",
        "PYTHONPATH",
        "OPENAI_API_KEY",
        "GITHUB_TOKEN",
        "DATABASE_URL",
        "AWS_SECRET_ACCESS_KEY",
    ):
        assert stripped not in env

    assert "PATH" in env
    assert env.get("PWD") == "/workspace/project"


def test_execute_command_runs_echo(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(tmp_path)])
    res = terminal.execute_command("echo hello-mcp")
    assert res["status"] == "ok"
    assert res["returncode"] == 0
    assert res["cwd"] == str(tmp_path.resolve())
    assert "hello-mcp" in res["stdout"]

    # Negative timeout clamps cleanly to >= 1s instead of failing.
    res_neg = terminal.execute_command("echo ok", timeout=-5)
    assert res_neg["status"] == "ok"
    assert "ok" in res_neg["stdout"]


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
