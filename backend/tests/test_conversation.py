import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from app import agent, genie_mcp, llm
from app.cart_dialogue import bind_search_filters, handle_cart, parse_restrictions, resolve
from app.conversation import Conversation, ConversationStore
from app.security import create_access_token
from test_agent import reply


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(agent, "sessions", ConversationStore())
    monkeypatch.setattr(llm, "generate", AsyncMock(side_effect=AssertionError("Unexpected model call")))


@pytest.mark.parametrize("text,expected", [
    ("under 300", {"budget": {"amount": 300, "under": True}}),
    ("up to rs. 500", {"budget": {"amount": 500, "under": False}}),
    ("under \u20b9350", {"budget": {"amount": 350, "under": True}}),
    ("arrive in under 30 minutes", {}),
    ("a vegetarian dinner without dairy under 350",
     {"allergens": ["dairy"], "budget": {"amount": 350, "under": True}}),
    ("jain food, gluten free", {"allergens": ["gluten"]}),
    ("chinese food, i am allergic to soy", {"allergens": ["soy"]}),
    ("no peanuts and no eggs", {"allergens": ["peanuts", "eggs"]}),
])
def test_restrictions(text, expected):
    assert parse_restrictions(text) == expected


def test_history_keys_capacity_and_expiry():
    store = ConversationStore(capacity=2, ttl=10)
    with store.acquire(1, "a") as first:
        first.remember("first", "answer", 1)
        first.remember("last", "reply", 1)
        assert [m["content"] for m in first.history] == ["last", "reply"]
        with store.acquire(1, "b") as busy:
            assert busy is None
        with store.acquire(2, "a") as other:
            assert not other.history
    with store.acquire(1, "b") as separate:
        assert not separate.history
    assert len(store.sessions) == 2
    first.touched -= 20
    with store.acquire(1, "a") as fresh:
        assert not fresh.history


def test_ambiguous_references():
    items = [{"dish_id": "D1", "dish_name": "Paneer"},
             {"dish_id": "D2", "dish_name": "Paneer Curry"}]
    for ref in ("it", "paneer", "third"):
        with pytest.raises(genie_mcp.ToolFailure, match="Which dish"):
            resolve(ref, items)
    assert resolve("it", items, selected="D2") == items[1]
    with pytest.raises(genie_mcp.ToolFailure):
        resolve("it", items[:1], selected="D2")


def test_clarification_without_writes():
    call = AsyncMock()
    for text in ("something nice", "add the second one"):
        try:
            answer = asyncio.run(handle_cart(text, Conversation(), call))
        except genie_mcp.ToolFailure as error:
            answer = str(error)
        assert answer.count("?") == 1
    call.assert_not_awaited()
    with pytest.raises(genie_mcp.ToolFailure, match="single"):
        parse_restrictions("under 500 or up to 800")


def test_refinements():
    state = Conversation()
    dishes = [dict(id=str(i), name=f"Option {i}", price=p, spice_level=s, restaurant_id="R001")
              for i, (p, s) in enumerate([(300, 4), (250, 0), (260, 2)])]
    menu = dict(restaurant_name="Example", is_open=True, dishes=dishes)
    call = AsyncMock(return_value=menu)
    state.show(menu)
    mild = asyncio.run(handle_cart("something less spicy", state, call))
    assert "Option 2" in mild and "Option 1" not in mild and "Option 0" not in mild
    cheaper = asyncio.run(handle_cart("show cheaper options", state, call))
    assert "Option 1" in cheaper and "Option 2" not in cheaper


def test_invalid_session_never_connects():
    assert "sign in" in asyncio.run(agent.run_turn("hello", "invalid"))
    token = create_access_token(1)
    assert "identifier" in asyncio.run(agent.run_turn("hello", token, conversation_id=""))
    assert not agent.sessions.sessions


def test_real_dialogue_cart(live_mcp_url, committed_cart_owner, monkeypatch):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    token = create_access_token(committed_cart_owner)
    model = AsyncMock(side_effect=[
        reply(("m", "get_menu", {"restaurant_id": "R001"})),
        reply(text="Invented ordering"), reply(text="Which cuisine do you prefer?"),
    ])
    monkeypatch.setattr(llm, "generate", model)

    async def run():
        async def turn(text):
            return await agent.run_turn(text, token, conversation_id="meal")

        menu = await turn("Show the menu at R001")
        assert menu.startswith("1. Mysore Masala Dosa") and "2. Rava Upma" in menu
        assert "1 x Rava Upma" in await turn("Add the second one.")
        assert "2 x Rava Upma" in await turn("Make it two.")
        assert "Which dish" in await turn("Replace the Rava Upma")
        assert "2 x Mysore Masala Dosa" in await turn("the first one")
        assert "Total Rs. 686" in await turn("What is my total?")
        assert "Total Rs. 0" in await turn("Remove that.")
        assert "Which dish" in await agent.run_turn("add the first one", token, conversation_id="other")
        await turn("recommend dinner")
        history = model.call_args.args[0]
        assert any(m["content"] == "Remove that." for m in history)
        assert token not in json.dumps(history)

    asyncio.run(run())


