# Plano: Suporte Multi-Repositório (`repo_path` / `cwd`) nas Tools de Git e Terminal do `dev-tools-mcp`

## 1. Contexto e Problema

Em execuções do `dev_agent` operando sobre o ecossistema AgoraVai (repositório principal `/home/evaristo/projetos/agoravai`, agentes satélites em `/home/evaristo/projetos/agoravai-agents/<serviço>` e MCPs em `/home/evaristo/projetos/MCP/<nome>`), pedidos como *"verifique os arquivos não commitados de dev-agent"* falham silenciosamente ao inspecionar o repositório errado:

- `TARGET_PROJECT_ROOT` representa um **único diretório raiz** (`/home/evaristo/projetos/agoravai`) — não aceita lista separada por vírgula.
- `ALLOWED_PROJECT_PATHS` já permite restringir/autorizar múltiplos diretórios raiz, porém hoje é validado apenas pelas tools de filesystem (`_validate_path` em `src/dev_tools_mcp/tools/filesystem.py`).
- As tools de Git (`git_status`, `git_diff`, `git_log`, `git_add`, `git_commit` em `src/dev_tools_mcp/tools/git.py`) e Terminal (`execute_command`, `run_tests`, `run_lint` em `src/dev_tools_mcp/tools/terminal.py`) forçam sempre `cwd = Path(config.TARGET_PROJECT_ROOT).resolve()` e não oferecem parâmetro para selecionar outro repositório/diretório autorizado.
- Além disso, `execute_command` executa com `shell=False` e bloqueia encadeamento (`cd ... && ...`), e o `git_status` não retorna o campo `cwd` usado na execução, facilitando que o LLM reporte o status de `agoravai` como se fosse do repositório satélite.

---

## 2. Objetivo

Permitir que o `dev-tools-mcp` execute operações de **Git** e **Terminal** em qualquer repositório/diretório dentro de `ALLOWED_PROJECT_PATHS` de forma segura, mantendo retrocompatibilidade total (quando o parâmetro for omitido, continua usando `TARGET_PROJECT_ROOT`).

---

## 3. Escopo de Alterações

### 3.1. `dev-tools-mcp` (`/home/evaristo/projetos/MCP/dev-tools-mcp`)

#### A. Helper compartilhado de validação de diretório
- Extrair ou reutilizar a validação de caminho contra `config.ALLOWED_PROJECT_PATHS` (atualmente `_validate_path` em `src/dev_tools_mcp/tools/filesystem.py`) para um helper reutilizável, ex.: `resolve_allowed_dir(path_str: str | None) -> Path`:
  - Se `path_str` for `None` ou vazio: retorna `Path(config.TARGET_PROJECT_ROOT).resolve()`.
  - Caso contrário: resolve o caminho (relativo a `TARGET_PROJECT_ROOT` se não for absoluto), valida que está contido em `config.ALLOWED_PROJECT_PATHS`, verifica que existe e é um diretório (`is_dir()`).
  - Em caso de caminho fora do sandbox ou inexistente, levanta `PermissionError` / `ValueError` para retornar `{"status": "forbidden" | "error", "error": ...}`.

#### B. Tools de Git (`src/dev_tools_mcp/tools/git.py`)
- Atualizar `_run_git(args: list[str], repo_path: str | None = None) -> dict[str, Any]`:
  - Resolver `cwd = resolve_allowed_dir(repo_path)`.
  - Incluir `"cwd": str(cwd)` em todas as respostas de sucesso e erro (dando visibilidade explícita ao agente sobre qual repositório foi consultado).
- Adicionar o parâmetro opcional `repo_path: str | None = None` em todas as tools de Git:
  - `git_status(repo_path: str | None = None)`
  - `git_diff(cached: bool = False, file_path: str | None = None, repo_path: str | None = None)`
  - `git_log(limit: int = 5, repo_path: str | None = None)`
  - `git_add(paths: list[str] | None = None, all_changes: bool = False, repo_path: str | None = None)`
  - `git_commit(message: str, stage_all: bool = False, repo_path: str | None = None)`
- Atualizar as docstrings de cada tool documentando `repo_path` (caminho do repositório alvo, padrão `TARGET_PROJECT_ROOT`, validado em `ALLOWED_PROJECT_PATHS`).

#### C. Tools de Terminal (`src/dev_tools_mcp/tools/terminal.py`)
- Adicionar o parâmetro opcional `cwd: str | None = None` em:
  - `execute_command(command: str, timeout: int | None = None, cwd: str | None = None)`
  - `run_tests(test_target: str = "tests", extra_args: str = "", cwd: str | None = None)`
  - `run_lint(target: str = ".", fix: bool = False, cwd: str | None = None)`
