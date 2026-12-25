import os
import socket
import threading
import time

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.db import SessionLocal, engine, get_db
from app.main import app
from app.models import Cart, CartItem, User
from app.models import Order, OrderConfirmation, OrderItem


@pytest.fixture(scope="session", autouse=True)
def verify_test_database():
    expected_host = os.getenv("TEST_DATABASE_HOST")

    if not expected_host or engine.url.host != expected_host:
        raise RuntimeError("Unsafe database configuration for testing")


@pytest.fixture
def db_session():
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


@pytest.fixture
def committed_cart_owner():
    yield from temporary_cart_owner()


@pytest.fixture
def second_cart_owner():
    yield from temporary_cart_owner()


def temporary_cart_owner():
    with SessionLocal.begin() as db:
        owner = User(
            is_eval=True, city="Bengaluru", diet="veg", allergens=[], default_budget=1000,
        )
        db.add(owner)
        db.flush()
        user_id = owner.id

    try:
        yield user_id
    finally:
        cleanup_owner(user_id)


def cleanup_owner(user_id):
    with SessionLocal.begin() as db:
        order_ids = select(Order.id).where(Order.user_id == user_id)
        db.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
        db.execute(delete(Order).where(Order.user_id == user_id))
        db.execute(
            delete(OrderConfirmation).where(OrderConfirmation.user_id == user_id)
        )
        cart_ids = select(Cart.id).where(Cart.user_id == user_id)
        db.execute(delete(CartItem).where(CartItem.cart_id.in_(cart_ids)))
        db.execute(delete(Cart).where(Cart.user_id == user_id))
        db.execute(delete(User).where(User.id == user_id))


@pytest.fixture
def api_user_ids():
    created = []
    try:
        yield created
    finally:
        for user_id in created:
            cleanup_owner(user_id)


@pytest.fixture
def live_mcp_url():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        config = uvicorn.Config(app, log_level="warning")
        server = uvicorn.Server(config)
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()

        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if not thread.is_alive() or time.monotonic() >= deadline:
                    raise RuntimeError("MCP test server failed to start")
                time.sleep(0.05)

            yield f"http://127.0.0.1:{port}/mcp"
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive()
