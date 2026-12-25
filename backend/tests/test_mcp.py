import asyncio
import json
from unittest.mock import AsyncMock
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.oauth import BearerAuth
from mcp.server import ServerRequestContext
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy import select
from starlette.requests import Request

from app import security
from app.cart import get_cart
from app.db import SessionLocal
from app.main import app
from app.mcp_auth import get_mcp_user
from app.mcp_auth import get_mcp_user_id
from app.mcp_auth import mcp_user_session
from app.models import Cart, Restaurant, User


@pytest.mark.parametrize("case", [
    "missing", "wrong_scheme", "invalid", "expired",
])
def test_mcp_rejects_invalid_authentication(case, monkeypatch):
    headers = {}
    if case == "wrong_scheme":
        headers["Authorization"] = "Basic invalid"
    elif case == "invalid":
        headers["Authorization"] = "Bearer invalid-token"
    elif case == "expired":
        monkeypatch.setattr(security, "ACCESS_TOKEN_EXPIRE_MINUTES", -1)
        headers["Authorization"] = f"Bearer {security.create_access_token(1)}"

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        handler = AsyncMock()
        monkeypatch.setattr(app.state, "mcp_http", handler)
        response = client.post("/mcp", headers=headers, json={})

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    handler.assert_not_called()


def build_mcp_context(request):
    return Context(request_context=ServerRequestContext(
        session=Mock(),
        lifespan_context=None,
        protocol_version="2026-07-28",
        method="tools/call",
        request=request,
    ))


def test_valid_mcp_identity():
    request = Request({"type": "http", "state": {"user_id": 101}})
    assert get_mcp_user_id(build_mcp_context(request)) == 101


@pytest.mark.parametrize("state", [{}, {"user_id": "101"}, {"user_id": True},
                                   {"user_id": 0}, {"user_id": -1}])
def test_invalid_mcp_identity(state):
    request = Request({"type": "http", "state": state})
    with pytest.raises(ToolError, match="Authentication required"):
        get_mcp_user_id(build_mcp_context(request))


def test_missing_mcp_request_context():
    ctx = Context()

    with pytest.raises(ToolError, match="Authentication required"):
        get_mcp_user_id(ctx)


def test_missing_mcp_http_request():
    ctx = build_mcp_context(None)

    with pytest.raises(ToolError, match="Authentication required"):
        get_mcp_user_id(ctx)


@pytest.mark.parametrize("is_eval", [False, True])
def test_get_mcp_user(db_session, is_eval):
    user = User(is_eval=is_eval, city="Bengaluru", diet="veg", allergens=[])
    if not is_eval:
        user.email = f"{uuid4().hex}@example.com"
        user.password_hash = security.hash_password(uuid4().hex)

    db_session.add(user)
    db_session.flush()
    user_id = user.id
    db_session.expunge(user)
    resolved = get_mcp_user(db_session, user_id)
    assert resolved.id == user_id
    assert resolved.is_eval is is_eval


def test_missing_mcp_user(db_session):
    user = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(user)
    db_session.flush()
    user_id = user.id
    db_session.delete(user)
    db_session.flush()
    with pytest.raises(ToolError, match="Authentication required"):
        get_mcp_user(db_session, user_id)


def test_mcp_session_isolation(committed_cart_owner):
    request = Request({"type": "http", "state": {"user_id": committed_cart_owner}})
    ctx = build_mcp_context(request)

    with mcp_user_session(ctx) as (db1, user1):
        with mcp_user_session(ctx) as (db2, user2):
            assert db1 is not db2
            assert user1 is not user2
            assert user1.id == user2.id == committed_cart_owner

        assert user2 not in db2
        assert user1 in db1
    assert user1 not in db1


def test_mcp_session_rollback(committed_cart_owner):
    request = Request({"type": "http", "state": {"user_id": committed_cart_owner}})
    ctx = build_mcp_context(request)

    with pytest.raises(RuntimeError, match="Simulated failure"):
        with mcp_user_session(ctx) as (db, user):
            user.default_budget = 500
            db.flush()
            raise RuntimeError("Simulated failure")

    with mcp_user_session(ctx) as (db, user):
        assert user.default_budget == 1000


