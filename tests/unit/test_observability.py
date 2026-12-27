"""Unit tests for runtime observability tools."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from dev_tools_mcp import config
from dev_tools_mcp.tools import observability


def test_inspect_service_logs_lists_and_extracts_error(tmp_path: Path, monkeypatch) -> None:
    log_dir = tmp_path / "data" / "logs"
    log_dir.mkdir(parents=True)
    log_file = log_dir / "worker.log"
    log_file.write_text(
        "\n".join(
            [
                "2026-12-27 19:04:51,333 - INFO - POST /jobs 200",
                "   Updating https://example.com/pkg.git (v0.1.2)",
                "  \u00d7 Failed to resolve `--with` requirement",
                "  ╰─▶ Git operation failed",
                "2026-12-27 19:04:52,489 - WARNING - runner.py:501 - Error on task",
                "2026-12-27 19:04:53,555 - ERROR - worker.py:212 - Worker failed",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(tmp_path)])
    monkeypatch.setenv("DEV_LOG_DIR", str(log_dir))

    listing = observability.inspect_service_logs()
    assert listing["status"] == "ok"
    assert [item["service"] for item in listing["logs"]] == ["worker"]

    report = observability.inspect_service_logs("worker", lines=100)
    assert report["status"] == "ok"
    assert report["has_errors"] is True
    snippets = "\n".join(b["snippet"] for b in report["error_blocks"])
    assert "v0.1.2" in snippets
    assert "Git operation failed" in snippets


def test_inspect_service_logs_enforces_sandbox_and_symlink_escape(
    tmp_path: Path, monkeypatch
) -> None:
    allowed_dir = tmp_path / "allowed"
    log_dir = allowed_dir / "logs"
    log_dir.mkdir(parents=True)
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    outside_log = outside_dir / "secret.log"
    outside_log.write_text("SECRET_LINE\n", encoding="utf-8")

    # Symlink inside log_dir pointing outside.
    (log_dir / "escaped.log").symlink_to(outside_log)
    (log_dir / "api.log").write_text("2026-12-27 10:00:00,000 - INFO - ready\n", encoding="utf-8")

    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(allowed_dir))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(allowed_dir)])

    # DEV_LOG_DIR outside ALLOWED_PROJECT_PATHS is forbidden.
    monkeypatch.setenv("DEV_LOG_DIR", str(outside_dir))
    denied_dir = observability.inspect_service_logs()
    assert denied_dir["status"] == "forbidden"

    # Valid DEV_LOG_DIR hides and blocks symlinked log escaping log_dir.
    monkeypatch.setenv("DEV_LOG_DIR", str(log_dir))
    listing = observability.inspect_service_logs()
    assert listing["status"] == "ok"
    assert [item["service"] for item in listing["logs"]] == ["api"]

    escaped = observability.inspect_service_logs("escaped")
    assert escaped["status"] == "forbidden"
    assert "escapes" in escaped["error"]

    # Invalid service names rejected.
    invalid = observability.inspect_service_logs("..")
    assert invalid["status"] == "error"


def test_check_services_health_empty_env_returns_note(monkeypatch) -> None:
    monkeypatch.delenv("DEV_HEALTH_ENDPOINTS", raising=False)

    res = observability.check_services_health()
    assert res["status"] == "ok"
    assert res["services"] == {}
    assert "DEV_HEALTH_ENDPOINTS" in res["note"]


def test_check_services_health_parses_csv_and_json_endpoints(monkeypatch) -> None:
    def fake_probe(url: str, timeout: float = 2.5):
        if "8001/health" in url:
            return 200, {"status": "degraded", "details": "warming"}, None
        return None, None, "Connection refused"

    monkeypatch.setattr(observability, "_probe_url", fake_probe)

    monkeypatch.setenv(
        "DEV_HEALTH_ENDPOINTS",
        "api=http://127.0.0.1:8001,worker=http://127.0.0.1:8002",
    )
    res_csv = observability.check_services_health(["api", "worker"])
    assert res_csv["status"] == "ok"
    assert res_csv["services"]["api"]["status"] == "degraded"
    assert res_csv["services"]["api"]["details"]["details"] == "warming"
    assert res_csv["services"]["worker"]["status"] == "unreachable"

    monkeypatch.setenv(
        "DEV_HEALTH_ENDPOINTS",
        json.dumps({"api": "http://127.0.0.1:8001", "worker": "http://127.0.0.1:8002"}),
    )
    res_json = observability.check_services_health()
    assert res_json["status"] == "ok"
    assert set(res_json["services"].keys()) == {"api", "worker"}
    assert res_json["services"]["api"]["status"] == "degraded"


def test_probe_url_rejects_non_http_schemes() -> None:
    for bad_url in ("file:///etc/passwd", "ftp://example.com/resource", "javascript:alert(1)"):
        code, payload, err = observability._probe_url(bad_url)
        assert code is None
        assert payload is None
        assert err is not None
        assert "only http and https are allowed" in err


def test_inspect_service_logs_blocks_symlink_to_secret_file(tmp_path: Path, monkeypatch) -> None:
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    secret_env = log_dir / ".env"
    secret_env.write_text("API_KEY=topsecret\n", encoding="utf-8")
    (log_dir / "leak.log").symlink_to(secret_env)
    (log_dir / "api.log").write_text("2026-12-27 10:00:00,000 - INFO - ok\n", encoding="utf-8")

    monkeypatch.setattr(config, "TARGET_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "ALLOWED_PROJECT_PATHS", [str(tmp_path)])
    monkeypatch.setenv("DEV_LOG_DIR", str(log_dir))
    monkeypatch.delenv("DEV_ALLOW_SECRET_FILES", raising=False)

    listing = observability.inspect_service_logs()
    assert listing["status"] == "ok"
    assert [item["service"] for item in listing["logs"]] == ["api"]

    blocked = observability.inspect_service_logs("leak")
    assert blocked["status"] == "forbidden"
    assert "sensitive file" in blocked["error"]

    missing = observability.inspect_service_logs("nonexistent")
    assert missing["status"] == "error"
    assert missing["available_services"] == ["api"]

    monkeypatch.setenv("DEV_ALLOW_SECRET_FILES", "true")
    allowed = observability.inspect_service_logs("leak")
    assert allowed["status"] == "ok"
    assert "API_KEY=topsecret" in allowed["tail"]


def test_base_service_url_strips_trailing_health() -> None:
    assert observability._base_service_url("http://127.0.0.1:8000/health") == "http://127.0.0.1:8000"
    assert observability._base_service_url("http://127.0.0.1:8000/health/") == "http://127.0.0.1:8000"
    assert observability._base_service_url("http://127.0.0.1:8000/a2a/app") == "http://127.0.0.1:8000"


def test_probe_url_and_check_services_health_against_local_http_server(monkeypatch) -> None:
    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/json/health":
                body = json.dumps({"status": "ok", "db": "up"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
            elif self.path == "/text/health":
                body = b"ok"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
            elif self.path == "/big":
                body = b"x" * (observability._MAX_PROBE_BYTES + 1024)
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
            elif self.path == "/err/health":
                body = b"boom"
                self.send_response(500)
                self.send_header("Content-Type", "text/plain")
            else:
                body = b"not found"
                self.send_response(404)
                self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"

        code, payload, err = observability._probe_url(f"{base}/big")
        assert code == 200
        assert err is None
        assert isinstance(payload, str)
        assert len(payload) == 500

        err_code, err_payload, err_msg = observability._probe_url(f"{base}/missing")
        assert err_code == 404
        assert err_payload is None
        assert err_msg == "HTTP 404"

        monkeypatch.setenv(
            "DEV_HEALTH_ENDPOINTS",
            json.dumps(
                {
                    "json_svc": f"{base}/json/health",
                    "text_svc": f"{base}/text",
                    "err_svc": f"{base}/err",
                }
            ),
        )
        res = observability.check_services_health()
        assert res["status"] == "ok"

        assert res["services"]["json_svc"]["status"] == "ok"
        assert res["services"]["json_svc"]["url"] == f"{base}/json/health"
        assert res["services"]["json_svc"]["details"] == {"status": "ok", "db": "up"}

        assert res["services"]["text_svc"]["status"] == "ok"
        assert res["services"]["text_svc"]["url"] == f"{base}/text/health"
        assert res["services"]["text_svc"]["details"] == "ok"

        assert res["services"]["err_svc"]["status"] == "unreachable"
        assert res["services"]["err_svc"]["health_error"] == "HTTP 500"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
