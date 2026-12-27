# Privacy Policy — `dev-tools-mcp`

**Effective Date:** 2026-12-27

## Local-First Execution

`dev-tools-mcp` is an open-source, local-first Model Context Protocol (MCP) server that runs directly on your machine (via `stdio` or a locally bound `streamable-http` server). It collects **zero telemetry, analytics, crash reports, or usage data**, and never transmits your source code, files, logs, or credentials to the maintainer or any third party.

## Data Scope & Sandbox Boundaries

- **Workspace access:** Filesystem, live search, Git, dependency inspection, and log inspection tools are strictly restricted to the directories configured in `ALLOWED_PROJECT_PATHS` (defaulting to `TARGET_PROJECT_ROOT`).
- **Secret protection:** `.env`, `.env.*`, key/certificate files, and common credential files are blocked by default across filesystem and search tools (preserving `.env.example`, `.env.sample`, and `.env.template`). Access requires explicit opt-in via `DEV_ALLOW_SECRET_FILES=true`.
- **Subprocess isolation:** Commands executed through `execute_command` run with `shell=False` and strip parent virtualenv and sensitive credential-like environment variables before spawning child processes.
- **No persistent storage:** `dev-tools-mcp` does not maintain a database, vector index, or background cache of your workspace contents.

## Network Activity

`dev-tools-mcp` makes **no outbound network requests** on its own. Outbound traffic occurs only in two user-controlled cases:

1. Calling `check_services_health`, which sends `GET` probes strictly over `http`/`https` to endpoints explicitly configured in `DEV_HEALTH_ENDPOINTS`.
2. Calling `execute_command` with a user-initiated command that performs network activity.

Remember that any content returned by MCP tools is handed back to the MCP client you chose (e.g., Claude Desktop, Claude Code, Cursor, or another LLM host) and is governed by that client's privacy policy.

## Contact

For privacy or security questions, please open an issue at:
https://github.com/david-evaristo/dev-tools-mcp/issues