- Validar `cwd` com `resolve_allowed_dir(cwd)` antes de chamar `subprocess.run`.
- Manter `"cwd": str(cwd_dir)` no retorno de `execute_command`.

#### D. Testes unitários (`tests/unit/`)
- Adicionar testes para:
  - `git_status` / `git_diff` / `git_log` com `repo_path=None` (usa `TARGET_PROJECT_ROOT` e retorna `cwd`).
  - `git_status` / `git_diff` com `repo_path` apontando para um segundo repositório Git dentro de `ALLOWED_PROJECT_PATHS` (confirma que lê o repo correto e retorna o `cwd` esperado).
  - `git_status` e `execute_command` com `repo_path`/`cwd` **fora** de `ALLOWED_PROJECT_PATHS` (retorna erro de permissão / `forbidden`).
  - `git_status` e `execute_command` com `repo_path`/`cwd` inexistente ou apontando para um arquivo em vez de diretório (retorna erro claro).
  - `execute_command`, `run_tests` e `run_lint` com `cwd` customizado autorizado.

#### E. Versionamento e distribuição do `dev-tools-mcp`
- Incrementar a versão do pacote (ex.: `0.1.0` -> `0.2.0`) e criar nova tag Git (ex.: `v0.2.0`) após validação dos testes.
- Durante desenvolvimento local, opcionalmente apontar `DEV_MCP_FROM=/home/evaristo/projetos/MCP/dev-tools-mcp` no `.env` do `dev-agent`.

---

### 3.2. `dev-agent` (`/home/evaristo/projetos/agoravai-agents/dev-agent`)

#### A. Prompt estático (`app/prompts.py`)
- Atualizar `DEV_AGENT_STATIC_INSTRUCTION` com regras explícitas de multi-repositório:
  - Informar que o diretório padrão (`TARGET_PROJECT_ROOT`) é `/home/evaristo/projetos/agoravai`.
  - Mapear claramente os repositórios do ecossistema:
    - Orquestrador principal: `/home/evaristo/projetos/agoravai`
    - Agentes satélites: `/home/evaristo/projetos/agoravai-agents/<serviço>` (ex.: `dev-agent`, `web-agent`, `music-agent`)
    - Servidores MCP: `/home/evaristo/projetos/MCP/<nome>`
  - Instruir que, ao executar operações de Git ou Terminal para um repositório diferente de `agoravai`, o agente **deve passar `repo_path` / `cwd`** explicitamente.
  - Instruir que o agente **deve sempre conferir o campo `cwd` retornado pela ferramenta** antes de redigir o relatório final, nunca reportando o estado de `agoravai` como se fosse de outro repositório.

#### B. Configuração MCP (`mcp_config.json` / `.env`)
- Manter `TARGET_PROJECT_ROOT` com **um único caminho** (`/home/evaristo/projetos/agoravai`).
- Configurar `ALLOWED_PROJECT_PATHS` como lista separada por vírgulas (atenção à vírgula entre todos os itens):
  ```json
  "environment": {
    "TARGET_PROJECT_ROOT": "/home/evaristo/projetos/agoravai",
    "ALLOWED_PROJECT_PATHS": "/home/evaristo/projetos/agoravai,/home/evaristo/projetos/agoravai-agents,/home/evaristo/projetos/MCP,/tmp"
  }
  ```
- Atualizar `DEV_MCP_FROM` em `app/config.py` / `.env` para a nova tag (ex.: `git+https://github.com/david-evaristo/dev-tools-mcp.git@v0.2.0`).

---

## 4. Critérios de Validação

1. `uv run pytest` e `uv run ruff check .` passando 100% em `/home/evaristo/projetos/MCP/dev-tools-mcp`.
2. `uv run pytest` e `uv run ruff check .` passando 100% em `/home/evaristo/projetos/agoravai-agents/dev-agent`.
3. Teste funcional no AgoraVai Studio com o prompt *"verifique os arquivos não commitados de dev-agent"*:
   - O `dev_agent` chama `git_status(repo_path="/home/evaristo/projetos/agoravai-agents/dev-agent")`.
   - O retorno traz `"cwd": "/home/evaristo/projetos/agoravai-agents/dev-agent"`.
   - O relatório reflete o estado real do ramo e dos arquivos modificados/untracked do repositório `dev-agent` (e não de `agoravai`).
4. Teste negativo: tentar chamar `git_status(repo_path="/etc")` retorna erro de acesso negado pelo sandbox `ALLOWED_PROJECT_PATHS`.