def test_real_dialogue_restrictions(live_mcp_url, committed_cart_owner, monkeypatch):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    token = create_access_token(committed_cart_owner)

    async def run():
        async def turn(text):
            return await agent.run_turn(text, token)

        assert "saved" in await turn("no soy")
        assert "both?" in await turn("no nuts")
        assert "both?" in await turn("add D0001")
        assert "saved" in await turn("both")
        assert "saved" in await turn("under 343")
        assert "budget" in await turn("add D0001")
        assert "saved" in await turn("up to 343")
        assert "Total Rs. 343" in await turn("add D0001")
        assert "budget" in await turn("add another one")
        assert "lacks data" in await turn("no sesame")
        assert "lacks data" in await turn("add D0001")
        assert "Total Rs. 0" in await turn("remove that")
        async with genie_mcp.connect(token) as client:
            tools = await genie_mcp.discover(client)
            cart = await genie_mcp.execute(client, tools, "view_cart", {})
            assert set(cart["current_allergens"]) == {"soy", "tree_nut", "peanut"}
            assert cart["current_budget"] == 343 and not cart["budget_under"]

    asyncio.run(run())


def test_browsing_filters_do_not_edit_cart(monkeypatch):
    state = Conversation()
    call = AsyncMock()
    assert asyncio.run(handle_cart("show food under 300 without dairy", state, call)) is None
    call.assert_not_awaited()
    model = AsyncMock(side_effect=[
        reply(("search", "search_restaurants", {"budget": 900, "exclude_allergen": ["egg"]})),
        reply(text="Results"),
    ])
    execute = AsyncMock(return_value={"restaurants": []})
    monkeypatch.setattr(llm, "generate", model)
    monkeypatch.setattr(genie_mcp, "execute", execute)
    asyncio.run(agent._loop(None, {}, "show food under 300 without dairy", agent.Limits(), (), state))
    execute.assert_awaited_once_with(None, {}, "search_restaurants", {
        "budget": 300, "under": True, "exclude_allergen": ["dairy", "egg"],
    })


def test_unrequested_budget_ignored(monkeypatch):
    model = AsyncMock(side_effect=[
        reply(("search", "search_restaurants", {"budget": 5000})), reply(text="Results"),
    ])
    execute = AsyncMock(return_value={"restaurants": []})
    monkeypatch.setattr(llm, "generate", model)
    monkeypatch.setattr(genie_mcp, "execute", execute)
    asyncio.run(agent._loop(None, {}, "show dinner", agent.Limits(), (), Conversation()))
    execute.assert_awaited_once_with(None, {}, "search_restaurants", {})


def test_grouped_amount_and_conflict():
    assert parse_restrictions("under 2,000")["budget"] == {"amount": 2000, "under": True}
    assert "vegetarian or non-vegetarian" in asyncio.run(
        handle_cart("veg and nonveg", Conversation(), AsyncMock())
    )


@pytest.mark.parametrize("limit,strict", [(700, True), (300, False), (300, True)])
def test_browsing_never_raises_active_limit(limit, strict):
    state = Conversation(filters={"budget": limit, "under": strict})
    cart = {"current_budget": 300, "budget_under": True}
    call = AsyncMock()
    asyncio.run(bind_search_filters(state, call, cart))
    call.assert_not_awaited()


def test_search_restrictions_merge_on_selection():
    state = Conversation(filters={"budget": 300, "under": True, "exclude_allergen": ["soy"]})
    cart = {"current_budget": 300, "budget_under": False, "current_allergens": ["egg"]}
    call = AsyncMock()
    asyncio.run(bind_search_filters(state, call, cart))
    call.assert_awaited_with("update_cart", {"action": "set_restrictions", "restrictions": {
        "allergens": ["egg", "soy"], "budget": {"amount": 300, "under": True},
    }})
    assert not state.filters