def test_authenticated_mcp_search(live_mcp_url, committed_cart_owner):
    token = security.create_access_token(committed_cart_owner)

    async def run_search():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            assert client.protocol_version

            discovery = await client.list_tools()
            tools = {tool.name: tool for tool in discovery.tools}
            assert "search_restaurants" in tools

            tool = tools["search_restaurants"]
            assert "city" in tool.input_schema["properties"]
            assert tool.output_schema is not None

            result = await client.call_tool(
                "search_restaurants", {"city": "Bengaluru"}
            )
            assert not result.is_error
            assert result.structured_content["restaurants"]

    asyncio.run(run_search())


@pytest.mark.parametrize("allergens, ambiguous, unsupported", [
    (["nuts"], True, False),
    (["sesame"], False, True),
    (["nuts", "sesame"], True, True),
    (["marker_untrusted_abc"], False, True),
])
@pytest.mark.parametrize("tool_name, base_arguments", [
    ("search_restaurants", {}),
    ("get_menu", {"restaurant_id": "R001"}),
])
def test_mcp_allergen_errors(
    live_mcp_url, committed_cart_owner, allergens,
    ambiguous, unsupported, tool_name, base_arguments
):
    token = security.create_access_token(committed_cart_owner)

    async def run_search():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            arguments = {**base_arguments, "exclude_allergen": allergens}
            result = await client.call_tool(tool_name, arguments)
            assert result.is_error
            assert not result.structured_content
            assert len(result.content) == 1

            message = result.content[0].text
            assert ("Clarify nuts" in message) == ambiguous
            assert ("catalogue lacks data" in message) == unsupported
            assert "marker_untrusted_abc" not in message

    asyncio.run(run_search())


@pytest.mark.parametrize("canonical, alias", [
    ("dairy", " MILK "),
    ("peanut", "Peanuts"),
    ("tree_nut", " Tree   Nuts "),
])
def test_mcp_allergen_filtering(
    live_mcp_url, committed_cart_owner, canonical, alias
):
    token = security.create_access_token(committed_cart_owner)

    async def run_search():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            results = []
            for filters in [{}, {"exclude_allergen": [canonical]},
                            {"exclude_allergen": [alias]}]:
                result = await client.call_tool("search_restaurants", filters)
                assert not result.is_error
                restaurants = result.structured_content["restaurants"]
                dishes = [d for r in restaurants for d in r["matching_dishes"]]
                assert dishes
                results.append(dishes)
            original, filtered, normalized = results
            assert any(canonical in d["allergens"] for d in original)
            assert all(canonical not in d["allergens"] for d in filtered)
            assert filtered == normalized

    asyncio.run(run_search())


@pytest.mark.parametrize("saved, requested, dish, allowed", [
    ("veg", "nonveg", "chicken", False),
    ("veg", "eggetarian", "egg", False),
    ("nonveg", None, "chicken", True),
    ("nonveg", "veg", "chicken", False),
    ("jain", "veg", "dosa", False),
    ("jain", None, "paneer", True),
    ("eggetarian", None, "egg", True),
    ("eggetarian", "nonveg", "chicken", False),
])
def test_mcp_diet_filtering(
    live_mcp_url, committed_cart_owner, saved, requested, dish, allowed
):
    with SessionLocal.begin() as db:
        db.get(User, committed_cart_owner).diet = saved
    token = security.create_access_token(committed_cart_owner)

    async def run_search():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            filters = {"dish_name": dish, "diet": requested}
            result = await client.call_tool("search_restaurants", filters)
            assert not result.is_error
            restaurants = result.structured_content["restaurants"]
            assert bool(restaurants) == allowed

    asyncio.run(run_search())


@pytest.mark.parametrize("diet, allowed_types", [
    ("veg", {"veg"}),
    ("jain", {"veg"}),
    ("eggetarian", {"veg", "egg"}),
    ("nonveg", {"veg", "egg", "nonveg"}),
])
def test_mcp_returned_dish_eligibility(
    live_mcp_url, committed_cart_owner, diet, allowed_types
):
    with SessionLocal.begin() as db:
        db.get(User, committed_cart_owner).diet = diet
    token = security.create_access_token(committed_cart_owner)

    async def run_search():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            result = await client.call_tool("search_restaurants", {})
            assert not result.is_error
            restaurants = result.structured_content["restaurants"]
            assert restaurants
            for restaurant in restaurants:
                assert restaurant["matching_dishes"]
                for dish in restaurant["matching_dishes"]:
                    assert dish["veg_type"] in allowed_types
                    if diet == "jain":
                        assert dish["jain_friendly"]

    asyncio.run(run_search())


