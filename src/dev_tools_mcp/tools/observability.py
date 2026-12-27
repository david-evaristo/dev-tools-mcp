"""Runtime observability tools for inspecting service logs and health endpoints."""

from __future__ import annotations

import http.client
import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from dev_tools_mcp import config
from dev_tools_mcp.tools.filesystem import _check_allowed_roots, is_secret_file

_ALLOWED_URL_SCHEMES: frozenset[str] = frozenset({"http", "https"})
_MAX_PROBE_BYTES = 65536

_ERROR_PATTERN = re.compile(
    r"( - ERROR - | - WARNING - |Traceback \(most recent call last\)"
    r"|ConnectionError:|MCPError:|ExceptionGroup:|Failed to resolve|Git operation failed|^\s*[\u00d7╰])"
)


def _logs_dir() -> Path:
    custom = os.getenv("DEV_LOG_DIR", "").strip()
    if custom:
        candidate = Path(custom).expanduser()
        if not candidate.is_absolute():
            candidate = Path(config.TARGET_PROJECT_ROOT) / candidate
        log_dir = candidate.resolve()
    else:
        log_dir = (Path(config.TARGET_PROJECT_ROOT) / "data" / "logs").resolve()
    return _check_allowed_roots(log_dir, custom or str(log_dir))


def _configured_health_endpoints() -> dict[str, str]:
    """Parse `DEV_HEALTH_ENDPOINTS` from a JSON object or comma-separated `name=url` entries."""
    raw = os.getenv("DEV_HEALTH_ENDPOINTS", "").strip()
    if not raw:
        return {}

    endpoints: dict[str, str] = {}
    if raw.startswith("{"):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return {}
        if isinstance(parsed, dict):
            for key, value in parsed.items():
                if isinstance(key, str) and isinstance(value, str):
                    clean_key = key.strip()
                    clean_val = value.strip()
                    if clean_key and clean_val:
                        endpoints[clean_key] = clean_val
        return endpoints

    for item in raw.split(","):
        entry = item.strip()
        if "=" not in entry:
            continue
        name, url = entry.split("=", 1)
        clean_name = name.strip()
        clean_url = url.strip()
        if clean_name and clean_url:
            endpoints[clean_name] = clean_url
    return endpoints


def _base_service_url(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    for suffix in ("/a2a/app", "/a2a", "/health"):
        if url.endswith(suffix):
            return url[: -len(suffix)]
    return url


def _extract_error_blocks(
    lines: list[str],
    *,
    context_before: int = 8,
    context_after: int = 12,
    max_blocks: int = 5,
) -> list[dict[str, Any]]:
    """Extract recent error blocks preserving surrounding context lines."""
    hit_indices = [idx for idx, line in enumerate(lines) if _ERROR_PATTERN.search(line)]
    if not hit_indices:
        return []

    ranges: list[tuple[int, int]] = []
    for idx in hit_indices:
        start = max(0, idx - context_before)
        end = min(len(lines), idx + context_after + 1)
        if ranges and start <= ranges[-1][1]:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], end))
        else:
            ranges.append((start, end))

    selected = ranges[-max_blocks:]
    return [
        {
            "start_line": start + 1,
            "end_line": end,
            "snippet": "\n".join(lines[start:end]),
        }
        for start, end in selected
    ]


