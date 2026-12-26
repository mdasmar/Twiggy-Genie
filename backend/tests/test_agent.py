import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import agent, genie_mcp, llm
from app.security import create_access_token


def reply(*requests, text=None):
    calls = [{"id": ref, "type": "function", "function": {
        "name": name, "arguments": json.dumps(args),
    }} for ref, name, args in requests]
    return llm.validate_response(llm.litellm.ModelResponse(choices=[{
        "index": 0, "finish_reason": "tool_calls" if calls else "stop",
        "message": {"role": "assistant", "content": text, "tool_calls": calls or None},
    }]))


@pytest.mark.parametrize("url", [
    "http://outside.example/mcp", "https://example.org/mcp/", "https://user@example.org/mcp",
    "https://example.org/mcp?token=unsafe", "https://example.org/mcp/mcp",
])
def test_unsafe_mcp_url(monkeypatch, url):
    monkeypatch.setenv("GENIE_MCP_URL", url)
    with pytest.raises(genie_mcp.ToolFailure):
        genie_mcp.connect("fake")


def test_real_discovery_validation(live_mcp_url, committed_cart_owner, monkeypatch):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)

    async def run():
        async with genie_mcp.connect(create_access_token(committed_cart_owner)) as client:
            tools = await genie_mcp.discover(client)
            assert set(tools) == genie_mcp.APPROVED_TOOLS
            assert len(tools) == 10
            schema = genie_mcp.definition(tools["update_cart"])["function"]["parameters"]
            assert "$ref" not in json.dumps(schema)
            assert "allergens" in json.dumps(schema)
            assert schema["additionalProperties"] is False
            for name, arguments in (
                ("view_cart", {"user_id": 1}), ("admin", {}),
                ("add_to_cart", {"dish_id": "D0001", "quantity": True}),
                ("update_cart", {"action": "set_restrictions",
                                 "restrictions": {"budget": {"amount": -1}}}),
            ):
                with pytest.raises(genie_mcp.ToolFailure):
                    await genie_mcp.execute(client, tools, name, arguments)
            with pytest.raises(genie_mcp.ToolFailure, match="diet"):
                await genie_mcp.execute(client, tools, "add_to_cart", {"dish_id": "D0002", "quantity": 1})
            cart = await genie_mcp.execute(client, tools, "view_cart", {})
            assert cart["items"] == []

    asyncio.run(run())


def test_real_sequential_calls(live_mcp_url, committed_cart_owner, monkeypatch):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    token = create_access_token(committed_cart_owner)
    add = {"dish_id": "D0001", "quantity": 1}
    records = []

    async def model(messages, tools):
        assert token not in json.dumps([messages, tools])
        assert {tool["function"]["name"] for tool in tools} == genie_mcp.APPROVED_TOOLS - {"place_order"}
        records.append(json.loads(json.dumps(messages)))
        if len(records) == 1:
            return reply(("menu", "get_menu", {"restaurant_id": "R001"}))
        if len(records) == 2:
            return reply(("add", "add_to_cart", add), ("view", "view_cart", {}))
        if len(records) == 3:
            return reply(("preview", "preview_order", {}))
        return reply(text="Cart total Rs. 343.")

    monkeypatch.setattr(llm, "generate", model)
    text = asyncio.run(agent.run_turn("Add D0001 and preview", token,
                                      approved_actions=[("add_to_cart", add)]))
    assert text == "Cart total Rs. 343."
    results = [item for item in records[-1] if item["role"] == "tool"]
    assert [r["tool_call_id"] for r in results] == ["menu", "add", "view", "preview"]
    assert json.loads(results[2]["content"])["total"] == 343
    assert "confirmation_id" not in results[-1]["content"]
    assert "description" not in results[0]["content"]


@pytest.fixture
def loop(monkeypatch):
    tool = SimpleNamespace(name="view_cart", description="Cart", input_schema={"type": "object"})
    execute = AsyncMock(return_value={"items": []})
    monkeypatch.setattr(genie_mcp, "execute", execute)

    def run(*responses, **limits):
        mock = AsyncMock(side_effect=responses)
        monkeypatch.setattr(llm, "generate", mock)
        return asyncio.run(agent._loop(None, {"view_cart": tool}, "hello", agent.Limits(**limits), ()))

    return run, execute


