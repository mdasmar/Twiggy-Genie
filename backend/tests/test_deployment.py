import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import genie_mcp, providers
from app.main import ApiCors, app, frontend_origins


def test_rest_only_preflight():
    origin = "https://web.example.com"
    wrapped = ApiCors(app, allow_origins=[origin], allow_methods=["POST"],
                      allow_headers=["Authorization", "Content-Type"])
    headers = {"Origin": origin, "Access-Control-Request-Method": "POST",
               "Access-Control-Request-Headers": "authorization,content-type"}
    with TestClient(wrapped) as client:
        result = client.options("/api/chat/stream", headers=headers)
        assert result.status_code == 200
        assert result.headers["access-control-allow-origin"] == origin
        for path in ("/health/", "/health/details", "/mcp"):
            response = client.options(path, headers=headers, follow_redirects=False)
            assert "access-control-allow-origin" not in response.headers
        headers["Origin"] = "https://web.example.com.evil.invalid"
        assert client.options("/api/chat", headers=headers).status_code == 400


def test_health_cors_only_allows_configured_origin():
    origin = "https://web.example.com"
    wrapped = ApiCors(app, allow_origins=[origin], allow_methods=["GET"])
    with TestClient(wrapped) as client:
        for site in (origin, "https://web.example.com.evil.invalid"):
            headers = {"Origin": site}
            health = client.get("/health", headers=headers)
            assert health.status_code == 200 and health.json() == {"status": "ok"}
            preflight = client.options("/health", headers={
                **headers, "Access-Control-Request-Method": "GET",
            })
            assert preflight.status_code == (200 if site == origin else 400)
            for response in (health, preflight):
                allowed = response.headers.get("access-control-allow-origin")
                assert allowed == (origin if site == origin else None)


@pytest.mark.parametrize("value", ["*", "http://outside.example", "https://web.example/path"])
def test_reject_broad_or_malformed_origin(monkeypatch, value):
    monkeypatch.setenv("FRONTEND_ORIGINS", value)
    with pytest.raises(ValueError):
        frontend_origins()


def test_hosted_readiness_without_local_files(monkeypatch, tmp_path):
    monkeypatch.setattr(providers, "READINESS", tmp_path / "missing")
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_ID", "test")
    monkeypatch.setenv("MCP_PUBLIC_HOST", "api.example.com")
    monkeypatch.setenv("FRONTEND_ORIGINS", "https://web.example.com")
    monkeypatch.setenv("GROQ_API_KEY", "dummy")
    monkeypatch.setenv("LLM_PRIMARY_PROVIDER", "groq")
    monkeypatch.setenv("LLM_FALLBACK_ENABLED", "false")
    cfg = providers.configure("groq")
    providers.activate("groq", cfg, dict(model=cfg.model, native=True, continuation=True, status="verified"))
    monkeypatch.setenv("LLM_READINESS_JSON", json.dumps(providers.approvals()))
    monkeypatch.setattr(providers, "READINESS", tmp_path / "unavailable")
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
    monkeypatch.setenv("GROQ_API_KEY", "rotated")
    with pytest.raises(RuntimeError, match="No verified Railway provider"), TestClient(app):
        pass


def test_internal_mcp_port(monkeypatch):
    monkeypatch.delenv("GENIE_MCP_URL", raising=False)
    monkeypatch.setenv("PORT", "18277")
    monkeypatch.setattr(genie_mcp, "Client", lambda url, **kwargs: url)
    assert genie_mcp.connect("dummy") == "http://127.0.0.1:18277/mcp"
    monkeypatch.setenv("PORT", "1234@external.invalid")
    with pytest.raises(genie_mcp.ToolFailure):
        genie_mcp.connect("dummy")


def test_fresh_catalogue_twice(db_session, monkeypatch):
    from uuid import uuid4

    from sqlalchemy import text
    from sqlalchemy.orm import sessionmaker

    from app import init_db, seed_dishes, seed_restaurants

    # Every write stays inside the isolated fixture transaction and a fresh schema.
    connection = db_session.connection()
    schema = f"test_seed_{uuid4().hex}"
    connection.execute(text(f"CREATE SCHEMA {schema}"))
    connection.execute(text(f"SET LOCAL search_path TO {schema}"))
    monkeypatch.setattr(init_db, "engine", connection)
    sessions = sessionmaker(bind=connection, join_transaction_mode="create_savepoint")
    for module in (seed_restaurants, seed_dishes):
        monkeypatch.setattr(module, "SessionLocal", sessions)
    for _ in range(2):
        init_db.initialize_database()
        seed_restaurants.seed_restaurants()
        seed_dishes.seed_dishes()
        totals = connection.execute(text("""
            SELECT count(DISTINCT r.id), count(d.id), count(DISTINCT r.city)
            FROM restaurants r JOIN dishes d ON r.id = d.restaurant_id
        """)).one()
        assert totals == (120, 3000, 6)


def test_example_provider_settings(monkeypatch):
    # No real providers or private records are needed to validate the template.
    template = Path(__file__).resolve().parents[1] / ".env.example"
    settings = dict(line.split("=", 1) for line in template.read_text().splitlines()
                    if line and not line.startswith("#"))
    assert "LLM_READINESS_JSON" not in settings
    assert "TEST_DATABASE_HOST" not in settings
    assert "LLM_TIMEOUT_SECONDS" not in settings
    for key, value in settings.items():
        if key.endswith("_API_KEY"):
            assert not value
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("LLM_READINESS_JSON", "{}")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://resource.openai.azure.com")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "a" * 32)
    assert providers.priority() == ["groq", "nvidia", "cohere", "azure_openai", "sarvam", "amd"]
    for name in providers.PREFIX:
        monkeypatch.setenv(name.upper() + "_API_KEY", "dummy")
        cfg = providers.configure(name)
        assert cfg.api_version is None
        if name == "azure_openai":
            assert cfg.api_base == "https://resource.openai.azure.com/openai/v1/"
    assert not list(providers.candidates())
