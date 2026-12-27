<div align="center">

<img src="https://raw.githubusercontent.com/david-evaristo/dev-tools-mcp/main/docs/assets/logo-96.png" alt="dev-tools-mcp logo" width="96" height="96" />

# Dev Tools MCP Server

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg?logo=python&logoColor=white)](https://www.python.org/)
[![MCP SDK](https://img.shields.io/badge/MCP_SDK-2.3+-00ADD8.svg)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](https://opensource.org/licenses/MIT)
[![PyPI version](https://img.shields.io/pypi/v/dev-tools-mcp.svg?color=blue)](https://pypi.org/project/dev-tools-mcp/)
[![GitHub release](https://img.shields.io/github/v/release/david-evaristo/dev-tools-mcp?include_prereleases&color=orange)](https://github.com/david-evaristo/dev-tools-mcp/releases)
[![Code style: ruff](https://img.shields.io/badge/code%20style-ruff-000000.svg)](https://github.com/astral-sh/ruff)
[![M8ven Score](https://m8ven.ai/badge/mcp/david-evaristo/dev-tools-mcp)](https://m8ven.ai/mcp/david-evaristo/dev-tools-mcp?s=readme)

**A lightweight, sandboxed MCP server exposing 17 filesystem, live `ripgrep` search, Git, safe terminal, dependency, and observability tools.**

[Features](#-key-features) • [Architecture](#-architecture) • [Quickstart](#-quickstart) • [Tools](#-tools-17) • [Security](#-security-architecture) • [Configuration](#-configuration) • [Skill](#-official-agent-skill) • [Development](#-development--contributing) • [Privacy](PRIVACY.md) • [License](#-license)

</div>

---

## ⚡ Overview

The **Dev Tools MCP Server** (`dev-tools-mcp`) exposes 17 software engineering tools over the [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) for **Claude Desktop**, **Claude Code**, **Cursor**, **Google ADK**, and multi-agent HTTP workflows.

Unlike generic local wrappers, its value lies in **explicit isolation and safety boundaries**: strict `ALLOWED_PROJECT_PATHS` sandboxing, default blocking of `.env` and private key files, `shell=False` command execution with sensitive environment filtering and wrapper inspection, and full support for **shell-less clients** (like Claude Desktop) or shared **Streamable HTTP** deployments.

---

## ✨ Key Features

- 🔍 **Live Code Discovery (`grep_search` + `find_files`)**: Powered by `ripgrep` (`rg`, with pure-Python fallback) and `glob` directly over disk — zero indexing lag, multi-repo `path` support, and secret-file filtering enabled by default.
- 📁 **Token-Efficient Filesystem Tools**: Partial line-range reading (`read_file_range`), surgical search-and-replace editing (`edit_file_content`) with accidental `N | ` line-number prefix rejection, safe file creation (`write_new_file`), and filtered tree listing (`list_project_tree`).
- 🌿 **Safe Multi-Repo Git Operations**: `git_status`, `git_diff`, `git_log`, `git_add`, and `git_commit` run with `shell=False`, accept optional `repo_path`, and always return the resolved `cwd`.
- 💻 **Sandboxed Terminal Execution**: Runs `execute_command`, `run_tests`, and `run_lint` with `shell=False`, virtualenv and credential env stripping, wrapper unwrapping (`env`, `nohup`, `nice`, `timeout`, `uv/poetry/pipenv/pdm/hatch run`), optional `cwd`, and `DEV_SHELL_ALLOWED_COMMANDS` allowlisting.
- 🩺 **Dependencies & Runtime Observability**: Parses `pyproject.toml` across repositories (`inspect_dependencies(repo_path=...)`), inspects `.log` files safely inside `ALLOWED_PROJECT_PATHS` (`inspect_service_logs`), and probes configured `http`/`https` endpoints (`check_services_health`).
- 🌐 **Dual Transport & Health Route**: Runs via `stdio` (`uvx dev-tools-mcp`, default) or `streamable-http` (`127.0.0.1:8120`) with a built-in `GET /health` endpoint and logging routed strictly to `stderr`.

---

## 🏗 Architecture

```mermaid
flowchart LR
    subgraph Clients ["MCP Clients"]
        CD["Claude Desktop"]
        CC["Claude Code / Cursor"]
        ADK["ADK / Remote HTTP Agents"]
    end

    subgraph Server ["dev-tools-mcp (MCPServer 2.3+)"]
        Transport["stdio (uvx) / streamable-http (+ /health)"]
        FS["Filesystem (4)"]
        Search["Live Search (2)\nripgrep + glob"]
        Git["Git (5)"]
        Term["Terminal (3)"]
        Deps["Dependencies (1)"]
        Obs["Observability (2)"]
        Transport --> FS & Search & Git & Term & Deps & Obs
    end

    subgraph Target ["Sandboxed Workspaces"]
        Repo["ALLOWED_PROJECT_PATHS"]
        Logs["DEV_LOG_DIR (*.log)"]
        Health["DEV_HEALTH_ENDPOINTS (http/https)"]
    end

    Clients <-->|JSON-RPC / MCP| Transport
    FS & Search & Git & Term & Deps --> Repo
    Obs --> Logs & Health
```

---

## 🚀 Quickstart

### Prerequisites

- [uv / uvx](https://docs.astral.sh/uv/) installed (`curl -LsSf https://astral.sh/uv/install.sh | sh`)
- Python `>=3.11,<3.14` (automatically provisioned by `uvx`)
- Optional: [ripgrep (`rg`)](https://github.com/BurntSushi/ripgrep) on `PATH` for ultra-fast `grep_search` (falls back automatically to pure Python)

### Configuration by Client

<details open>
<summary><b>Claude Desktop</b></summary>

Edit `claude_desktop_config.json`:
- **macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows**: `%APPDATA%\Claude\claude_desktop_config.json`
- **Linux**: `~/.config/Claude/claude_desktop_config.json`

```json
{
  "mcpServers": {
    "dev-tools-mcp": {
      "command": "uvx",
      "args": ["dev-tools-mcp"],
      "env": {
        "TARGET_PROJECT_ROOT": "/path/to/your/project",
        "ALLOWED_PROJECT_PATHS": "/path/to/your/project"
      }
    }
  }
}
```

</details>

<details>
<summary><b>Claude Code (CLI)</b></summary>

```bash
claude mcp add dev-tools-mcp -s user \
  --env TARGET_PROJECT_ROOT=/path/to/your/project \
  --env ALLOWED_PROJECT_PATHS=/path/to/your/project \
  -- uvx dev-tools-mcp
```

</details>

<details>
<summary><b>Cursor & Other MCP Clients</b></summary>

In Cursor Settings > Features > MCP Servers:
- **Name**: `dev-tools-mcp`
- **Type**: `command`
- **Command**: `uvx dev-tools-mcp`
- Set `TARGET_PROJECT_ROOT` and `ALLOWED_PROJECT_PATHS` in the server environment.

</details>

<details>
<summary><b>Streamable HTTP Mode (+ `/health`)</b></summary>

Run as a shared local HTTP server:

```bash
TARGET_PROJECT_ROOT=/path/to/your/project \
ALLOWED_PROJECT_PATHS=/path/to/your/project \
uvx dev-tools-mcp --transport streamable-http --host 127.0.0.1 --port 8120
```

Verify readiness:

```bash
curl http://127.0.0.1:8120/health
```

</details>

---

## 🛠️ Tools (17)

| Domain | Tool | Parameters | Description |
|---|---|---|---|
| **Filesystem** | `read_file_range` | `path, start_line=1, end_line=None` | Reads a line range with `N \| ` prefixes for token efficiency. |
| | `edit_file_content` | `path, target, replacement` | Surgically replaces exact text; rejects accidental `N \| ` prefixes. |
| | `write_new_file` | `path, content, overwrite=False` | Creates a file or overwrites when `overwrite=True`. |
| | `list_project_tree` | `subpath=".", max_depth=2` | Lists directory structure ignoring `.git`, `.venv`, `node_modules`, etc. |
| **Live Search** | `grep_search` | `query, path=None, glob=None, is_regex=False, case_sensitive=False, max_results=50, context_lines=0` | Live literal/regex search via `ripgrep` (with Python fallback). |
| | `find_files` | `pattern="*", path=None, max_results=100, include_hidden=False` | Glob file search skipping caches and secret files by default. |
| **Git** | `git_status` | `repo_path=None` | Runs `git status -sb` in `repo_path` or `TARGET_PROJECT_ROOT`. |
| | `git_diff` | `cached=False, file_path=None, repo_path=None` | Shows unstaged or staged diffs with truncation limits. |
| | `git_log` | `limit=5, repo_path=None` | Returns recent commit history (`--oneline`). |
| | `git_add` | `paths=None, all_changes=False, repo_path=None` | Stages specific paths or all changes safely. |
| | `git_commit` | `message, stage_all=False, repo_path=None` | Creates a commit after validating staged changes. |
| **Terminal** | `execute_command` | `command, timeout=None, cwd=None` | Executes a single command (`shell=False`) with env sanitization and safety checks. |
| | `run_tests` | `test_target="tests", extra_args="", cwd=None` | Runs `uv run pytest` and returns structured diagnostics. |
| | `run_lint` | `target=".", fix=False, cwd=None` | Runs `uv run ruff check` with optional `--fix`. |
| **Dependencies** | `inspect_dependencies` | `repo_path=None` | Parses `pyproject.toml` core, optional, and dependency-group packages in `repo_path` or `TARGET_PROJECT_ROOT`. |
| **Observability** | `inspect_service_logs` | `service="", lines=150, errors_only=True` | Lists `.log` files or extracts error/warning blocks inside `DEV_LOG_DIR`. |
| | `check_services_health` | `services=None` | Probes `/health` (with agent-card fallback) on `http`/`https` endpoints in `DEV_HEALTH_ENDPOINTS`. |

---

## 🔒 Security Architecture

> [!IMPORTANT]
> All filesystem, search, dependency, log, Git, and terminal tools enforce strict workspace boundaries and avoid shell interpolation.

1. **Path Sandboxing & Symlink Resolution**: `_validate_path()`, `_check_allowed_roots()`, and `resolve_allowed_dir()` resolve symlinks and deny access outside `ALLOWED_PROJECT_PATHS` without exposing allowed root paths in error messages.
2. **Default Secret File Blocking**: `.env`, `.env.*`, key/certificate files (`.pem`, `.key`, `.p12`, `.pfx`, `.jks`, `.keystore`), and credential files (`id_rsa`, `id_dsa`, `id_ecdsa`, `id_ed25519`, `.netrc`, `.npmrc`, `.pypirc`) are blocked across filesystem and search tools by default (preserving `.env.example`, `.env.sample`, and `.env.template`). Set `DEV_ALLOW_SECRET_FILES=true` only when explicitly required.
3. **No Shell Injection & Wrapper Inspection**: `execute_command` and Git tools always use `shell=False` and reject chaining/redirection operators (`&&`, `||`, `;`, `|`, `>`, `<`, newlines). Common wrappers (`env`, `nohup`, `nice`, `timeout`, `uv/poetry/pipenv/pdm/hatch run`) are unwrapped to block dangerous binaries, inline code execution flags, and destructive `find` flags.
4. **Environment Sanitization**: Strips parent virtualenv variables (`VIRTUAL_ENV`, `UV_PROJECT_ENVIRONMENT`, `VIRTUAL_ENV_PROMPT`, `PYTHONPATH`) and credential-like variables (`*_API_KEY`, `*_TOKEN`, `*_SECRET`, `*_PASSWORD`, `DATABASE_URL`, etc.) before spawning subprocesses.
5. **Safe Observability Probes**: `DEV_LOG_DIR` must reside inside `ALLOWED_PROJECT_PATHS` with `is_relative_to()` checks against symlink escapes. `_probe_url()` uses `http.client` directly, restricts schemes strictly to `http` and `https`, and caps response reads at `65536` bytes.
6. **Clean `stdio` Transport**: Logging is routed exclusively to `sys.stderr` so JSON-RPC frames on `stdout` remain valid.

> [!TIP]
> In strict or multi-tenant environments, configure `DEV_SHELL_ALLOWED_COMMANDS` (e.g., `git,uv,pytest,ruff`) as your primary execution allowlist. Keep the server bound to `127.0.0.1` when running Streamable HTTP mode.

---

## ⚙️ Configuration

| Category | Variable | Default | Description |
|---|---|---|---|
| **Startup** | `DEV_MCP_ENV_FILE` | `<repo>/.env` (source checkout) | Custom `.env` file path loaded at startup; under `uvx`/wheel installs, pass env vars in client config or set `DEV_MCP_ENV_FILE` |
| **Workspace** | `TARGET_PROJECT_ROOT` | Current working directory | Default root for Git, terminal, dependencies, and relative paths |
| | `ALLOWED_PROJECT_PATHS` | `TARGET_PROJECT_ROOT,/tmp` | Comma-separated sandbox roots for all workspace tools |
| **Terminal** | `DEV_SHELL_TIMEOUT` | `120` | Default command timeout in seconds (capped at `300`) |
| | `DEV_SHELL_MAX_OUTPUT_CHARS` | `20000` | Maximum captured characters per `stdout`/`stderr` stream |
| | `DEV_SHELL_ALLOWED_COMMANDS` | *(empty)* | Optional comma-separated executable allowlist (recommended primary defense) |
| **Filesystem** | `DEV_MAX_FILE_READ_LINES` | `300` | Maximum lines returned per `read_file_range` call |
| | `DEV_TRUNCATION_CHARS` | `8000` | Maximum characters returned by `git_diff` |
| | `DEV_ALLOW_SECRET_FILES` | `false` | Opt-in flag to allow reading/searching `.env` and key files |
| **Observability** | `DEV_LOG_DIR` | `<TARGET_PROJECT_ROOT>/data/logs` | Directory containing `*.log` files (must be inside `ALLOWED_PROJECT_PATHS`) |
| | `DEV_HEALTH_ENDPOINTS` | *(empty)* | Comma-separated `name=url` pairs or JSON dict of `http`/`https` endpoints |
| **Transport** | `DEV_MCP_TRANSPORT` | `stdio` | Transport protocol: `stdio` or `streamable-http` |
| | `DEV_MCP_HOST` | `127.0.0.1` | Bind host for `streamable-http` mode |
| | `DEV_MCP_PORT` | `8120` | Bind port for `streamable-http` mode |
| | `DEV_MCP_LOG_LEVEL` | `INFO` | Logging level routed to `stderr` (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |

---

## 🧩 Official Agent Skill

A dedicated companion Agent Skill (`dev-tools-mcp`, following the `agentskills.io` format) provides pre-flight workspace validation scripts, client config generators, live-discovery protocols, multi-repo Git/terminal workflows, and sandbox troubleshooting playbooks.

- **Marketplace:** [Dev Tools MCP on Agensi.io](https://agensi.io/skills/dev-tools-mcp-sandboxed-code-search-git-safe-exec)

---

## 💻 Development & Contributing

### Local Setup

```bash
git clone https://github.com/david-evaristo/dev-tools-mcp.git
cd dev-tools-mcp
uv sync --extra dev
```

### Tests, Quality Checks & Packaging

```bash
# Unit tests with coverage (offline)
uv run pytest --cov=dev_tools_mcp -v

# Lint, strict type checking, and security scan
uv run ruff check .
uv run mypy src
uv run bandit -r src

# Build wheel and sdist (hatchling allowlist)
uv build

# Smoke-test isolated uvx execution
uvx --from . dev-tools-mcp --help
```

### Releasing (SemVer + PyPI OIDC)

Releases are published automatically to PyPI via GitHub Actions Trusted Publishing (`.github/workflows/publish.yml`) when a GitHub Release is published:

```bash
git tag -a v0.4.0 -m "v0.4.0"
git push origin v0.4.0
```

---

## 📄 License

This project is licensed under the [MIT License](LICENSE). See [PRIVACY.md](PRIVACY.md) for local-first data handling and zero-telemetry details.
