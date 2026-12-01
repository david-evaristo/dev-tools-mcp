"""Markdown code index summary renderer."""

from __future__ import annotations

import ast
import json
import re
from datetime import UTC, datetime
from pathlib import Path

from dev_tools_mcp.code_indexer.collector import SourceFile


def _truncate(text: str, limit: int = 100) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _cell(text: str) -> str:
    """Escape characters that would break a Markdown table row."""
    return text.replace("|", "\\|").replace("\n", " ")


def _extract_python(source: str) -> tuple[str, list[str]]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return "", []
    purpose = ""
    doc = ast.get_docstring(tree)
    if doc:
        purpose = _truncate(doc.splitlines()[0])
    else:
        for line in source.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("#"):
                purpose = _truncate(stripped.lstrip("#").strip())
            break
    symbols = [
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and not node.name.startswith("_")
    ][:8]
    return purpose, symbols


def _extract_markdown(source: str) -> tuple[str, list[str]]:
    lines = source.splitlines()
    idx = 0
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    if idx < len(lines) and lines[idx].strip() == "---":
        idx += 1
        while idx < len(lines) and lines[idx].strip() != "---":
            idx += 1
        if idx < len(lines):
            idx += 1

    headings: list[str] = []
    pre_para = ""
    collecting_pre = True
    post_para = ""
    collecting_post = False
    for line in lines[idx:]:
        s = line.strip()
        if s.startswith("#"):
            headings.append(s.lstrip("#").strip())
            collecting_pre = False
            collecting_post = len(headings) == 1
            continue
        if len(headings) == 0:
            if collecting_pre:
                if not s:
                    if pre_para:
                        collecting_pre = False
                else:
                    pre_para += (" " if pre_para else "") + s
                    if len(pre_para) >= 100:
                        collecting_pre = False
        elif collecting_post:
            if not s:
                if post_para:
                    collecting_post = False
            else:
                post_para += (" " if post_para else "") + s
                if len(post_para) >= 100:
                    collecting_post = False

    title = headings[0] if headings else ""
    para = post_para if title else pre_para
    if title and para:
        purpose = _truncate(f"{title} — {para}")
    else:
        purpose = _truncate(title or para)
    return purpose, headings[:6]


def _extract_js(source: str) -> tuple[str, list[str]]:
    purpose = ""
    m = re.search(r"/\*\*\s*(.*?)\*/", source, re.DOTALL)
    if m:
        for line in m.group(1).splitlines():
            cleaned = line.strip().lstrip("*").strip()
            if cleaned:
                purpose = _truncate(cleaned)
                break
    if not purpose:
        for line in source.splitlines():
            s = line.strip()
            if s.startswith("//"):
                purpose = _truncate(s.lstrip("/").strip())
                break
            if s and not s.startswith(("import", "export")):
                break

    names = re.findall(
        r"export\s+(?:async\s+)?(?:default\s+)?(?:function|const|class|interface|type|enum)\s+([A-Za-z_]\w*)",
        source,
    )
    symbols: list[str] = []
    for n in names:
        if n not in symbols:
            symbols.append(n)
            if len(symbols) >= 8:
                break
    return purpose, symbols


def _extract_json(source: str) -> tuple[str, list[str]]:
    try:
        data = json.loads(source)
    except (json.JSONDecodeError, ValueError):
        return "", []
    if isinstance(data, dict):
        keys = [str(k) for k in list(data.keys())[:6]]
        return _truncate("keys: " + ", ".join(keys)), keys
    if isinstance(data, list):
        return _truncate(f"list with {len(data)} items"), []
    return "", []


def _extract_toml(source: str) -> tuple[str, list[str]]:
    tables = re.findall(r"(?m)^\s*\[([^\]]+)\]", source)[:6]
    purpose = _truncate("sections: " + ", ".join(tables)) if tables else ""
    return purpose, tables


