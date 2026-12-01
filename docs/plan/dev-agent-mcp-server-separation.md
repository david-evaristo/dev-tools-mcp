# Plano de Separação do `dev-agent` em Servidor MCP Independente (`dev-tools-mcp`)

- **Data:** 2026-11-30
- **Escopo:** `agoravai-agents/dev-agent` + novo repositório `dev-tools-mcp` (`/home/evaristo/projetos/MCP/dev-tools-mcp`) e extração do motor de indexação de `agoravai/agoravai_agent/services/code_indexer`
- **Referência arquitetural:** `agoravai-agents/music-agent` conectado ao `music-lyric-cutter-mcp`

---

## 1. Objetivo

Desacoplar completamente as ferramentas e a lógica de execução local do `dev-agent`, movendo-as para um servidor MCP independente em repositório próprio (`dev-tools-mcp`), de modo que o `dev-agent` passe a atuar como um **agente fino (thin agent)** responsável apenas por orquestração, prompts, especialistas, skills, governança (`DevAgentSupervisorPlugin`) e conexão MCP — seguindo exatamente o padrão já consolidado no `music-agent`.

### Benefícios esperados
1. **Isolamento de dependências:** remove `sqlite-vec` e `fastembed` do `dev-agent`, tornando o ambiente do agente muito mais leve e rápido para instalar/iniciar.
2. **Reutilização universal:** o `dev-tools-mcp` poderá ser conectado a outros agentes, IDEs ou CLIs compatíveis com MCP, não ficando preso ao `dev-agent` nem ao `agoravai`.
3. **Resiliência e observabilidade padronizadas:** adoção de `ObservedMcpToolset`, `McpPrewarmPlugin`, `McpHealthGuardPlugin` e endpoint `/health` com diagnóstico de subprocesso (semelhante ao `music-agent`).
4. **Fim do acoplamento por `sys.path`:** elimina o hack atual em `code_index_bridge.py` que injeta `/home/evaristo/projetos/agoravai` no `sys.path` em runtime.

---

## 2. Diagnóstico do Estado Atual

### 2.1. Inventário de ferramentas locais no `dev-agent` (17 tools)

| Domínio | Arquivo atual (`dev-agent/app/tools/`) | Ferramentas | Dependências / Particularidades |
| :--- | :--- | :--- | :--- |
| **Filesystem** | `filesystem_tools.py` | `read_file_range`, `edit_file_content`, `write_new_file`, `list_project_tree` | `_validate_path`, `ALLOWED_PROJECT_PATHS`, trava anti-prefixo `N \| ` |
| **Git** | `git_tools.py` | `git_status`, `git_diff`, `git_log`, `git_add`, `git_commit` | `subprocess.run(..., shell=False)` em `TARGET_PROJECT_ROOT` |
| **Terminal** | `terminal_tools.py` | `execute_command`, `run_tests`, `run_lint` | Sanitização `_STRIP_ENV_KEYS`, bloqueio de operadores e `-c`, `DEV_SHELL_ALLOWED_COMMANDS` |
| **Dependências** | `dependency_tools.py` | `inspect_dependencies` | Leitura de `pyproject.toml` via `tomllib` |
| **Observabilidade** | `observability_tools.py` | `inspect_service_logs`, `check_services_health` | `AGORAVAI_LOG_DIR`, URLs dos agentes satélites A2A |
| **Índice Vetorial** | `vector_tools.py` + `integrations/code_index_bridge.py` | `search_code`, `refresh_code_index` | **Acoplado ao `agoravai`** via `sys.path.insert` em `agoravai_agent.tools.code_index` + `sqlite-vec` + `fastembed`; recebe `ToolContext` do ADK |

### 2.2. Componentes que permanecem no `dev-agent`
- `app/agent.py` (`root_agent`, `App` ADK com `ResumabilityConfig` e `EventsCompactionConfig`)
- `app/prompts.py` (`DEV_AGENT_STATIC_INSTRUCTION`, `ROOT_AGENT_DESCRIPTION`)
- `app/agents/specialists.py` (6 especialistas via `AgentTool`: `code_analyst`, `code_developer`, `code_reviewer`, `debug_specialist`, `test_engineer`, `tech_planner`)
- `app/plugins/supervisor.py`, `app/permissions/policies.py`, `app/tokens/manager.py` (anti-loop, HITL, permissões em 4 níveis, cache LRU, métricas de tokens)
- `app/integrations/skills_loader.py` + `app/skills/*` (`SkillToolset` local)
- `app/integrations/mcp_registry.py` + `mcp_config.json` (continua carregando MCPs adicionais como `adk-docs`)
- `app/tools/planning_schemas.py` (schemas Pydantic de planejamento)