def inspect_service_logs(
    service: str = "",
    lines: int = 150,
    errors_only: bool = True,
) -> dict[str, Any]:
    """Inspect runtime service log files in `DEV_LOG_DIR` or `<TARGET_PROJECT_ROOT>/data/logs/`.

    Args:
        service: Service name (e.g. 'api', 'worker').
            If empty, lists available log files.
        lines: Maximum number of trailing lines to inspect (default 150, max 500).
        errors_only: If True, prioritize error/warning blocks with preceding context.
    """
    try:
        log_dir = _logs_dir()
    except PermissionError as exc:
        return {"status": "forbidden", "error": str(exc)}

    if not log_dir.exists():
        return {
            "status": "error",
            "log_dir": str(log_dir),
            "error": f"Log directory not found: {log_dir}",
        }

    if not service.strip():
        files = []
        for path in sorted(log_dir.glob("*.log")):
            resolved_item = path.resolve()
            if not resolved_item.is_relative_to(log_dir) or not resolved_item.is_file():
                continue
            if not config.allow_secret_files() and is_secret_file(resolved_item):
                continue
            stat = resolved_item.stat()
            files.append(
                {
                    "service": path.stem,
                    "file": path.name,
                    "size_bytes": stat.st_size,
                    "mtime": stat.st_mtime,
                }
            )
        return {
            "status": "ok",
            "log_dir": str(log_dir),
            "logs": files,
        }

    clean_name = Path(service.strip()).name
    if clean_name.endswith(".log"):
        clean_name = clean_name[:-4]
    if clean_name in {"", ".", ".."}:
        return {"status": "error", "error": f"Invalid service name: '{service}'."}

    target = (log_dir / f"{clean_name}.log").resolve()
    if not target.is_relative_to(log_dir):
        return {
            "status": "forbidden",
            "error": f"Access denied: log path for '{clean_name}' escapes the allowed log directory.",
        }

    if not config.allow_secret_files() and is_secret_file(target):
        return {
            "status": "forbidden",
            "error": (
                f"Access denied to sensitive file '{target.name}'. "
                "Set DEV_ALLOW_SECRET_FILES=true to explicitly allow access."
            ),
        }

    if not target.is_file():
        available = [
            p.stem
            for p in sorted(log_dir.glob("*.log"))
            if p.resolve().is_relative_to(log_dir)
            and p.resolve().is_file()
            and (config.allow_secret_files() or not is_secret_file(p.resolve()))
        ]
        return {
            "status": "error",
            "error": f"Log '{clean_name}.log' not found in {log_dir}.",
            "available_services": available,
        }

    eff_lines = max(10, min(lines, 500))
    content = target.read_text(encoding="utf-8", errors="replace").splitlines()
    tail_lines = content[-eff_lines:]
    error_blocks = _extract_error_blocks(tail_lines)

    result: dict[str, Any] = {
        "status": "ok",
        "service": clean_name,
        "path": str(target),
        "total_lines": len(content),
        "inspected_tail_lines": len(tail_lines),
        "has_errors": bool(error_blocks),
        "error_blocks": error_blocks,
    }
    if not errors_only or not error_blocks:
        result["tail"] = "\n".join(tail_lines[-60:])
    return result


def _probe_url(url: str, timeout: float = 2.5) -> tuple[int | None, Any, str | None]:
    parsed = urlsplit(url.strip())
    scheme = parsed.scheme.lower()
    if scheme not in _ALLOWED_URL_SCHEMES or not parsed.hostname:
        return (
            None,
            None,
            f"Unsupported or invalid URL scheme '{parsed.scheme}': only http and https are allowed.",
        )

    target_path = parsed.path or "/"
    if parsed.query:
        target_path = f"{target_path}?{parsed.query}"

    conn_cls = (
        http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection
    )
    conn: http.client.HTTPConnection | None = None
    try:
        conn = conn_cls(parsed.hostname, port=parsed.port, timeout=timeout)
        conn.request("GET", target_path)
        resp = conn.getresponse()
        status = resp.status
        raw = resp.read(_MAX_PROBE_BYTES).decode("utf-8", errors="replace")
        if status >= 400:
            return status, None, f"HTTP {status}"
        try:
            return status, json.loads(raw), None
        except ValueError:
            return status, raw[:500], None
    except (OSError, http.client.HTTPException, ValueError) as exc:
        return None, None, str(exc)
    finally:
        if conn is not None:
            conn.close()


def check_services_health(services: list[str] | None = None) -> dict[str, Any]:
    """Check health (`/health` with agent-card fallback) of configured endpoints in `DEV_HEALTH_ENDPOINTS`.

    Args:
        services: Optional list of service names to probe. Probes all configured services if omitted.
    """
    try:
        endpoints = _configured_health_endpoints()
        if not endpoints and not services:
            return {
                "status": "ok",
                "services": {},
                "note": (
                    "No health endpoints configured. Set DEV_HEALTH_ENDPOINTS "
                    "(e.g. 'api=http://127.0.0.1:8000')."
                ),
            }

        targets = services or sorted(endpoints.keys())
        results: dict[str, Any] = {}

        for name in targets:
            raw_url = endpoints.get(name)
            if not raw_url:
                results[name] = {
                    "status": "unknown",
                    "error": f"Service '{name}' is not mapped.",
                }
                continue

            base = _base_service_url(raw_url)
            health_url = f"{base}/health"
            status_code, payload, err = _probe_url(health_url)
            if status_code is not None and 200 <= status_code < 300:
                status_value = payload.get("status", "ok") if isinstance(payload, dict) else "ok"
                results[name] = {
                    "status": status_value,
                    "url": health_url,
                    "details": payload,
                }
                continue

            card_url = f"{base}/a2a/app/.well-known/agent-card.json"
            card_code, _card_payload, card_err = _probe_url(card_url)
            if card_code == 200:
                results[name] = {
                    "status": "ok",
                    "url": card_url,
                    "note": "Endpoint /health unavailable; A2A agent-card returned 200.",
                }
            else:
                results[name] = {
                    "status": "unreachable",
                    "health_error": err or f"HTTP {status_code}",
                    "agent_card_error": card_err or f"HTTP {card_code}",
                }

        return {
            "status": "ok",
            "services": results,
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc), "services": {}}