def _extract_yaml(source: str) -> tuple[str, list[str]]:
    keys: list[str] = []
    for line in source.splitlines():
        m = re.match(r"^([A-Za-z_][\w.-]*)\s*:", line)
        if m and m.group(1) not in keys:
            keys.append(m.group(1))
            if len(keys) >= 6:
                break
    purpose = _truncate("keys: " + ", ".join(keys)) if keys else ""
    return purpose, keys


def _purpose_generic(source: str) -> str:
    for line in source.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith(("#", "//", "/*")):
            return _truncate(s.lstrip("#/").strip(" *"))
        break
    return ""


def _area(relative: str) -> str:
    parts = Path(relative).parts
    if len(parts) <= 1:
        return "Root and configuration"
    top = parts[0]
    if top in {"tests", "test"}:
        return "Tests"
    if top in {"docs", "doc"}:
        return "Documentation"
    if top in {"scripts"}:
        return "Scripts"
    if top in {"src", "app"} and len(parts) > 2:
        return f"{top}/{parts[1]}"
    return top


def _extract(relative: str, source: str) -> tuple[str, list[str]]:
    ext = Path(relative).suffix.lower()
    if ext == ".py":
        return _extract_python(source)
    if ext == ".md":
        return _extract_markdown(source)
    if ext in (".js", ".jsx", ".ts", ".tsx"):
        return _extract_js(source)
    if ext == ".json":
        return _extract_json(source)
    if ext == ".toml":
        return _extract_toml(source)
    if ext in (".yaml", ".yml"):
        return _extract_yaml(source)
    return _purpose_generic(source), []


def build_full_markdown(files: list[SourceFile], root: Path) -> str:
    """Render a full Markdown dump of all collected source files."""
    lines = [
        f"# Code Index (full) — {root}",
        "",
        f"Generated: {datetime.now(UTC).isoformat(timespec='seconds')}",
        f"Files: {len(files)}",
        "",
    ]
    lang_map = {
        ".py": "python", ".js": "javascript", ".jsx": "jsx",
        ".ts": "typescript", ".tsx": "tsx", ".json": "json",
        ".yaml": "yaml", ".yml": "yaml", ".toml": "toml",
        ".sh": "bash", ".css": "css", ".html": "html", ".md": "markdown",
    }
    for item in files:
        ext = item.path.suffix.lower()
        lang = lang_map.get(ext, "")
        lines.extend(
            [
                f"## `{item.relative_path}`",
                "",
                f"- SHA-256: `{item.sha256}`",
                f"- Lines: {len(item.text.splitlines())}",
                "",
                f"```{lang}",
                item.text.rstrip(),
                "```",
                "",
            ]
        )
    return "\n".join(lines)


def build_index_markdown(files: list[SourceFile], root: Path) -> str:
    """Render a compact, navigable Markdown code index summary."""
    total_loc = sum(len(f.text.splitlines()) for f in files)
    lines = [
        f"# Code Index — {root.name}",
        "",
        f"Generated: {datetime.now(UTC).isoformat(timespec='seconds')}",
        f"Files: {len(files)} · LOC: {total_loc}",
        "",
        "Do not edit this file manually; regenerate via `refresh_code_index`.",
        "",
    ]

    groups: dict[str, list[SourceFile]] = {}
    for item in files:
        groups.setdefault(_area(item.relative_path), []).append(item)

    for area in sorted(groups):
        lines.append(f"## {area}")
        lines.append("")
        lines.append("| File | LOC | Purpose | Symbols |")
        lines.append("|---|---:|---|---|")
        for item in sorted(groups[area], key=lambda f: f.relative_path):
            purpose, symbols = _extract(item.relative_path, item.text)
            purpose = purpose or "—"
            sym = ", ".join(f"`{s}`" for s in symbols) if symbols else "—"
            loc = len(item.text.splitlines())
            lines.append(
                f"| `{item.relative_path}` | {loc} | {_cell(purpose)} | {_cell(sym)} |"
            )
        lines.append("")

    return "\n".join(lines)