---

## 3. Arquitetura Alvo

```mermaid
flowchart LR
    subgraph DevAgent["dev-agent (Thin Agent ADK - Porta 8106)"]
        Root["root_agent (dev_agent)"]
        Spec["6 Especialistas (AgentTool)"]
        Sup["DevAgentSupervisorPlugin\n(Permissões / HITL / Anti-Loop / Cache)"]
        Guard["McpHealthGuardPlugin +\nMcpPrewarmPlugin"]
        Conn["ObservedMcpToolset\n(1 única sessão MCP)"]
        Filter["FilteredMcpToolset\n(wrapper leve por especialista)"]
        Docs["mcp_registry (adk-docs)"]

        Root --> Sup
        Root --> Guard
        Root --> Conn
        Root --> Docs
        Root --> Spec
        Spec --> Filter --> Conn
    end

    subgraph DevMCP["dev-tools-mcp (Repositório Separado)"]
        Server["MCPServer (mcp>=2.3.0)\nstdio (uvx) ou streamable-http"]
        TFS["Filesystem (4)"]
        TGit["Git (5)"]
        TTerm["Terminal (3)"]
        TDep["Dependencies (1)"]
        TObs["Observability (2)"]
        TVec["Code Index Engine (2)\nFTS5 + sqlite-vec + FastEmbed"]

        Server --> TFS & TGit & TTerm & TDep & TObs & TVec
    end

    Conn -- "Stdio via uvx\n(ou Streamable HTTP)" --> Server
```

---

## 4. Decisões Arquiteturais Chave

### 4.1. Transporte: `stdio` via `uvx` como padrão + suporte a `streamable-http`
- **Padrão (`stdio` via `uvx`):** espelha exatamente o `music-agent`:
  ```text
  uvx --from git+https://github.com/david-evaristo/dev-tools-mcp.git@v0.1.0 dev-tools-mcp
  ```
  Zero serviço extra para gerenciar em produção/local e versionamento imutável por tag Git.
- **Suporte opcional a `streamable-http`:** o entrypoint do `dev-tools-mcp` aceitará `--transport stdio|streamable-http --host 127.0.0.1 --port 8120`, permitindo subir como daemon local compartilhado entre múltiplos clientes (IDE, CLI, `dev-agent`) se desejado no futuro.

### 4.2. Conexão única compartilhada com os 6 especialistas (Evitar 7 subprocessos)
- Instanciar um `McpToolset` separado para o `root_agent` e para cada especialista em `specialists.py` abriria **7 subprocessos `uvx` simultâneos**, carregando o modelo ONNX do `fastembed` 7 vezes em RAM.
- **Solução:** criar **uma única instância** de `ObservedMcpToolset` em `app/mcp_dev.py` e um wrapper leve `FilteredMcpToolset(BaseToolset)` que delega `get_tools()` à mesma instância, filtrando apenas os nomes de ferramentas permitidos para cada especialista:
  - `code_analyst`: `["search_code", "read_file_range", "list_project_tree", "inspect_dependencies", "git_log"]`
  - `code_developer`: `["search_code", "read_file_range", "edit_file_content", "write_new_file", "git_diff", "refresh_code_index"]`
  - `code_reviewer`: `["git_diff", "run_lint", "read_file_range", "search_code"]`
  - `debug_specialist`: `["search_code", "read_file_range", "edit_file_content", "run_tests", "git_diff"]`
  - `test_engineer`: `["search_code", "read_file_range", "write_new_file", "edit_file_content", "run_tests"]`
  - `tech_planner`: `["search_code", "read_file_range", "list_project_tree", "inspect_dependencies", "write_new_file"]`