@pytest.mark.parametrize("name", ["place_order", "cancel_order", "add_to_cart", "update_cart", "other"])
def test_no_unapproved_actions(loop, name):
    run, execute = loop
    assert run(reply(("1", name, {})))
    execute.assert_not_awaited()


def test_loop_limits(loop):
    run, execute = loop
    assert "tool limit" in run(reply(("1", "view_cart", {}), ("2", "get_menu", {})), max_tool_calls=1)
    execute.assert_not_awaited()
    assert "step limit" in run(reply(("1", "view_cart", {})), max_iterations=1)
    assert execute.await_count == 1


def test_repeated_request(loop):
    run, execute = loop
    result = run(reply(("a", "view_cart", {})), reply(("b", "view_cart", {})))
    assert "repeated" in result
    assert execute.await_count == 1


def test_provider_error(loop):
    run, execute = loop
    assert "busy" in run(llm.GatewayError("rate_limit"))
    execute.assert_not_awaited()


def test_turn_timeout(monkeypatch, live_mcp_url, committed_cart_owner):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    monkeypatch.setenv("GENIE_TIMEOUT_SECONDS", "1")

    async def stall(*args):
        await asyncio.Event().wait()

    monkeypatch.setattr(llm, "generate", stall)
    text = asyncio.run(agent.run_turn("cart", create_access_token(committed_cart_owner)))
    assert "timed out" in text


def test_lost_mutation_response(live_mcp_url, committed_cart_owner, monkeypatch):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    token = create_access_token(committed_cart_owner)
    add = {"dish_id": "D0001", "quantity": 1}
    mock = AsyncMock(return_value=reply(("add", "add_to_cart", add)))
    monkeypatch.setattr(llm, "generate", mock)
    real_execute = genie_mcp.execute

    async def disconnect(*args):
        await real_execute(*args)
        raise ConnectionError("private transport details")

    monkeypatch.setattr(genie_mcp, "execute", disconnect)

    async def run():
        text = await agent.run_turn("Add D0001", token, approved_actions=[("add_to_cart", add)])
        assert "Check your cart" in text and "private" not in text
        async with genie_mcp.connect(token) as client:
            tools = await genie_mcp.discover(client)
            cart = await real_execute(client, tools, "view_cart", {})
            assert cart["revision"] == 1 and cart["items"][0]["quantity"] == 1

    asyncio.run(run())
    mock.assert_awaited_once()


def test_corrected_tool_error(monkeypatch):
    tool = SimpleNamespace(name="get_menu", description="Menu", input_schema={"type": "object"})
    execute = AsyncMock(side_effect=[genie_mcp.ToolFailure("Restaurant not found"), {"dishes": []}])
    monkeypatch.setattr(genie_mcp, "execute", execute)
    model = AsyncMock(side_effect=[
        reply(("a", "get_menu", {"restaurant_id": "R000"})),
        reply(("b", "get_menu", {"restaurant_id": "R001"})),
        reply(text="No matching dishes."),
    ])
    monkeypatch.setattr(llm, "generate", model)
    text = asyncio.run(agent._loop(None, {"get_menu": tool}, "menu", agent.Limits(), ()))
    assert text == "No matching dishes."
    messages = model.call_args.args[0]
    assert json.loads(messages[3]["content"]) == {"error": "Restaurant not found"}
    assert execute.await_count == 2


def test_cart_read_preserves_recommendations(monkeypatch):
    from app.conversation import Conversation

    state = Conversation()
    tools = {name: SimpleNamespace(name=name, description=name, input_schema={"type": "object"})
             for name in ("search_restaurants", "view_cart")}
    dish = {"id": "D0001", "restaurant_id": "R001", "name": "Rice", "price": 100}
    results = [{"restaurants": [{"name": "Cafe", "matching_dishes": [dish]}]},
               {"items": [], "total": 0}]
    monkeypatch.setattr(genie_mcp, "execute", AsyncMock(side_effect=results))
    monkeypatch.setattr(llm, "generate", AsyncMock(side_effect=[
        reply(("search", "search_restaurants", {})), reply(("cart", "view_cart", {})),
        reply(text="Found one")]))
    answer = asyncio.run(agent._loop(None, tools, "Find rice", agent.Limits(), (), state))
    assert "Rice" in answer and state.choices[0]["id"] == "D0001"
