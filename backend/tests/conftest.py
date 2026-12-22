import os

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal, engine, get_db
from app.main import app


@pytest.fixture
def db_session():
    expected_host = os.getenv("TEST_DATABASE_HOST")

    if not expected_host or engine.url.host != expected_host:
        raise RuntimeError("Unsafe database configuration for testing")

    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            with SessionLocal(
                bind=connection,
                join_transaction_mode="create_savepoint",
            ) as session:
                yield session
        finally:
            transaction.rollback()


@pytest.fixture
def client(db_session, monkeypatch):
    def override_get_db():
        return db_session

    monkeypatch.setitem(
        app.dependency_overrides, get_db, override_get_db
    )

    with TestClient(app) as test_client:
        yield test_client