### 4.3. Desacoplamento completo do motor de índice vetorial
- Extrair o motor de indexação de `agoravai/agoravai_agent/services/`:
  - `code_index.py` (repositório SQLite FTS5 + `sqlite-vec` + busca híbrida RRF)
  - `code_indexer/chunker.py`, `collector.py`, `embedder.py`, `fastembed_client.py`, `ollama_client.py`, `markdown.py`
  - lógica de orquestração de `agoravai_agent/tools/code_index.py` (removendo o parâmetro `tool_context` do ADK).
- Mover esse motor para `dev_tools_mcp/code_indexer/` no novo repositório.
- O `dev-tools-mcp` passa a ler apenas as variáveis de ambiente (`CODE_INDEX_DB_PATH`, `CODE_INDEX_MD_PATH`, `CODE_INDEX_ROOT`, `CODE_INDEX_EMBED_PROVIDER`, `CODE_INDEX_EMBED_MODEL`, `CODE_INDEX_EMBED_DIM`), mantendo 100% de compatibilidade com o banco `data/code-index/code.db` já existente.

### 4.4. Preservação dos nomes das 17 tools e adaptação do `DevAgentSupervisorPlugin`
- Manter **exatamente os mesmos 17 nomes de tools** no `dev-tools-mcp` evita quebrar `prompts.py`, `specialists.py` e `permissions/policies.py`.
- Em `app/plugins/supervisor.py`, adicionar uma função auxiliar `_unwrap_mcp_result(result: Any) -> dict[str, Any]` para normalizar retornos de `McpTool` (que podem vir como `CallToolResult` / dict com `isError`, `structuredContent` ou `content[0].text` em JSON):
  - `_is_tool_error(result)` passa a detectar `isError=True` e `status in {"error", "timeout", "forbidden", "blocked"}` / `returncode != 0` dentro do payload desembrulhado.
  - `_extract_error_snippet(result)` extrai a mensagem real do payload desembrulhado.
  - O cache de leitura (`_CACHEABLE_READ_TOOLS`) e a invalidação em escrita (`_WRITE_TOOLS` + `execute_command`) continuam operando normalmente.

### 4.5. Guarda de saúde, pré-aquecimento e `/health`
- Espelhar `music-agent/app/plugins.py` no `dev-agent`:
  - `McpPrewarmPlugin`: aquece o `dev-tools-mcp` em background no primeiro turno (`before_run_callback`).
  - `McpHealthGuardPlugin`: verifica em `before_model_callback` se as ferramentas essenciais do `dev-tools-mcp` (ex.: `read_file_range`, `search_code`, `execute_command`) estão carregadas; se o subprocesso falhou, bloqueia a chamada ao modelo e retorna erro determinístico com `stderr_tail` (evita alucinação).
- Substituir `/health` em `dev-agent/app/fast_api_app.py` para retornar `{"status": "ok" | "degraded", "service": "dev-agent", "mcp": mcp_status.to_dict()}`.

### 4.6. Convenções de Código e Idioma no `dev-tools-mcp` (Boas Práticas MCP)
- **Todo o código-fonte do `dev-tools-mcp` deve ser escrito estritamente em inglês**, incluindo:
  - Nomes de arquivos, módulos, pacotes, classes, funções, métodos, variáveis, constantes e parâmetros.
  - Docstrings das tools (`@mcp.tool()`), descrições de argumentos (usadas no JSON Schema enviado ao LLM), comentários de código e `README.md`.
  - Mensagens de erro retornadas pelas tools (`error`, `message`, `guidance`), mensagens de log (`stderr`) e exceções.
- **Motivo:** servidores MCP são componentes reutilizáveis e agnósticos de cliente/modelo; schemas, docstrings e mensagens de erro em inglês garantem melhor aderência semântica por LLMs e seguem as boas práticas padrão do ecossistema MCP.
- **Compatibilidade de nomes:** os nomes das 17 tools (`read_file_range`, `search_code`, etc.) e suas chaves de retorno (`status`, `error`, `returncode`, etc.) já estão em inglês e devem ser preservados integralmente.

---

## 5. Estrutura do Novo Repositório (`dev-tools-mcp`)