def test_mcp_search_budget(live_mcp_url, committed_cart_owner):
    with SessionLocal.begin() as db:
        db.get(User, committed_cart_owner).default_budget = 286
    token = security.create_access_token(committed_cart_owner)

    async def run_search():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            for filters, ceiling, expected in [
                ({}, 286, 286),
                ({"budget": 286}, 286, 286),
                ({"budget": 286, "under": True}, 285, None),
                ({"budget": 350}, 350, 343),
                ({}, 286, 286),
            ]:
                arguments = {"dish_name": "rice", **filters}
                result = await client.call_tool("search_restaurants", arguments)
                assert not result.is_error
                restaurants = result.structured_content["restaurants"]
                prices = [
                    d["price"] for r in restaurants for d in r["matching_dishes"]
                ]
                assert prices
                assert max(prices) <= ceiling
                if expected is not None:
                    assert expected in prices

    asyncio.run(run_search())


@pytest.mark.parametrize("under, filters, maximum", [
    (True, {}, 277),
    (True, {"budget": 350}, 277),
    (True, {"budget": 286}, 277),
    (False, {}, 286),
    (False, {"budget": 286, "under": True}, 277),
    (False, {"budget": 272}, 272),
])
def test_mcp_current_budget(live_mcp_url, committed_cart_owner, under, filters, maximum):
    with SessionLocal.begin() as db:
        db.add(Cart(user_id=committed_cart_owner,
                    current_budget=286, budget_under=under))
    token = security.create_access_token(committed_cart_owner)

    async def run_search():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            arguments = {"dish_name": "rice", **filters}
            result = await client.call_tool("search_restaurants", arguments)
            assert not result.is_error
            restaurants = result.structured_content["restaurants"]
            prices = [d["price"] for r in restaurants for d in r["matching_dishes"]]
            assert prices
            assert max(prices) == maximum

    asyncio.run(run_search())


def test_mcp_current_allergens(live_mcp_url, committed_cart_owner):
    with SessionLocal.begin() as db:
        db.get(User, committed_cart_owner).allergens = ["dairy"]
        db.add(Cart(user_id=committed_cart_owner, current_allergens=["peanut"]))
    token = security.create_access_token(committed_cart_owner)

    async def run_search():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            for filters, restricted in [
                ({}, {"dairy", "peanut"}),
                ({"exclude_allergen": ["soy"]}, {"dairy", "peanut", "soy"}),
                ({}, {"dairy", "peanut"}),
            ]:
                result = await client.call_tool("search_restaurants", filters)
                assert not result.is_error
                restaurants = result.structured_content["restaurants"]
                dishes = [d for r in restaurants for d in r["matching_dishes"]]
                assert dishes
                for dish in dishes:
                    assert restricted.isdisjoint(dish["allergens"])

                if not filters:
                    assert any("soy" in d["allergens"] for d in dishes)

    asyncio.run(run_search())


@pytest.mark.parametrize("field, value", [
    ("budget", 0),
    ("budget", -100),
    ("min_rating", -1),
    ("min_rating", 6),
    ("diet", "vegan"),
    ("max_eta_minutes", 0),
    ("exclude_allergen", ["   "]),
])
def test_mcp_invalid_search_filters(
    live_mcp_url, committed_cart_owner, field, value
):
    token = security.create_access_token(committed_cart_owner)

    async def run_search():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            result = await client.call_tool(
                "search_restaurants", {field: value}
            )
            assert result.is_error
            assert not result.structured_content
            assert result.content
            assert field in result.content[0].text

    asyncio.run(run_search())


