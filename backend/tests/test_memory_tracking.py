import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app import agent, cart, checkout, orders, preferences, order_routes
from app.conversation import Conversation
from app.preference_dialogue import handle_memory
from app.db import SessionLocal
from app.main import app
from app.models import Cart, Dish, Order, User
from app.security import create_access_token
from test_mcp_orders import call, client_for, reject


def purchase(db, owner):
    cart.add_cart_item(db, owner, "D0001", 1)
    cart.add_cart_item(db, owner, "D0005", 1)
    preview = checkout.preview_order(db, owner)
    return orders.place_order(db, owner, preview.confirmation_id).order_id


def test_revalidation(db_session):
    db = db_session
    user = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db.add(user)
    db.flush()
    oid = purchase(db, user.id)
    order = db.get(Order, oid)
    assert not preferences.completed(db, user.id)
    order.placed_at -= timedelta(minutes=4)
    dish = db.get(Dish, "D0001")
    basket = db.query(Cart).filter_by(user_id=user.id).one()
    dish.price += 10
    result = preferences.preferences(db, user, "last", False)
    assert result.total == 639 and result.purchased[0].unit_price == 343
    dish.allergens = ["soy"]
    dish.jain_friendly = False
    for target, field, value in [
        (user, "allergens", ["soy"]), (user, "diet", "jain"), (user, "city", "Pune"),
        (user, "default_budget", 638), (basket, "current_allergens", ["soy"]),
        (basket, "current_budget", 638), (dish.restaurant, "is_open", False),
    ]:
        old = getattr(target, field)
        setattr(target, field, value)
        assert not preferences.preferences(db, user, "recommend", False).current
        setattr(target, field, old)
    basket.current_budget = 639
    basket.budget_under = True
    with pytest.raises(cart.CartBudgetExceeded):
        preferences.repeat_order(db, user.id, oid)
    assert not cart.get_cart(db, user.id).items


def test_rank_recent_ties_and_frequency():
    def receipt(name):
        return SimpleNamespace(restaurant_id=name, items=[SimpleNamespace(dish_id=name, quantity=1)])
    a, b = receipt("a"), receipt("b")
    assert preferences.rank([a, b], "usual")[0] == (a, 1)
    assert preferences.rank([a, b, b], "usual")[0] == (b, 2)
    assert preferences.rank([a, b, b], "last")[0] == (a, 1)


def test_owner_memory(live_mcp_url, committed_cart_owner, second_cart_owner, monkeypatch):
    owner = committed_cart_owner
    token = create_access_token(owner)
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    with SessionLocal() as db:
        ids = [purchase(db, owner) for _ in range(3)]
        orders.cancel_order(db, owner, ids[-1])
        for oid in ids[:2]:
            db.get(Order, oid).placed_at = datetime(2024, 1, oid % 20 + 1, 14, tzinfo=UTC)
        db.commit()

    async def run():
        async with client_for(live_mcp_url, second_cart_owner) as other:
            assert not (await call(other, "get_preferences", mode="last"))["order_id"]
            await reject(other, "update_cart", action="repeat", order_id=ids[0])
        async with client_for(live_mcp_url, owner) as client:
            await reject(client, "update_cart", action="repeat", order_id=ids[-1])
            data = await call(client, "get_preferences", mode="restaurants")
            assert data["frequency"] == 2
        assert "2 delivered orders" in await agent.run_turn("Do I have any favourite restaurants?", token)
        assert "2 times" in await agent.run_turn("Recommend something based on my previous orders.", token)
        assert [d["id"] for d in agent.sessions.sessions[owner, "default"].choices] == ["D0001", "D0005"]
        assert "last delivered" in await agent.run_turn("What did I order last time?", token)
        assert "2 times" in await agent.run_turn("Order my usual dinner.", token)
        assert "existing cart" in await agent.run_turn("Repeat my last order", token)
        assert "preview" in await agent.run_turn("yes", token)
        assert "Order preview" in await agent.run_turn("checkout", token)
        with SessionLocal() as db:
            assert len(orders.get_order_history(db, owner)) == 3
            assert cart.get_cart(db, owner).total == 629

    asyncio.run(run())


def test_status_access_and_terminal(committed_cart_owner, second_cart_owner):
    with SessionLocal() as db:
        oid = purchase(db, committed_cart_owner)
        orders.cancel_order(db, committed_cart_owner, oid)
    path = f"/api/orders/{oid}/events"
    def headers(owner):
        return {"Authorization": "Bearer " + create_access_token(owner)}
    with TestClient(app) as client:
        assert client.get(path).status_code == 401
        assert client.get(path, headers=headers(second_cart_owner)).status_code == 404
        for _ in range(2):
            response = client.get(path, headers=headers(committed_cart_owner))
            assert response.status_code == 200
            assert response.text.count("CANCELLED") == 1 and "event: done" in response.text


def test_transitions_and_cleanup(monkeypatch):
    now = datetime.now(UTC)
    order = SimpleNamespace(placed_at=now, cancelled_at=None)
    def sample(seconds):
        return {"status": orders.get_order_status(order, now + timedelta(seconds=seconds)), "order_id": 1}
    snapshots = iter(map(sample, [2, 30, 60, 90, 120]))
    monkeypatch.setattr(order_routes, "status_snapshot", lambda *_: next(snapshots))
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())

    async def run():
        stream = order_routes.status_events(create_access_token(1), 1, sample(0))
        events = [e async for e in stream]
        assert [json.loads(e.split("data: ")[1])["status"] for e in events if "order_status" in e] == [
            "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
        assert "done" in events[-1]
        stream = order_routes.status_events(create_access_token(1), 1, sample(0))
        await anext(stream)
        await stream.aclose()
        assert stream.ag_frame is None
    asyncio.run(run())


@pytest.mark.parametrize("request_text", ["Order my usual", "order my usual dinner"])
def test_no_weak_inference_or_write(request_text):
    async def run():
        state = Conversation()
        call_tool = AsyncMock(return_value={"order_id": None})
        text = request_text.lower()
        assert "no delivered" in await handle_memory(text, state, call_tool)
        call_tool.return_value = {"order_id": 4, "frequency": 1, "restaurant": "Cafe"}
        assert "No repeated" in await handle_memory(text, state, call_tool)
        assert "repeated visits" in await handle_memory("my favourite restaurants", state, call_tool)
        state.pending = {"allergens": ["nuts"]}
        assert "resolve" in await handle_memory(text, state, call_tool)
        assert [entry.args[0] for entry in call_tool.await_args_list] == ["get_preferences"] * 3
    asyncio.run(run())