```text
dev-tools-mcp/
├── pyproject.toml
├── README.md
├── .gitignore
├── src/
│   └── dev_tools_mcp/
│       ├── __init__.py
│       ├── config.py                  # Configuração via env vars
│       ├── server.py                  # MCPServer + CLI (stdio / streamable-http)
│       ├── code_indexer/              # Extraído de agoravai_agent/services/code_indexer + code_index.py
│       │   ├── __init__.py
│       │   ├── repository.py
│       │   ├── chunker.py
│       │   ├── collector.py
│       │   ├── embedder.py
│       │   ├── fastembed_client.py
│       │   ├── ollama_client.py
│       │   └── markdown.py
│       └── tools/
│           ├── __init__.py
│           ├── filesystem.py          # read_file_range, edit_file_content, write_new_file, list_project_tree
│           ├── git.py                 # git_status, git_diff, git_log, git_add, git_commit
│           ├── terminal.py            # execute_command, run_tests, run_lint
│           ├── dependencies.py        # inspect_dependencies
│           ├── observability.py       # inspect_service_logs, check_services_health
│           └── vector.py              # search_code, refresh_code_index
└── tests/
    └── unit/
        ├── test_filesystem.py
        ├── test_git.py
        ├── test_terminal.py
        ├── test_dependencies.py
        ├── test_observability.py
        ├── test_vector.py
        └── test_server_registration.py
```

### Variáveis de ambiente suportadas pelo `dev-tools-mcp` (repassadas pelo `dev-agent`)
- `TARGET_PROJECT_ROOT`
- `ALLOWED_PROJECT_PATHS`
- `CODE_INDEX_DB_PATH`, `CODE_INDEX_MD_PATH`, `CODE_INDEX_ROOT`
- `CODE_INDEX_EMBED_PROVIDER`, `CODE_INDEX_EMBED_MODEL`, `CODE_INDEX_EMBED_DIM`, `CODE_INDEX_AUTO_INCREMENTAL`
- `DEV_SHELL_TIMEOUT`, `DEV_SHELL_MAX_OUTPUT_CHARS`, `DEV_SHELL_ALLOWED_COMMANDS`
- `DEV_MAX_FILE_READ_LINES`, `DEV_TRUNCATION_CHARS`
- `AGORAVAI_LOG_DIR`, `DESKTOP_AGENT_URL`, `DEV_AGENT_URL`, `JOB_AGENT_URL`, `MUSIC_AGENT_URL`, `WEB_AGENT_URL`, `WORKSPACE_AGENT_URL`

### Variáveis novas no `dev-agent` (`app/config.py` e `.env`)
- `DEV_AGENT_ENABLE_MCP` (default: `true`)
- `DEV_MCP_FROM` (default: `git+https://github.com/david-evaristo/dev-tools-mcp.git@v0.1.0`; aceita caminho local durante desenvolvimento, ex.: `/home/evaristo/projetos/MCP/dev-tools-mcp`)
- `DEV_MCP_EXECUTABLE` (default: `dev-tools-mcp`)
- `DEV_MCP_TIMEOUT` (default: `300`)
- `DEV_MCP_TOOL_LIST_CACHE_TTL` (default: `300`)
- `DEV_AGENT_MCP_PREWARM` (default: `true`)

---

## 6. Plano de Implementação (Passo a Passo)

### Fase 1 — Scaffold do repositório `dev-tools-mcp`
1. Criar o repositório `/home/evaristo/projetos/MCP/dev-tools-mcp` com `uv init --lib` (layout `src/dev_tools_mcp`).
2. Configurar `pyproject.toml` com `requires-python = ">=3.11,<3.14"`, dependências (`mcp>=2.3.0`, `sqlite-vec>=0.1.9`, `fastembed>=0.5.0`, `pydantic>=2.10.0`), `ruff`, `pytest`, `pytest-asyncio` e script `[project.scripts] dev-tools-mcp = "dev_tools_mcp.server:main"`.
3. Implementar `src/dev_tools_mcp/config.py` lendo todas as configurações de variáveis de ambiente com defaults seguros.
4. Criar `src/dev_tools_mcp/server.py` instanciando `MCPServer("dev-tools-mcp", instructions=...)` com suporte a `--transport stdio` (default) e `--transport streamable-http`.