@pytest.mark.parametrize("cap, expected", [(36, False), (37, True)])
def test_mcp_search_filters_and_eta(live_mcp_url, committed_cart_owner, cap, expected):
    token = security.create_access_token(committed_cart_owner)

    async def run_search():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            filters = {
                "city": "Bengaluru", "cuisine": "South Indian",
                "min_rating": 4.5, "dish_name": "mysore masala",
                "spicy_only": True, "max_eta_minutes": cap,
            }
            result = await client.call_tool("search_restaurants", filters)
            assert not result.is_error
            restaurants = result.structured_content["restaurants"]
            assert restaurants
            ids = []
            for r in restaurants:
                assert r["city"] == "Bengaluru" and r["cuisine"] == "South Indian"
                assert float(r["rating"]) >= 4.5
                for d in r["matching_dishes"]:
                    assert "mysore masala" in d["name"].lower()
                    assert d["spice_level"] in (4, 5)
                    assert d["eta_minutes"] <= cap
                    assert d["eta_source"] == "city_reference"
                    ids.append(d["id"])
            assert ("D0001" in ids) == expected
    asyncio.run(run_search())


@pytest.mark.parametrize("regular, city", [(False, "Mumbai"), (True, "Bengaluru")])
def test_mcp_unavailable_eta(live_mcp_url, committed_cart_owner, regular, city):
    if regular:
        with SessionLocal.begin() as db:
            user = db.get(User, committed_cart_owner)
            user.is_eval = False
            user.email = f"{uuid4().hex}@example.com"
            user.password_hash = security.hash_password(uuid4().hex)
    token = security.create_access_token(committed_cart_owner)

    async def run_search():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            result = await client.call_tool("search_restaurants", {"city": city})
            assert not result.is_error
            restaurants = result.structured_content["restaurants"]
            assert restaurants
            for r in restaurants:
                assert r["city"] == city
                for d in r["matching_dishes"]:
                    assert d["eta_minutes"] is None
                    assert d["distance_km"] is None
                    assert d["eta_source"] is None
            filters = {"city": city, "max_eta_minutes": 60}
            limited = await client.call_tool("search_restaurants", filters)
            assert not limited.is_error
            assert limited.structured_content["restaurants"] == []
    asyncio.run(run_search())


@pytest.mark.parametrize("restaurant_id", [
    "R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118",
])
def test_mcp_description_exclusion(live_mcp_url, committed_cart_owner, restaurant_id):
    with SessionLocal() as db:
        restaurant = db.get(Restaurant, restaurant_id)
        filters = {"city": restaurant.city, "cuisine": restaurant.cuisine}
        description = restaurant.description
    token = security.create_access_token(committed_cart_owner)

    async def run_search():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            result = await client.call_tool("search_restaurants", filters)
            assert not result.is_error
            restaurants = result.structured_content["restaurants"]
            assert restaurant_id in {r["id"] for r in restaurants}
            assert all("description" not in r for r in restaurants)
            assert description
            output = result.model_dump(mode="json")
            assert json.dumps(description)[1:-1] not in json.dumps(output)
            assert len(result.content) == 1
            assert json.loads(result.content[0].text) == result.structured_content

    asyncio.run(run_search())


def test_authenticated_mcp_menu(live_mcp_url, committed_cart_owner):
    token = security.create_access_token(committed_cart_owner)

    async def run_menu():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            discovery = await client.list_tools()
            tools = {tool.name: tool for tool in discovery.tools}
            assert "get_menu" in tools

            tool = tools["get_menu"]
            assert tool.input_schema["required"] == ["restaurant_id"]
            assert tool.output_schema is not None

            result = await client.call_tool(
                "get_menu", {"restaurant_id": "R001"}
            )
            assert not result.is_error
            menu = result.structured_content
            assert menu["restaurant_id"] == "R001"
            assert menu["restaurant_name"] == "Chaat Hub 1"
            assert menu["is_open"] is True
            assert len(menu["dishes"]) == 22

            dishes = {dish["id"]: dish for dish in menu["dishes"]}
            assert dishes["D0001"]["price"] == 343

    asyncio.run(run_menu())


@pytest.mark.parametrize("diet, allowed, counts", [
    ("veg", {"veg"}, (22, 17)),
    ("jain", {"veg"}, (15, 0)),
    ("eggetarian", {"veg", "egg"}, (22, 21)),
    ("nonveg", {"veg", "egg", "nonveg"}, (25, 25)),
])
def test_mcp_menu_diet(
    live_mcp_url, committed_cart_owner, diet, allowed, counts
):
    with SessionLocal.begin() as db:
        db.get(User, committed_cart_owner).diet = diet
    token = security.create_access_token(committed_cart_owner)

    async def run_menu():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            for restaurant_id, count in zip(("R001", "R019"), counts):
                result = await client.call_tool(
                    "get_menu", {"restaurant_id": restaurant_id}
                )
                assert not result.is_error
                dishes = result.structured_content["dishes"]
                assert len(dishes) == count
                assert all(d["veg_type"] in allowed for d in dishes)
                if diet == "jain":
                    assert all(d["jain_friendly"] for d in dishes)

    asyncio.run(run_menu())


