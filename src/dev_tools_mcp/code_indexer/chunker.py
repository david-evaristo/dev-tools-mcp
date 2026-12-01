"""AST/symbol-aware and line-span chunking for the code index."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from dev_tools_mcp import config

_JS_EXPORT_RE = re.compile(
    r"^\s*export\s+(?:async\s+)?(?:default\s+)?(?:function|const|let|var|class|interface|type|enum)\s+([A-Za-z_]\w*)",
    re.MULTILINE,
)
_MD_HEADING_RE = re.compile(r"^\s{0,3}#{1,4}\s+(.+?)\s*$", re.MULTILINE)


def _split_lines_with_span(
    text: str,
    max_chars: int,
    overlap: int,
    base_line: int = 1,
) -> list[tuple[str, int, int]]:
    """Split text by lines with bounded overlap while tracking (start_line, end_line)."""
    raw_lines = text.splitlines()
    step = max(1, max_chars - overlap)
    expanded: list[tuple[str, int]] = []
    for idx, line in enumerate(raw_lines):
        lineno = base_line + idx
        if len(line) <= max_chars:
            expanded.append((line, lineno))
        else:
            for i in range(0, len(line), step):
                sub = line[i : i + max_chars]
                if sub:
                    expanded.append((sub, lineno))

    pieces: list[tuple[str, int, int]] = []
    current: list[tuple[str, int]] = []
    current_size = 0

    for line, lineno in expanded:
        line_size = len(line) + (1 if current else 0)
        if current and current_size + line_size > max_chars:
            body = "\n".join(text_part for text_part, _ in current)
            if body.strip():
                pieces.append((body, current[0][1], current[-1][1]))
            carry: list[tuple[str, int]] = []
            carry_size = 0
            for prev_text, prev_ln in reversed(current):
                add_sz = len(prev_text) + (1 if carry else 0)
                if carry_size + add_sz > overlap:
                    break
                carry.insert(0, (prev_text, prev_ln))
                carry_size += add_sz
            current = carry
            current_size = carry_size
            line_size = len(line) + (1 if current else 0)
        current.append((line, lineno))
        current_size += line_size

    if current:
        body = "\n".join(text_part for text_part, _ in current)
        if body.strip():
            pieces.append((body, current[0][1], current[-1][1]))
    return pieces


def _python_units(source: str) -> list[tuple[str, int, int, str]]:
    """Extract Python semantic units coalescing module-level statements and keeping decorators."""
    lines = source.splitlines()
    total_lines = max(1, len(lines))
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return [("module", 1, total_lines, source)]

    units: list[tuple[str, int, int, str]] = []
    mod_lines: list[str] = []
    mod_start: int | None = None
    cursor = 1

    def flush_module(end_line: int) -> None:
        nonlocal mod_lines, mod_start
        body = "\n".join(mod_lines).strip()
        if body:
            start_ln = mod_start if mod_start is not None else 1
            units.append(("module", start_ln, max(start_ln, end_line), body))
        mod_lines = []
        mod_start = None

    for node in tree.body:
        start = getattr(node, "lineno", cursor)
        decorators = getattr(node, "decorator_list", None) or []
        if decorators:
            start = min(start, *(getattr(d, "lineno", start) for d in decorators))
        end = getattr(node, "end_lineno", start)

        if start > cursor:
            between = lines[cursor - 1 : start - 1]
            if any(line.strip() for line in between):
                if mod_start is None:
                    mod_start = cursor
                mod_lines.extend(between)

        seg_lines = lines[start - 1 : end]
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            flush_module(start - 1)
            kind = "class" if isinstance(node, ast.ClassDef) else "function"
            segment = "\n".join(seg_lines).strip()
            if segment:
                units.append((f"{kind} {node.name}", start, end, segment))
        else:
            if mod_start is None:
                mod_start = start
            mod_lines.extend(seg_lines)
        cursor = end + 1

    if cursor <= len(lines):
        tail = lines[cursor - 1 :]
        if any(line.strip() for line in tail):
            if mod_start is None:
                mod_start = cursor
            mod_lines.extend(tail)
    flush_module(len(lines))

    return units or [("module", 1, total_lines, source)]


def _extract_non_python_symbols(suffix: str, text: str) -> str:
    """Extract lightweight symbols from JS/TS/Markdown snippets for FTS5 boosting."""
    if suffix in {".js", ".jsx", ".ts", ".tsx"}:
        found = list(dict.fromkeys(_JS_EXPORT_RE.findall(text)))[:8]
        return ", ".join(found)
    if suffix == ".md":
        found = list(dict.fromkeys(h.strip() for h in _MD_HEADING_RE.findall(text)))[:6]
        return ", ".join(found)
    return ""


def chunk_source(relative_path: str, source: str) -> list[dict]:
    """Split a source file into structured chunks with symbol and line metadata."""
    max_chars = max(500, int(config.CODE_INDEX_CHUNK_SIZE))
    overlap = max(0, min(int(config.CODE_INDEX_CHUNK_OVERLAP), max_chars // 4))
    suffix = Path(relative_path).suffix.lower()

    if suffix == ".py":
        units = _python_units(source)
    else:
        total_lines = max(1, len(source.splitlines()))
        units = [("file", 1, total_lines, source)]

    chunks: list[dict] = []
    for symbol, unit_start, unit_end, unit_text in units:
        probe_prefix = f"File: {relative_path}\nSymbol: {symbol}\nLines: {unit_start}-{unit_end}\n\n"
        available = max(100, max_chars - len(probe_prefix))
        for piece, start_line, end_line in _split_lines_with_span(
            unit_text, available, overlap, base_line=unit_start
        ):
            header = f"File: {relative_path}\nSymbol: {symbol}\nLines: {start_line}-{end_line}\n\n"
            if len(header) + len(piece) > max_chars:
                piece = piece[: max(1, max_chars - len(header))]
            content = header + piece
            extra_syms = (
                symbol.split(" ", 1)[1]
                if " " in symbol
                else _extract_non_python_symbols(suffix, piece)
            )
            chunks.append(
                {
                    "file_path": relative_path,
                    "chunk_index": len(chunks),
                    "symbols": extra_syms,
                    "start_line": start_line,
                    "end_line": end_line,
                    "content": content,
                }
            )

    return chunks
