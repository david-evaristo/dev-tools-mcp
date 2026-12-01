<div align="center">

# 🛠️ Dev Tools Model Context Protocol (MCP) Server

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg?logo=python&logoColor=white)](https://www.python.org/)
[![MCP SDK](https://img.shields.io/badge/MCP_SDK-2.3+-00ADD8.svg)](https://modelcontextprotocol.io/)
[![sqlite-vec](https://img.shields.io/badge/sqlite--vec-0.1.9+-green.svg)](https://github.com/asg017/sqlite-vec)
[![FastEmbed](https://img.shields.io/badge/FastEmbed-ONNX-orange.svg)](https://github.com/qdrant/fastembed)
[![Code style: ruff](https://img.shields.io/badge/code%20style-ruff-000000.svg)](https://github.com/astral-sh/ruff)
[![GitHub release](https://img.shields.io/github/v/tag/david-evaristo/dev-tools-mcp?color=purple&label=version)](https://github.com/david-evaristo/dev-tools-mcp/tags)

**A standalone, production-ready MCP server providing sandboxed filesystem, Git, terminal, dependency, observability, and hybrid code search tools.**

[Features](#-key-features) • [Architecture](#-architecture) • [Quickstart](#-quickstart) • [Tools](#-tools-17) • [Security](#-security--isolation) • [Configuration](#-configuration) • [Development](#-development--testing)

</div>

---

## ⚡ Overview

The **Dev Tools MCP Server** (`dev-tools-mcp`) exposes 17 software engineering tools over the [Model Context Protocol (MCP)](https://modelcontextprotocol.io/), allowing AI coding agents (such as **Google ADK**, **Claude Code**, **Claude Desktop**, and **Cursor**) to inspect, search, edit, test, and commit code in a target repository without coupling heavy dependencies (`sqlite-vec`, `fastembed`, `onnxruntime`) into the agent runtime.

---

## ✨ Key Features

- 🔍 **Hybrid Code Search (FTS5 + Vector RRF)**: Combines SQLite FTS5 BM25 lexical/symbol search with `sqlite-vec` cosine similarity and Reciprocal Rank Fusion (RRF), backed by local CPU **FastEmbed (ONNX)** or **Ollama** embeddings and incremental SHA-256 + B-tree caching.
- 📁 **Token-Efficient Filesystem Tools**: Partial line-range reading (`read_file_range`), surgical search-and-replace editing (`edit_file_content`) with line-number prefix protection, safe file creation (`write_new_file`), and filtered tree listing (`list_project_tree`).
- 🌿 **Safe Git Operations**: `git_status`, `git_diff`, `git_log`, `git_add`, and `git_commit` executed with `shell=False` in `TARGET_PROJECT_ROOT`.
- 💻 **Sandboxed Terminal Execution**: Runs `execute_command`, `run_tests`, and `run_lint` with `shell=False`, stripped parent virtualenv variables, blocked shell chaining operators, and configurable command allowlists.
- 🩺 **Runtime Observability & Dependencies**: Inspects `pyproject.toml` dependencies (`inspect_dependencies`), parses service `.log` error blocks (`inspect_service_logs`), and probes `/health` / A2A agent cards (`check_services_health`).
- 🌐 **Dual Transport**: Runs via `stdio` (`uvx`, default) or `streamable-http` (`--transport streamable-http --host 127.0.0.1 --port 8120`) with all logging routed strictly to `stderr`.

---

## 🏗 Architecture

```mermaid
flowchart LR
    subgraph Clients ["MCP Clients"]
        ADK["Google ADK Agents"]
        CC["Claude Code / Desktop"]
        CR["Cursor / IDEs"]
    end

    subgraph Server ["dev-tools-mcp (MCPServer 2.3+)"]
        Transport["stdio (uvx) / streamable-http"]
        FS["Filesystem (4)"]
        Git["Git (5)"]
        Term["Terminal (3)"]
        Deps["Dependencies (1)"]
        Obs["Observability (2)"]
        Vec["Code Indexer (2)\nFTS5 + sqlite-vec + FastEmbed"]
        Transport --> FS & Git & Term & Deps & Obs & Vec
    end

    subgraph Target ["Target Workspace"]
        Repo["TARGET_PROJECT_ROOT"]
        DB["data/code-index/code.db"]
        Logs["data/logs/*.log"]
    end

    Clients <-->|JSON-RPC / MCP| Transport
    FS & Git & Term & Deps --> Repo
    Vec --> DB
    Obs --> Logs
```

---

## 🚀 Quickstart

### Prerequisites

- [uv / uvx](https://docs.astral.sh/uv/) installed on your machine (`curl -LsSf https://astral.sh/uv/install.sh | sh`)
- Python `>=3.11,<3.14` (automatically managed by `uvx`)

### Configuration by Client

<details open>
<summary><b>Claude Desktop</b></summary>

Edit your `claude_desktop_config.json`:
- **macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows**: `%APPDATA%\Claude\claude_desktop_config.json`
- **Linux**: `~/.config/Claude/claude_desktop_config.json`

```json
{
  "mcpServers": {
    "dev-tools": {
      "command": "uvx",
      "args": [
        "--from", "git+https://github.com/david-evaristo/dev-tools-mcp.git@v0.1.0",
        "dev-tools-mcp"
      ],
      "env": {
        "TARGET_PROJECT_ROOT": "/path/to/your/project",
        "ALLOWED_PROJECT_PATHS": "/path/to/your/project,/tmp",
        "CODE_INDEX_EMBED_PROVIDER": "fastembed"
      }
    }
  }
}
```

</details>

<details>
<summary><b>Claude Code (CLI)</b></summary>

```bash
claude mcp add dev-tools -s user \
  --env TARGET_PROJECT_ROOT=/path/to/your/project \
  --env ALLOWED_PROJECT_PATHS=/path/to/your/project,/tmp \
  -- uvx --from git+https://github.com/david-evaristo/dev-tools-mcp.git@v0.1.0 dev-tools-mcp
```

</details>

<details>
<summary><b>Cursor & Other MCP Clients</b></summary>

In Cursor Settings > Features > MCP Servers:
- **Name**: `dev-tools`
- **Type**: `command`
- **Command**: `uvx --from git+https://github.com/david-evaristo/dev-tools-mcp.git@v0.1.0 dev-tools-mcp`
- Configure `TARGET_PROJECT_ROOT` and `ALLOWED_PROJECT_PATHS` in the environment settings.

</details>

<details>
<summary><b>Running via Streamable HTTP Mode</b></summary>

Start the server independently over Streamable HTTP:

```bash
TARGET_PROJECT_ROOT=/path/to/your/project \
uv run dev-tools-mcp --transport streamable-http --host 127.0.0.1 --port 8120
```

</details>

---

## 🛠️ Tools (17)

| Domain | Tool | Parameters | Description |
|---|---|---|---|
| **Filesystem** | `read_file_range` | `path, start_line=1, end_line=None` | Reads a specific line range with `N \| ` prefixes for token efficiency. |
| | `edit_file_content` | `path, target, replacement` | Surgically replaces exact text; rejects accidental `N \| ` line-number prefixes. |
| | `write_new_file` | `path, content, overwrite=False` | Creates a new file or overwrites when `overwrite=True`. |
| | `list_project_tree` | `subpath=".", max_depth=2` | Lists directory structure ignoring `.git`, `.venv`, `node_modules`, etc. |
| **Git** | `git_status` | — | Runs `git status -sb` in `TARGET_PROJECT_ROOT`. |
| | `git_diff` | `cached=False, file_path=None` | Shows unstaged or staged diffs with configurable truncation. |
| | `git_log` | `limit=5` | Returns recent commit history (`--oneline`). |
| | `git_add` | `paths=None, all_changes=False` | Stages specific paths or all changes safely. |
| | `git_commit` | `message, stage_all=False` | Creates a commit after validating staged changes. |
| **Terminal** | `execute_command` | `command, timeout=None` | Runs a single command (`shell=False`) with env sanitization and safety checks. |
| | `run_tests` | `test_target="tests", extra_args=""` | Runs `uv run pytest` and returns structured stdout/stderr diagnostics. |
| | `run_lint` | `target=".", fix=False` | Runs `uv run ruff check` with optional `--fix`. |
| **Dependencies** | `inspect_dependencies` | — | Parses `pyproject.toml` core, optional, and dependency-group packages. |
| **Observability** | `inspect_service_logs` | `service="", lines=150, errors_only=True` | Lists `.log` files or extracts error/warning blocks with context. |
| | `check_services_health` | `services=None` | Probes `/health` (with A2A `agent-card.json` fallback) on configured services. |
| **Code Search** | `search_code` | `query, limit=5, mode="hybrid", path_prefix=None` | Hybrid FTS5 BM25 + `sqlite-vec` RRF search (`hybrid`, `lexical`, `semantic`). |
| | `refresh_code_index` | `lexical_only=True, background=True, force_reindex=False` | Incrementally updates `code.db` and `CODE_INDEX.md` using SHA-256 hashes. |

---

## 🔒 Security & Isolation

> [!IMPORTANT]
> All filesystem and execution tools enforce strict workspace boundaries and avoid shell interpolation.

1. **Path Sandboxing**: `_validate_path()` resolves symlinks and rejects any path outside `ALLOWED_PROJECT_PATHS`.
2. **No Shell Injection**: `execute_command` and Git tools always run with `shell=False` and reject chaining/redirection operators (`&&`, `||`, `;`, `|`, `>`, `<`, newlines).
3. **Blocked Dangerous Commands**: Explicitly blocks destructive binaries (`rm`, `shutdown`, `reboot`, `mkfs`, `dd`, `format`, `sudo`) and inline interpreter execution (`-c` / `--command`).
4. **Virtualenv Isolation**: Strips `VIRTUAL_ENV`, `UV_PROJECT_ENVIRONMENT`, `VIRTUAL_ENV_PROMPT`, and `PYTHONPATH` before spawning target-project commands.
5. **Clean `stdio` Transport**: Logging is configured exclusively to `sys.stderr` so JSON-RPC frames on `stdout` are never corrupted.

---

## ⚙️ Configuration

| Category | Variable | Default | Description |
|---|---|---|---|
| **Workspace** | `TARGET_PROJECT_ROOT` | Current working directory | Root directory for Git, terminal, and relative paths |
| | `ALLOWED_PROJECT_PATHS` | `TARGET_PROJECT_ROOT,/tmp` | Comma-separated allowed roots for filesystem tools |
| **Code Index** | `CODE_INDEX_DB_PATH` | `<TARGET_PROJECT_ROOT>/data/code-index/code.db` | SQLite FTS5 + `sqlite-vec` database path |
| | `CODE_INDEX_MD_PATH` | `<TARGET_PROJECT_ROOT>/docs/CODE_INDEX.md` | Generated Markdown index summary path |
| | `CODE_INDEX_ROOT` | `TARGET_PROJECT_ROOT` | Root directory scanned during indexing |
| | `CODE_INDEX_EMBED_PROVIDER` | `fastembed` | Embedding backend: `fastembed`, `ollama`, or `none` |
| | `CODE_INDEX_EMBED_MODEL` | `BAAI/bge-small-en-v1.5` | Embedding model identifier |
| | `CODE_INDEX_EMBED_DIM` | `384` | Vector dimension (`384` for `bge-small`, `768` for `nomic-embed-text`) |
| | `CODE_INDEX_AUTO_INCREMENTAL` | `true` | Enables automatic incremental refresh hints |
| **Terminal** | `DEV_SHELL_TIMEOUT` | `120` | Default command timeout in seconds (capped at `300`) |
| | `DEV_SHELL_MAX_OUTPUT_CHARS` | `20000` | Maximum captured `stdout`/`stderr` characters |
| | `DEV_SHELL_ALLOWED_COMMANDS` | *(empty)* | Optional comma-separated executable allowlist |
| **Filesystem** | `DEV_MAX_FILE_READ_LINES` | `300` | Maximum lines returned per `read_file_range` call |
| | `DEV_TRUNCATION_CHARS` | `8000` | Maximum characters returned by `git_diff` |
| **Observability** | `AGORAVAI_LOG_DIR` | `<TARGET_PROJECT_ROOT>/data/logs` | Directory containing service `.log` files |
| **Transport** | `DEV_MCP_TRANSPORT` | `stdio` | `stdio` or `streamable-http` |
| | `DEV_MCP_HOST` / `DEV_MCP_PORT` | `127.0.0.1` / `8120` | Host and port for `streamable-http` mode |

---

## 💻 Development & Testing

### Local Setup

```bash
git clone https://github.com/david-evaristo/dev-tools-mcp.git
cd dev-tools-mcp
uv sync
```

### Running Tests & Quality Checks

```bash
# Run unit tests
uv run pytest

# Run linter
uv run ruff check .

# Smoke-test isolated uvx execution
uvx --from . dev-tools-mcp --help
```

### Releasing

```bash
git tag -a v0.1.0 -m "v0.1.0"
git push origin v0.1.0
```