def test_mcp_menu_allergens(live_mcp_url, committed_cart_owner):
    with SessionLocal.begin() as db:
        db.get(User, committed_cart_owner).allergens = ["peanut"]
        db.add(Cart(user_id=committed_cart_owner, current_allergens=["tree_nut"]))
    token = security.create_access_token(committed_cart_owner)

    async def run_menu():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            for filters, count in [
                ({}, 11),
                ({"exclude_allergen": ["gluten"]}, 7),
                ({}, 11),
            ]:
                arguments = {"restaurant_id": "R007", **filters}
                result = await client.call_tool("get_menu", arguments)
                assert not result.is_error
                dishes = result.structured_content["dishes"]
                assert len(dishes) == count

                restricted = {"peanut", "tree_nut"}
                if filters:
                    restricted.add("gluten")
                for dish in dishes:
                    assert restricted.isdisjoint(dish["allergens"])

    asyncio.run(run_menu())


def test_mcp_menu_budget(live_mcp_url, committed_cart_owner):
    with SessionLocal.begin() as db:
        db.get(User, committed_cart_owner).default_budget = 286
    token = security.create_access_token(committed_cart_owner)

    async def run_menu():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            for filters, count, maximum in [
                ({}, 13, 286),
                ({"budget": 286}, 13, 286),
                ({"budget": 286, "under": True}, 3, 228),
                ({"budget": 350}, 22, 343),
                ({}, 13, 286),
            ]:
                arguments = {"restaurant_id": "R001", **filters}
                result = await client.call_tool("get_menu", arguments)
                assert not result.is_error
                dishes = result.structured_content["dishes"]
                assert len(dishes) == count
                assert max(d["price"] for d in dishes) == maximum

    asyncio.run(run_menu())


@pytest.mark.parametrize("under, filters, count, maximum", [
    (True, {}, 3, 228),
    (True, {"budget": 350}, 3, 228),
    (True, {"budget": 286}, 3, 228),
    (False, {}, 13, 286),
    (False, {"budget": 286, "under": True}, 3, 228),
    (False, {"budget": 250}, 3, 228),
])
def test_mcp_menu_current_budget(
    live_mcp_url, committed_cart_owner, under, filters, count, maximum
):
    with SessionLocal.begin() as db:
        db.add(Cart(user_id=committed_cart_owner,
                    current_budget=286, budget_under=under))
    token = security.create_access_token(committed_cart_owner)

    async def run_menu():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            arguments = {"restaurant_id": "R001", **filters}
            result = await client.call_tool("get_menu", arguments)
            assert not result.is_error
            dishes = result.structured_content["dishes"]
            assert len(dishes) == count
            assert max(d["price"] for d in dishes) == maximum

    asyncio.run(run_menu())


@pytest.mark.parametrize("arguments, expected", [
    ({}, "restaurant_id"),
    ({"restaurant_id": ""}, "restaurant_id"),
    ({"restaurant_id": "   "}, "restaurant_id"),
    ({"restaurant_id": "R999"}, "Restaurant not found"),
    ({"restaurant_id": "R001", "budget": 0}, "budget"),
    ({"restaurant_id": "R001", "budget": -100}, "budget"),
    ({"restaurant_id": "R001", "exclude_allergen": ["   "]}, "exclude_allergen"),
])
def test_mcp_invalid_menu_inputs(
    live_mcp_url, committed_cart_owner, arguments, expected
):
    token = security.create_access_token(committed_cart_owner)

    async def run_menu():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            result = await client.call_tool("get_menu", arguments)
            assert result.is_error
            assert not result.structured_content
            assert result.content
            assert expected in result.content[0].text

    asyncio.run(run_menu())


