import asyncio
import json
from http.client import HTTPConnection
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from mcp import Client
from mcp.client.oauth import BearerAuth

from app import security
from app.main import app


def post(url, path, data, headers=None):
    connection = HTTPConnection(urlsplit(url).netloc, timeout=30)
    try:
        connection.request("POST", path, json.dumps(data), {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **(headers or {}),
        })
        response = connection.getresponse()
        return response.status, response.headers, response.read()
    finally:
        connection.close()


def eval_token(url, created):
    status, _, body = post(url, "/api/eval/token", {
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500,
    })
    assert status == 200
    payload = json.loads(body)
    assert set(payload) == {"token"}
    token = payload["token"]
    owner = security.verify_access_token(token)
    assert owner is not None
    created.append(owner)
    return token


def login_token(url, created):
    credentials = {"email": f"{uuid4().hex}@example.com", "password": uuid4().hex}
    status, _, body = post(url, "/api/auth/register", {
        **credentials, "diet": "veg", "allergens": [], "city": "Bengaluru",
        "address": "Test address", "default_budget": 500,
    })
    assert status == 201
    created.append(json.loads(body)["id"])
    status, _, body = post(url, "/api/auth/login", credentials)
    assert status == 200
    token = json.loads(body)["token"]
    assert security.verify_access_token(token) == created[-1]
    return token


def test_exact_mcp_auth(live_mcp_url, monkeypatch, committed_cart_owner):
    assert urlsplit(live_mcp_url).path == "/mcp"
    token = security.create_access_token(committed_cart_owner)
    monkeypatch.setattr(security, "ACCESS_TOKEN_EXPIRE_MINUTES", -1)
    expired = security.create_access_token(committed_cart_owner)
    message = {"jsonrpc": "2.0", "method": "tools/list", "id": 1}
    for bearer in (None, "invalid", expired):
        auth = {"Authorization": f"Bearer {bearer}"} if bearer else {}
        status, headers, body = post(live_mcp_url, "/mcp", message, auth)
        assert status == 401 and headers["WWW-Authenticate"] == "Bearer"
        assert json.loads(body) == {"detail": "Invalid or missing authentication token"}
    status, _, body = post(live_mcp_url, "/mcp", message, {"Authorization": f"Bearer {token}"})
    assert status == 200
    assert len(json.loads(body)["result"]["tools"]) == 10


def test_public_mcp_host(monkeypatch):
    monkeypatch.setenv("MCP_PUBLIC_HOST", "twiggy.example.com")
    headers = {"Authorization": f"Bearer {security.create_access_token(1)}",
               "Accept": "application/json, text/event-stream"}
    message = {"jsonrpc": "2.0", "method": "tools/list", "id": 1}
    with TestClient(app, base_url="https://twiggy.example.com", headers=headers) as client:
        response = client.post("/mcp", json=message, headers={"Origin": "https://twiggy.example.com"})
        assert response.status_code == 200 and not response.history
        assert client.post("/mcp", json=message, headers={"Host": "other.example.com"}).status_code == 421
        assert client.post("/mcp", json=message, headers={"Origin": "https://other.example.com"}).status_code == 403


def test_concurrent_token_isolation(live_mcp_url, api_user_ids):
    tokens = [eval_token(live_mcp_url, api_user_ids), eval_token(live_mcp_url, api_user_ids),
              login_token(live_mcp_url, api_user_ids)]
    assert len(set(api_user_ids)) == 3

    async def run():
        ready = asyncio.Barrier(3)

        async def order(token, dish):
            async with Client(live_mcp_url, auth=BearerAuth(token), mode="legacy") as client:
                await asyncio.wait_for(ready.wait(), timeout=30)
                added = await client.call_tool("add_to_cart", {"dish_id": dish, "quantity": 1})
                assert not added.is_error
                await asyncio.wait_for(ready.wait(), timeout=30)
                cart = await client.call_tool("view_cart", {})
                assert not cart.is_error
                assert [item["dish_id"] for item in cart.structured_content["items"]] == [dish]
                assert cart.structured_content["revision"] == 1

        async with asyncio.TaskGroup() as group:
            for token, dish in zip(tokens, ("D0001", "D0451", "D0003"), strict=True):
                group.create_task(order(token, dish))

    asyncio.run(run())


REQUIRED = {
    "search_restaurants": set(), "get_menu": {"restaurant_id"},
    "add_to_cart": {"dish_id", "quantity"}, "view_cart": set(),
    "update_cart": {"action"}, "preview_order": set(),
    "place_order": {"confirmation_id"}, "track_order": {"order_id"},
    "cancel_order": {"order_id"}, "get_preferences": {"mode"},
}


def test_eval_order_protocol(live_mcp_url, api_user_ids):
    token = eval_token(live_mcp_url, api_user_ids)

    async def run():
        async with Client(live_mcp_url, auth=BearerAuth(token), mode="legacy") as client:
            assert client.protocol_version
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert set(tools) == set(REQUIRED)
            for name, tool in tools.items():
                assert tool.description
                assert set(tool.input_schema.get("required", [])) == REQUIRED[name]
                assert not {"ctx", "user_id", "token"} & tool.input_schema["properties"].keys()
                for schema in (tool.input_schema, tool.output_schema):
                    assert schema["type"] == "object"
                    Draft202012Validator.check_schema(schema)

            async def call(name, **args):
                Draft202012Validator(tools[name].input_schema).validate(args)
                response = await client.call_tool(name, args)
                assert not response.is_error
                data = response.structured_content
                Draft202012Validator(tools[name].output_schema).validate(data)
                raw = response.model_dump_json()
                assert token not in raw
                for key in ("password_hash", "user_id", "description", "preview_snapshot"):
                    assert key not in raw
                return data

            for name, args in (("place_order", {"confirmation_id": "bad-reference"}),
                               ("track_order", {"order_id": -1}), ("cancel_order", {})):
                error = await client.call_tool(name, args)
                assert error.is_error and not error.structured_content
                assert "bad-reference" not in error.content[0].text
                assert "Traceback" not in error.content[0].text

            found = await call("search_restaurants", city="Bengaluru", budget=250)
            restaurant = found["restaurants"][0]
            menu = await call("get_menu", restaurant_id=restaurant["id"], budget=250)
            dish = menu["dishes"][0]
            assert dish["id"] in {item["id"] for item in restaurant["matching_dishes"]}
            await call("add_to_cart", dish_id=dish["id"], quantity=1)
            await call("update_cart", action="set_quantity", dish_id=dish["id"], quantity=2)
            cart = await call("view_cart")
            assert cart["total"] == 2 * dish["price"]
            preview = await call("preview_order")
            assert preview["items"] == cart["items"]
            placed = await call("place_order", confirmation_id=preview["confirmation_id"])
            order = placed["result"]
            assert order["status"] == "PLACED" and order["total"] == cart["total"]
            detail = await call("track_order", order_id=order["order_id"])
            assert detail["items"] == cart["items"]
            cancelled = await call("cancel_order", order_id=order["order_id"])
            assert cancelled["status"] == "CANCELLED"

    asyncio.run(run())
