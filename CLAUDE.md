# CLAUDE.md

This file provides guidance to AI coding assistants (Claude Code, Cursor, Antigravity) when working in this repository.

## Commands

```bash
# Install runtime + dev dependencies
uv sync --extra dev

# Run server (stdio — default for Claude Desktop, Claude Code, Cursor)
uv run dev-tools-mcp

# Run server (Streamable HTTP with /health endpoint)
uv run dev-tools-mcp --transport streamable-http --host 127.0.0.1 --port 8120

# Smoke-test isolated uvx execution
uvx --from . dev-tools-mcp --help

# Unit tests with coverage (offline, no external services required)
uv run pytest --cov=dev_tools_mcp -v

# Single test file
uv run pytest tests/unit/test_terminal.py

# Lint, strict type check, and security scan
uv run ruff check .
uv run mypy src
uv run bandit -r src

# Build wheel and sdist (uses hatchling sdist allowlist) and verify artifacts
uv build
uvx twine check dist/*
uvx --from dist/*.whl dev-tools-mcp --help
```

## Architecture

### Entry points

| File | Purpose |
|---|---|
| `src/dev_tools_mcp/__init__.py` | Dynamic `__version__` via `importlib.metadata.version("dev-tools-mcp")` |
| `src/dev_tools_mcp/server.py` | `create_server()` (`MCPServer` 2.3+ with `/health` route) and `main()` CLI (`stdio` / `streamable-http`) |
| `src/dev_tools_mcp/config.py` | Environment-driven configuration (`DEV_MCP_ENV_FILE`, roots, limits, `allow_secret_files()`) |

### Tool domains (`src/dev_tools_mcp/tools/`)

| Module | Tools (17 total) | Notes |
|---|---|---|
| `filesystem.py` | `read_file_range`, `edit_file_content`, `write_new_file`, `list_project_tree` | Enforces `ALLOWED_PROJECT_PATHS`, blocks secret files by default, rejects accidental `N \| ` prefixes in edits |
| `search.py` | `grep_search`, `find_files` | Live `ripgrep` (`rg`) with pure-Python fallback; skips secret files unless `DEV_ALLOW_SECRET_FILES=true` |
| `git.py` | `git_status`, `git_diff`, `git_log`, `git_add`, `git_commit` | `shell=False`, supports `repo_path`, returns `cwd` |
| `terminal.py` | `execute_command`, `run_tests`, `run_lint` | `shell=False`, strips parent venv + sensitive env vars, unwraps common wrappers, supports `cwd` |
| `dependencies.py` | `inspect_dependencies` | Parses `pyproject.toml` via `tomllib`, supports `repo_path`, returns `cwd` |
| `observability.py` | `inspect_service_logs`, `check_services_health` | Sandbox/symlink checks on `DEV_LOG_DIR`; `http`/`https`-only `http.client` probes on `DEV_HEALTH_ENDPOINTS` |

### Security model

- **Path sandboxing:** `_validate_path()`, `_check_allowed_roots()`, and `resolve_allowed_dir()` resolve symlinks and deny paths outside `ALLOWED_PROJECT_PATHS` without leaking allowed root paths in error messages.
- **Secret file protection:** `.env`, `.env.*`, key/certificate suffixes (`.pem`, `.key`, `.p12`, `.pfx`, `.jks`, `.keystore`), and credential files (`id_rsa`, `id_ed25519`, `.netrc`, `.npmrc`, `.pypirc`) are blocked by default. `.env.example`, `.env.sample`, and `.env.template` remain accessible. Override explicitly with `DEV_ALLOW_SECRET_FILES=true`.
- **Subprocess isolation:** `execute_command` uses `shell=False`, rejects chaining operators (`&&`, `||`, `;`, `|`, `>`, `<`, newlines), strips virtualenv and credential env vars (`_SENSITIVE_ENV_RE`), inspects wrapped inner commands (`env`, `nohup`, `nice`, `timeout`, `uv/poetry/pipenv/pdm/hatch run`), blocks inline code execution flags, and honors `DEV_SHELL_ALLOWED_COMMANDS` as the primary allowlist.
- **Clean stdio transport:** Logging is routed strictly to `sys.stderr`.

### Testing

- All unit tests live under `tests/unit/` and run completely offline using `tmp_path` and `monkeypatch`.
- `tests/unit/test_server_registration.py` validates all 17 tools, `MCPServer` metadata (`website_url`, `icons`, `instructions`), and the HTTP `/health` endpoint.

### Key environment variables

| Variable | Default | Purpose |
|---|---|---|
| `DEV_MCP_ENV_FILE` | `<repo>/.env` (source checkout) | Custom `.env` file path loaded on startup; under `uvx`/wheel installs, pass env vars in client config or set `DEV_MCP_ENV_FILE` |
| `TARGET_PROJECT_ROOT` | Current working directory | Default root for Git, terminal, dependencies, and relative paths |
| `ALLOWED_PROJECT_PATHS` | `TARGET_PROJECT_ROOT,/tmp` | Comma-separated sandbox roots |
| `DEV_SHELL_TIMEOUT` | `120` | Default timeout (seconds, capped at `300`) |
| `DEV_SHELL_MAX_OUTPUT_CHARS` | `20000` | Max captured `stdout`/`stderr` chars |
| `DEV_SHELL_ALLOWED_COMMANDS` | *(empty)* | Optional comma-separated executable allowlist |
| `DEV_MAX_FILE_READ_LINES` | `300` | Max lines returned by `read_file_range` |
| `DEV_TRUNCATION_CHARS` | `8000` | Max characters returned by `git_diff` |
| `DEV_ALLOW_SECRET_FILES` | `false` | Opt-in to allow reading/searching `.env` and key files |
| `DEV_LOG_DIR` | `<TARGET_PROJECT_ROOT>/data/logs` | Directory containing `*.log` files (must be inside `ALLOWED_PROJECT_PATHS`) |
| `DEV_HEALTH_ENDPOINTS` | *(empty)* | Comma-separated `name=url` or JSON object of `http`/`https` endpoints |
| `DEV_MCP_TRANSPORT` | `stdio` | `stdio` or `streamable-http` |
| `DEV_MCP_HOST` | `127.0.0.1` | Bind host for `streamable-http` |
| `DEV_MCP_PORT` | `8120` | Bind port for `streamable-http` |
| `DEV_MCP_LOG_LEVEL` | `INFO` | Logging level routed to `stderr` |