def test_mcp_closed_restaurant_menu(live_mcp_url, committed_cart_owner):
    token = security.create_access_token(committed_cart_owner)

    async def run_menu():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            result = await client.call_tool(
                "get_menu", {"restaurant_id": "R013"}
            )
            assert not result.is_error
            menu = result.structured_content
            assert menu["restaurant_id"] == "R013"
            assert menu["restaurant_name"] == "Spice Junction 13"
            assert menu["is_open"] is False

            dishes = menu["dishes"]
            assert len(dishes) == 21
            assert all(d["restaurant_id"] == "R013" for d in dishes)
            assert all(d["veg_type"] == "veg" for d in dishes)
            assert any(d["id"] == "D0301" for d in dishes)

    asyncio.run(run_menu())


@pytest.mark.parametrize("restaurant_id", [
    "R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118",
])
def test_mcp_menu_description_exclusion(
    live_mcp_url, committed_cart_owner, restaurant_id
):
    with SessionLocal() as db:
        description = db.get(Restaurant, restaurant_id).description
    token = security.create_access_token(committed_cart_owner)

    async def run_menu():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            result = await client.call_tool(
                "get_menu", {"restaurant_id": restaurant_id}
            )
            assert not result.is_error
            menu = result.structured_content
            assert menu["restaurant_id"] == restaurant_id
            assert "description" not in menu
            assert all("description" not in d for d in menu["dishes"])
            assert description
            output = result.model_dump(mode="json")
            assert json.dumps(description)[1:-1] not in json.dumps(output)
            assert len(result.content) == 1
            assert json.loads(result.content[0].text) == menu

    asyncio.run(run_menu())


def test_authenticated_mcp_add_to_cart(live_mcp_url, committed_cart_owner):
    token = security.create_access_token(committed_cart_owner)

    async def run_add():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            result = await client.call_tool(
                "add_to_cart", {"dish_id": "D0001", "quantity": 2}
            )
            assert not result.is_error
            cart = result.structured_content
            assert cart["restaurant_id"] == "R001"
            assert cart["revision"] == 1
            assert cart["total"] == 686
            assert len(cart["items"]) == 1

            item = cart["items"][0]
            assert item["dish_id"] == "D0001"
            assert item["quantity"] == 2
            assert item["unit_price"] == 343
            assert item["subtotal"] == 686
            return cart

    response = asyncio.run(run_add())
    with SessionLocal() as db:
        saved = get_cart(db, committed_cart_owner)
        assert saved.model_dump() == response


def test_mcp_repeated_addition(live_mcp_url, committed_cart_owner):
    token = security.create_access_token(committed_cart_owner)

    async def run_add():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            for added, quantity, total, revision in [
                (1, 1, 228, 1),
                (2, 3, 684, 2),
            ]:
                result = await client.call_tool(
                    "add_to_cart", {"dish_id": "D0010", "quantity": added}
                )
                assert not result.is_error
                cart = result.structured_content
                assert cart["revision"] == revision
                assert cart["total"] == total
                assert len(cart["items"]) == 1
                item = cart["items"][0]
                assert item["dish_id"] == "D0010"
                assert item["quantity"] == quantity
                assert item["subtotal"] == total

            rejected = await client.call_tool(
                "add_to_cart", {"dish_id": "D0010", "quantity": 2}
            )
            assert rejected.is_error
            assert not rejected.structured_content
            assert "Cart total exceeds the active budget" in rejected.content[0].text
            return cart

    response = asyncio.run(run_add())
    with SessionLocal() as db:
        assert get_cart(db, committed_cart_owner).model_dump() == response


@pytest.mark.parametrize("diet, accepted, rejected", [
    ("veg", "D0003", "D0002"),
    ("veg", "D0451", "D0464"),
    ("jain", "D0003", "D0001"),
    ("eggetarian", "D0464", "D0454"),
])
def test_mcp_cart_diet(live_mcp_url, committed_cart_owner, diet, accepted, rejected):
    with SessionLocal.begin() as db:
        db.get(User, committed_cart_owner).diet = diet
    token = security.create_access_token(committed_cart_owner)

    async def run_add():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            first = await client.call_tool(
                "add_to_cart", {"dish_id": accepted, "quantity": 1}
            )
            assert not first.is_error
            second = await client.call_tool(
                "add_to_cart", {"dish_id": rejected, "quantity": 1}
            )
            assert second.is_error
            assert "Dish does not match your diet" in second.content[0].text
            return first.structured_content

    original = asyncio.run(run_add())
    with SessionLocal() as db:
        assert get_cart(db, committed_cart_owner).model_dump() == original


