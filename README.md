# dev-tools-mcp

Standalone Model Context Protocol (MCP) server providing software engineering tools over `stdio` or `streamable-http`:

- **Filesystem:** `read_file_range`, `edit_file_content`, `write_new_file`, `list_project_tree`
- **Git:** `git_status`, `git_diff`, `git_log`, `git_add`, `git_commit`
- **Terminal:** `execute_command`, `run_tests`, `run_lint`
- **Dependencies:** `inspect_dependencies`
- **Observability:** `inspect_service_logs`, `check_services_health`
- **Hybrid Code Search:** `search_code`, `refresh_code_index` (FTS5 + `sqlite-vec` + FastEmbed / Ollama)

## Quick Start

```bash
# Run over stdio (default)
uvx --from git+https://github.com/david-evaristo/dev-tools-mcp.git@v0.1.0 dev-tools-mcp

# Run over streamable-http
uv run dev-tools-mcp --transport streamable-http --host 127.0.0.1 --port 8120
```

## Environment Variables

| Variable | Description | Default |
| :--- | :--- | :--- |
| `TARGET_PROJECT_ROOT` | Root directory of the target project | Current working directory |
| `ALLOWED_PROJECT_PATHS` | Comma-separated allowed directories for filesystem tools | `TARGET_PROJECT_ROOT,/tmp` |
| `CODE_INDEX_DB_PATH` | Path to SQLite code index database | `<TARGET_PROJECT_ROOT>/data/code-index/code.db` |
| `CODE_INDEX_MD_PATH` | Path to generated markdown code index summary | `<TARGET_PROJECT_ROOT>/docs/CODE_INDEX.md` |
| `CODE_INDEX_ROOT` | Root directory to index | `TARGET_PROJECT_ROOT` |
| `CODE_INDEX_EMBED_PROVIDER` | Embedding provider (`fastembed`, `ollama`, `none`) | `fastembed` |
| `CODE_INDEX_EMBED_MODEL` | Embedding model name | `BAAI/bge-small-en-v1.5` |
| `CODE_INDEX_EMBED_DIM` | Embedding vector dimension | `384` |
| `CODE_INDEX_AUTO_INCREMENTAL` | Auto-refresh stale files before searching | `true` |
| `DEV_SHELL_TIMEOUT` | Command timeout in seconds | `120` |
| `DEV_SHELL_MAX_OUTPUT_CHARS` | Max captured output characters | `20000` |
| `DEV_SHELL_ALLOWED_COMMANDS` | Optional comma-separated command allowlist | Empty (all non-blocked commands) |
| `DEV_MAX_FILE_READ_LINES` | Default max lines per `read_file_range` call | `300` |
| `DEV_TRUNCATION_CHARS` | Max output characters for read/diff tools | `8000` |
| `AGORAVAI_LOG_DIR` | Directory containing service `.log` files | `<TARGET_PROJECT_ROOT>/logs` |