### Fase 2 — Migração das 15 ferramentas puras
1. Portar `filesystem.py`, `git.py`, `terminal.py`, `dependencies.py` e `observability.py` substituindo `from app import config` por `from dev_tools_mcp import config`, **traduzindo para inglês todas as docstrings, comentários, mensagens de erro, logs e eventuais identificadores internos**.
2. Registrar todas as 15 funções com `@mcp.tool()` preservando os nomes das tools e contratos de retorno, com docstrings e descrições de parâmetros claras em inglês.
3. Portar e expandir os testes unitários existentes (`test_observability_tools.py`, partes de `test_dev_agent.py`) para a suíte `tests/unit/` do `dev-tools-mcp` (com nomes, docstrings e asserções em inglês).
4. Rodar `uv run pytest` e `uv run ruff check .`.

### Fase 3 — Extração do motor de busca vetorial (`code_indexer`)
1. Copiar e adaptar `agoravai_agent/services/code_index.py` e `agoravai_agent/services/code_indexer/*` para `src/dev_tools_mcp/code_indexer/`, removendo qualquer import de `agoravai_agent` e **padronizando docstrings, comentários, logs e erros em inglês**.
2. Implementar `src/dev_tools_mcp/tools/vector.py` com `search_code` e `refresh_code_index` (sem parâmetro `tool_context` do ADK, com docstrings/erros em inglês) e registrá-las no `MCPServer`.
3. Garantir compatibilidade de schema com o banco `data/code-index/code.db` existente no `agoravai`.
4. Adicionar testes unitários de indexação lexical/híbrida em diretório temporário (`tmp_path`) e validar com `uv run pytest`.

### Fase 4 — Empacotamento e publicação do `dev-tools-mcp`
1. Validar execução isolada via `uvx --from /home/evaristo/projetos/MCP/dev-tools-mcp dev-tools-mcp` (handshake MCP `initialize` + `tools/list` retornando as 17 tools).
2. Inicializar Git, criar repositório remoto, fazer push e publicar a tag `v0.1.0`.
3. Validar execução via `uvx --from git+https://github.com/david-evaristo/dev-tools-mcp.git@v0.1.0 dev-tools-mcp`.

### Fase 5 — Conexão do `dev-agent` ao `dev-tools-mcp`
1. Criar `dev-agent/app/mcp_dev.py` (espelhando `music-agent/app/mcp_music.py`):
   - `McpRuntimeStatus` + `mcp_status`
   - `ObservedMcpToolset` (com captura de `stderr` em arquivo temporário e `stderr_tail`)
   - `FilteredMcpToolset(BaseToolset)` delegando para o mesmo `ObservedMcpToolset` sem abrir novos subprocessos
   - `_stdio_env()` removendo `_STRIP_ENV_KEYS` e repassando as env vars do projeto alvo
   - `build_dev_toolsets()`
2. Atualizar `dev-agent/app/config.py` com as variáveis `DEV_AGENT_ENABLE_MCP`, `DEV_MCP_FROM`, `DEV_MCP_EXECUTABLE`, `DEV_MCP_TIMEOUT`, `DEV_MCP_TOOL_LIST_CACHE_TTL`, `DEV_AGENT_MCP_PREWARM`.
3. Criar `dev-agent/app/plugins/mcp_guard.py` (ou integrar em `app/plugins/`) com `McpPrewarmPlugin` e `McpHealthGuardPlugin`.
4. Adaptar `dev-agent/app/plugins/supervisor.py` para normalizar resultados de `McpTool` em `_is_tool_error`, `_extract_error_snippet` e cache de leitura.
5. Atualizar `dev-agent/app/agents/specialists.py` para receber `FilteredMcpToolset` compartilhado em vez de importar funções locais de `app/tools/`.
6. Atualizar `dev-agent/app/agent.py` para montar `root_agent` com `[*dev_toolsets, AgentTool(...), *mcp_toolsets, skills_toolset]` e registrar `plugins=[mcp_prewarm_plugin, mcp_health_guard_plugin, supervisor_plugin]`.
7. Atualizar `dev-agent/app/fast_api_app.py` com `/health` customizado expondo `mcp_status.to_dict()`.

### Fase 6 — Limpeza do `dev-agent`
1. Remover módulos obsoletos do `dev-agent`:
   - `app/tools/filesystem_tools.py`
   - `app/tools/git_tools.py`
   - `app/tools/terminal_tools.py`
   - `app/tools/dependency_tools.py`
   - `app/tools/observability_tools.py`
   - `app/tools/vector_tools.py`
   - `app/integrations/code_index_bridge.py`
   - `app/app_utils/async_tool.py`