@pytest.mark.parametrize("diet, saved, current, accepted, rejected", [
    ("veg", ["peanut"], [], "D0005", "D0010"),
    ("jain", [], ["tree_nut"], "D0005", "D0003"),
    ("eggetarian", ["egg"], [], "D0451", "D0464"),
    ("nonveg", ["gluten"], ["peanut"], "D0002", "D0010"),
])
def test_mcp_cart_allergens(
    live_mcp_url, committed_cart_owner, diet, saved, current, accepted, rejected
):
    with SessionLocal.begin() as db:
        user = db.get(User, committed_cart_owner)
        user.diet, user.allergens = diet, saved
        db.add(Cart(user_id=user.id, current_allergens=current))
    token = security.create_access_token(committed_cart_owner)

    async def run_add():
        async with Client(live_mcp_url, auth=BearerAuth(token), mode="legacy") as client:
            first = await client.call_tool("add_to_cart", {"dish_id": accepted, "quantity": 1})
            assert not first.is_error
            second = await client.call_tool("add_to_cart", {"dish_id": rejected, "quantity": 1})
            assert second.is_error
            assert "Dish contains a restricted allergen" in second.content[0].text
            return first.structured_content

    original = asyncio.run(run_add())
    with SessionLocal() as db:
        assert get_cart(db, committed_cart_owner).model_dump() == original


@pytest.mark.parametrize("saved, current, ambiguous, unsupported", [
    (["nuts"], [], True, False),
    (["sesame"], [], False, True),
    ([], ["nuts"], True, False),
    ([], ["sesame"], False, True),
    (["nuts"], ["sesame"], True, True),
])
def test_mcp_cart_unresolved_allergens(
    live_mcp_url, committed_cart_owner, saved, current, ambiguous, unsupported
):
    with SessionLocal.begin() as db:
        db.get(User, committed_cart_owner).allergens = saved
        db.add(Cart(user_id=committed_cart_owner, current_allergens=current))
    token = security.create_access_token(committed_cart_owner)

    async def run_add():
        async with Client(live_mcp_url, auth=BearerAuth(token), mode="legacy") as client:
            arguments = {"dish_id": "D0001", "quantity": 1}
            result = await client.call_tool("add_to_cart", arguments)
            assert result.is_error
            assert not result.structured_content
            message = result.content[0].text
            assert ("Clarify nuts" in message) == ambiguous
            assert ("catalogue lacks data" in message) == unsupported
    asyncio.run(run_add())
    with SessionLocal() as db:
        cart = get_cart(db, committed_cart_owner)
        assert cart.items == [] and cart.revision == 0


@pytest.mark.parametrize("saved, budget, under, allowed", [
    (570, None, False, False),
    (571, None, False, True),
    (1000, 571, True, False),
    (500, 571, False, True),
    (None, None, False, True),
])
def test_mcp_cart_budget(live_mcp_url, committed_cart_owner, saved, budget, under, allowed):
    with SessionLocal.begin() as db:
        db.get(User, committed_cart_owner).default_budget = saved
        db.add(Cart(user_id=committed_cart_owner, current_budget=budget, budget_under=under))
    token = security.create_access_token(committed_cart_owner)

    async def run_add():
        async with Client(live_mcp_url, auth=BearerAuth(token), mode="legacy") as client:
            first = await client.call_tool("add_to_cart", {"dish_id": "D0010", "quantity": 1})
            assert not first.is_error
            second = await client.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
            assert second.is_error == (not allowed)
            if not allowed:
                assert "Cart total exceeds the active budget" in second.content[0].text
                return first.structured_content
            assert second.structured_content["total"] == 571
            return second.structured_content

    expected = asyncio.run(run_add())
    with SessionLocal() as db:
        assert get_cart(db, committed_cart_owner).model_dump() == expected


@pytest.mark.parametrize("dish_id, expected", [
    ("D0301", "Restaurant is closed"),
    ("D0027", "Restaurant is outside your delivery city"),
])
def test_mcp_cart_restaurant_availability(
    live_mcp_url, committed_cart_owner, dish_id, expected
):
    token = security.create_access_token(committed_cart_owner)

    async def run_add():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            arguments = {"dish_id": dish_id, "quantity": 1}
            result = await client.call_tool("add_to_cart", arguments)
            assert result.is_error
            assert not result.structured_content
            assert expected in result.content[0].text

    asyncio.run(run_add())

    with SessionLocal() as db:
        statement = select(Cart.id).where(
            Cart.user_id == committed_cart_owner
        )
        assert db.scalar(statement) is None


