import json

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
        for path in ("/health", "/mcp"):
            assert "access-control-allow-origin" not in client.options(path, headers=headers).headers
        headers["Origin"] = "https://web.example.com.evil.invalid"
        assert client.options("/api/chat", headers=headers).status_code == 400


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
