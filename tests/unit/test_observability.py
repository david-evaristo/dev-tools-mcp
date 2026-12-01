"""Unit tests for runtime observability tools."""

from __future__ import annotations

from pathlib import Path

from dev_tools_mcp.tools import observability


def test_inspect_service_logs_lists_and_extracts_uvx_error(tmp_path: Path, monkeypatch) -> None:
    log_dir = tmp_path / "data" / "logs"
    log_dir.mkdir(parents=True)
    log_file = log_dir / "music-agent.log"
    log_file.write_text(
        "\n".join(
            [
                "2026-11-30 19:04:51,333 - INFO - POST /a2a/app 200",
                "   Updating https://github.com/david-evaristo/music-lyric-cutter-mcp.git (v0.1.2)",
                "  \u00d7 Failed to resolve `--with` requirement",
                "  ╰─▶ Git operation failed",
                "2026-11-30 19:04:52,489 - WARNING - session_context.py:501 - Error on session runner task",
                "2026-11-30 19:04:53,555 - ERROR - llm_agent.py:212 - Agent music_agent will run without tools",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("AGORAVAI_LOG_DIR", str(log_dir))

    listing = observability.inspect_service_logs()
    assert listing["status"] == "ok"
    assert [item["service"] for item in listing["logs"]] == ["music-agent"]

    report = observability.inspect_service_logs("music-agent", lines=100)
    assert report["status"] == "ok"
    assert report["has_errors"] is True
    snippets = "\n".join(b["snippet"] for b in report["error_blocks"])
    assert "v0.1.2" in snippets
    assert "Git operation failed" in snippets


def test_check_services_health_reports_degraded_and_unreachable(monkeypatch) -> None:
    def fake_probe(url: str, timeout: float = 2.5):
        if "8108/health" in url:
            return 200, {"status": "degraded", "mcp": {"ready": False, "last_error": "boom"}}, None
        return None, None, "Connection refused"

    monkeypatch.setattr(observability, "_probe_url", fake_probe)

    res = observability.check_services_health(["music-agent", "web-agent"])
    assert res["status"] == "ok"
    assert res["services"]["music-agent"]["status"] == "degraded"
    assert res["services"]["music-agent"]["details"]["mcp"]["last_error"] == "boom"
    assert res["services"]["web-agent"]["status"] == "unreachable"