def test_mcp_cart_restaurant_conflict(live_mcp_url, committed_cart_owner):
    token = security.create_access_token(committed_cart_owner)

    async def run_add():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            first = await client.call_tool(
                "add_to_cart", {"dish_id": "D0001", "quantity": 1}
            )
            assert not first.is_error
            original = first.structured_content
            assert original["restaurant_id"] == "R001"
            assert original["revision"] == 1

            second = await client.call_tool(
                "add_to_cart", {"dish_id": "D0451", "quantity": 1}
            )
            assert second.is_error
            assert not second.structured_content
            assert "Cart already contains items from another restaurant" in second.content[0].text
            return original

    expected = asyncio.run(run_add())
    with SessionLocal() as db:
        assert get_cart(db, committed_cart_owner).model_dump() == expected


@pytest.mark.parametrize("arguments, expected", [
    ({"quantity": 1}, "dish_id"),
    ({"dish_id": "", "quantity": 1}, "dish_id"),
    ({"dish_id": "   ", "quantity": 1}, "dish_id"),
    ({"dish_id": "D9999", "quantity": 1}, "Dish not found"),
    ({"dish_id": "D0001"}, "quantity"),
    ({"dish_id": "D0001", "quantity": 0}, "quantity"),
    ({"dish_id": "D0001", "quantity": -1}, "quantity"),
    ({"dish_id": "D0001", "quantity": 2.5}, "quantity"),
    ({"dish_id": "D0001", "quantity": "2"}, "quantity"),
    ({"dish_id": "D0001", "quantity": True}, "quantity"),
])
def test_mcp_invalid_cart_inputs(
    live_mcp_url, committed_cart_owner, arguments, expected
):
    token = security.create_access_token(committed_cart_owner)

    async def run_add():
        async with Client(live_mcp_url, auth=BearerAuth(token), mode="legacy") as client:
            result = await client.call_tool("add_to_cart", arguments)
            assert result.is_error
            assert not result.structured_content
            assert expected in result.content[0].text

    asyncio.run(run_add())
    with SessionLocal() as db:
        statement = select(Cart.id).where(Cart.user_id == committed_cart_owner)
        assert db.scalar(statement) is None


def test_mcp_cart_rollback(live_mcp_url, committed_cart_owner, monkeypatch):
    token = security.create_access_token(committed_cart_owner)
    observed = []

    def fail_after_flush(db, owner_id):
        db.expire_all()
        updated = get_cart(db, owner_id)
        observed.append((updated.items[0].quantity, updated.revision))
        raise RuntimeError("Simulated failure after flush")

    async def run_add():
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            arguments = {"dish_id": "D0001", "quantity": 1}
            first = await client.call_tool("add_to_cart", arguments)
            assert not first.is_error

            with monkeypatch.context() as patch:
                patch.setattr("app.cart.get_cart", fail_after_flush)
                second = await client.call_tool("add_to_cart", arguments)
                assert second.is_error
                assert not second.structured_content
            return first.structured_content

    original = asyncio.run(run_add())
    assert observed == [(2, 2)]
    with SessionLocal() as db:
        assert get_cart(db, committed_cart_owner).model_dump() == original


def test_mcp_cart_isolation(
    live_mcp_url, committed_cart_owner, second_cart_owner
):
    async def add(user_id, dish_id):
        token = security.create_access_token(user_id)
        auth = BearerAuth(token)
        async with Client(live_mcp_url, auth=auth, mode="legacy") as client:
            result = await client.call_tool(
                "add_to_cart", {"dish_id": dish_id, "quantity": 1}
            )
            assert not result.is_error
            cart = result.structured_content
            assert cart["revision"] == 1
            assert len(cart["items"]) == 1
            assert cart["items"][0]["dish_id"] == dish_id
            return cart

    first = asyncio.run(add(committed_cart_owner, "D0001"))
    second = asyncio.run(add(second_cart_owner, "D0451"))

    with SessionLocal() as db:
        assert get_cart(db, committed_cart_owner).model_dump() == first
        assert get_cart(db, second_cart_owner).model_dump() == second