2. Limpar `dev-agent/pyproject.toml`: remover `sqlite-vec` e `fastembed`, garantir `"mcp>=2.3.0"`, e rodar `uv lock && uv sync`.
3. Atualizar `dev-agent/README.md` e `.env` / `.env.example`.

### Fase 7 — Verificação e Testes Ponta a Ponta
1. **Testes unitários do `dev-agent`:** atualizar `tests/unit/test_dev_agent.py` e criar `tests/unit/test_mcp_guard.py` (espelhando `music-agent/tests/unit/test_mcp_guard.py`) + testes de `FilteredMcpToolset` e `supervisor.py` com payloads MCP.
2. **Teste de `/health`:** subir o `dev-agent` na porta `8106`, chamar `GET /health` e confirmar `"status": "ok"` e `mcp.ready == true`.
3. **Teste de fail-fast:** iniciar com `DEV_MCP_FROM` apontando para tag inexistente e validar que `/health` reporta `"degraded"` com `stderr_tail` e que `McpHealthGuardPlugin` bloqueia o modelo sem alucinar.
4. **Teste de uso real:** executar um fluxo completo no `dev-agent` (`search_code` → `read_file_range` → `git_status` → `check_services_health`) e confirmar via `ps` que existe **apenas 1 processo** `dev-tools-mcp` em execução.
5. **Lint:** rodar `uv run ruff check .` em ambos os repositórios.

---

## 7. Riscos e Mitigações

| Risco | Impacto | Mitigação |
| :--- | :--- | :--- |
| Múltiplos subprocessos `uvx` abertos pelos 6 especialistas | Alto consumo de RAM (FastEmbed ONNX carregado várias vezes) e startup lento | Compartilhar 1 única instância de `ObservedMcpToolset` via `FilteredMcpToolset` |
| Quebra do anti-loop / cache no `supervisor.py` por mudança no formato de retorno MCP | Loops silenciosos ou cache não invalidado | Implementar helper `_unwrap_mcp_result()` com cobertura de testes unitários específicos para `CallToolResult` |
| Incompatibilidade do `code.db` após extrair `code_indexer` | Reindexação desnecessária ou erro de SQLite | Manter exatamente o mesmo schema SQLite (`code_meta`, `code_chunks`, FTS5, `sqlite-vec`) e `embed_signature` |
| Vazamento de `.venv` do `dev-agent` para o `uvx` ou para `execute_command` | Erros de importação ao rodar `uv run pytest` no projeto alvo | Manter `_STRIP_ENV_KEYS` tanto no `_stdio_env()` do `dev-agent` quanto no `_sanitized_env()` do `dev-tools-mcp` |
| Bloqueio de stdout pelo `fastembed` / logs no modo `stdio` | Corrupção do protocolo JSON-RPC do MCP | Configurar todo logging do `dev-tools-mcp` estritamente em `sys.stderr` (nunca `stdout`) |

---

## 8. Critérios de Conclusão (Definition of Done)

- [ ] Repositório `dev-tools-mcp` criado, testado e versionado com tag `v0.1.0`, expondo todas as 17 tools com nomes e contratos compatíveis.
- [ ] Todo o código do `dev-tools-mcp` (arquivos, classes, funções, variáveis, docstrings, comentários, logs, mensagens de erro e `README.md`) escrito estritamente em inglês.
- [ ] `dev-agent` conectado exclusivamente ao `dev-tools-mcp` (mais `adk-docs`), sem ferramentas locais de sistema/git/terminal/vector em `app/tools/`.
- [ ] `sqlite-vec` e `fastembed` removidos do `dev-agent/pyproject.toml`.
- [ ] Apenas 1 processo `dev-tools-mcp` ativo em runtime mesmo com os 6 especialistas registrados.
- [ ] `DevAgentSupervisorPlugin` (anti-loop, HITL, cache) validado com retornos MCP.
- [ ] `McpHealthGuardPlugin`, `McpPrewarmPlugin` e `/health` funcionando no padrão do `music-agent`.
- [ ] `uv run pytest` e `uv run ruff check .` passando sem erros nos dois repositórios.
