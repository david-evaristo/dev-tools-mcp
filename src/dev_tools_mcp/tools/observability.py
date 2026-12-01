"""Runtime observability tools for inspecting service logs and A2A health endpoints."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from dev_tools_mcp import config

_DEFAULT_SERVICE_URLS: dict[str, str] = {
    "desktop-agent": os.getenv("DESKTOP_AGENT_URL", "http://127.0.0.1:8105"),
    "dev-agent": os.getenv("DEV_AGENT_URL", "http://127.0.0.1:8106"),
    "job-agent": os.getenv("JOB_AGENT_URL", "http://127.0.0.1:8107"),
    "music-agent": os.getenv("MUSIC_AGENT_URL", "http://127.0.0.1:8108"),
    "web-agent": os.getenv("WEB_AGENT_URL", "http://127.0.0.1:8109"),
    "workspace-agent": os.getenv("WORKSPACE_AGENT_URL", "http://127.0.0.1:8110"),
}

_ERROR_PATTERN = re.compile(
    r"( - ERROR - | - WARNING - |Traceback \(most recent call last\)"
    r"|ConnectionError:|MCPError:|ExceptionGroup:|Failed to resolve|Git operation failed|^\s*[\u00d7╰])"
)


def _logs_dir() -> Path:
    custom = os.getenv("AGORAVAI_LOG_DIR")
    if custom:
        return Path(custom).expanduser().resolve()
    return (Path(config.TARGET_PROJECT_ROOT) / "data" / "logs").resolve()


def _base_service_url(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    for suffix in ("/a2a/app", "/a2a"):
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
    """Inspect runtime service log files in `AGORAVAI_LOG_DIR` or `<TARGET_PROJECT_ROOT>/data/logs/`.

    Args:
        service: Service name (e.g. 'music-agent', 'api', 'web-agent').
            If empty, lists available log files.
        lines: Maximum number of trailing lines to inspect (default 150, max 500).
        errors_only: If True, prioritize error/warning blocks with preceding context.
    """
    log_dir = _logs_dir()
    if not log_dir.exists():
        return {
            "status": "error",
            "log_dir": str(log_dir),
            "error": f"Log directory not found: {log_dir}",
        }

    if not service.strip():
        files = []
        for path in sorted(log_dir.glob("*.log")):
            stat = path.stat()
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
    target = (log_dir / f"{clean_name}.log").resolve()
    if not target.is_file():
        available = [p.stem for p in sorted(log_dir.glob("*.log"))]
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
    try:
        with urlopen(url, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(raw), None
            except ValueError:
                return resp.status, raw[:500], None
    except HTTPError as exc:
        return exc.code, None, f"HTTP {exc.code}"
    except URLError as exc:
        return None, None, str(exc.reason)
    except Exception as exc:
        return None, None, str(exc)


def check_services_health(services: list[str] | None = None) -> dict[str, Any]:
    """Check health (`/health` with A2A agent-card fallback) of configured satellite services.

    Args:
        services: Optional list of service names to probe. Probes all configured services if omitted.
    """
    targets = services or sorted(_DEFAULT_SERVICE_URLS.keys())
    results: dict[str, Any] = {}

    for name in targets:
        raw_url = _DEFAULT_SERVICE_URLS.get(name)
        if not raw_url:
            results[name] = {
                "status": "unknown",
                "error": f"Service '{name}' is not mapped.",
            }
            continue

        base = _base_service_url(raw_url)
        status_code, payload, err = _probe_url(f"{base}/health")
        if status_code == 200 and isinstance(payload, dict):
            results[name] = {
                "status": payload.get("status", "ok"),
                "url": f"{base}/health",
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
