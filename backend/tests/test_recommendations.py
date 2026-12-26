import asyncio
from unittest.mock import AsyncMock

import pytest

from app import agent, genie_mcp, llm
from app.cart_dialogue import handle_cart
from app.conversation import Conversation
from app.recommendations import search_hints
from test_agent import reply
from test_mcp_protocol import eval_token


@pytest.mark.parametrize("text, filters", [
    ("Find a dessert below 220", {"cuisine": "Desserts"}),
    ("Chinese lunch, I am allergic to soy", {"cuisine": "Chinese"}),
    ("Jain dinner, gluten free", {"diet": "jain"}),
    ("show vegetarian options without dairy under 350", {"diet": "veg"}),
    ("spicy food within 24 minutes", {"spicy_only": True, "max_eta_minutes": 24}),
    ("find paneer biryani for two", {"dish_name": "paneer biryani"}),
    ("show jain-friendly dinner", {"diet": "jain"}),
    ("non-vegetarian lunch", {"diet": "nonveg"}),
    ("something nice", {}), ("not spicy", {}), ("no dessert", {}),
    ("dessert or pizza", {}), ("show menu at R001", {}),
    ("show dessert then checkout", {}), ("cancel my order", {}),
])
def test_interpret_only_clear_searches(text, filters):
    assert search_hints(text) == filters


def found(name):
    return {"restaurants": [{"name": "Cafe", "matching_dishes": [
        {"id": "D0001", "name": name, "restaurant_id": "R001", "price": 110}]}]}


@pytest.mark.parametrize("response", [
    reply(text="Which city?"), reply(("a", "view_cart", {})),
    reply(("cart", "view_cart", {}), ("search", "search_restaurants", {})),
    reply(("b", "search_restaurants", {"dish_name": "dessert", "budget": 999})),
])
def test_recover_missing_or_misdirected_search(monkeypatch, response):
    state = Conversation(filters={"budget": 130, "under": True, "exclude_allergen": ["dairy"]})
    execute = AsyncMock(return_value=found("Sorbet"))
    monkeypatch.setattr(genie_mcp, "execute", execute)
    monkeypatch.setattr(llm, "generate", AsyncMock(return_value=response))
    answer = asyncio.run(agent._loop(None, {}, "find desserts", agent.Limits(), (), state))
    execute.assert_awaited_once_with(None, {}, "search_restaurants", {"cuisine": "Desserts", **state.filters})
    assert "Sorbet" in answer and state.choices[0]["id"] == "D0001"


@pytest.mark.parametrize("limit", [1, 2])
def test_related_search_respects_limits_and_filters(monkeypatch, limit):
    state = Conversation(filters={"budget": 180, "under": True})
    state.show(found("Old recommendation"))
    execute = AsyncMock(side_effect=[{"restaurants": []}, found("Vegetable Fried Rice")])
    monkeypatch.setattr(genie_mcp, "execute", execute)
    monkeypatch.setattr(llm, "generate", AsyncMock(return_value=reply(
        ("search", "search_restaurants", {"exclude_allergen": ["soy"]}))))
    answer = asyncio.run(agent._loop(None, {}, "egg fried rice", agent.Limits(max_tool_calls=limit), (), state))
    assert execute.await_count == limit and "Old" not in answer
    if limit == 1:
        assert not state.choices and state.restaurant is None and "no matching dishes" in answer
    else:
        assert "Vegetable Fried Rice" in answer
        assert execute.await_args.args[-1] == {
            **state.filters, "dish_name": "fried rice", "exclude_allergen": ["egg", "soy"]}


@pytest.mark.parametrize("second", ["repeat", "empty", "limit"])
def test_preserve_verified_choices(monkeypatch, second):
    state = Conversation()
    execute = AsyncMock(side_effect=[found("Noodles"), {"restaurants": []}])
    monkeypatch.setattr(genie_mcp, "execute", execute)
    monkeypatch.setattr(llm, "generate", AsyncMock(side_effect=[
        reply(("a", "search_restaurants", {})),
        reply(("b", "search_restaurants", {} if second == "repeat" else {"min_rating": 5})),
        reply(text="Other ideas?")]))
    limits = agent.Limits(max_iterations=1 if second == "limit" else 3)
    answer = asyncio.run(agent._loop(None, {}, "find dinner", limits, (), state))
    assert "Noodles" in answer
    assert execute.await_count == (2 if second == "empty" else 1)


@pytest.mark.parametrize("text", ["add #2", "add the 2nd one"])
def test_follow_up_number_uses_display_order(text):
    state = Conversation(choices=[{"id": "D0007"}, {"id": "D0001"}])
    call = AsyncMock(return_value={"restaurant_id": "R001", "items": [], "total": 0})
    asyncio.run(handle_cart(text, state, call))
    call.assert_awaited_once_with("add_to_cart", {"dish_id": "D0001", "quantity": 1})


def test_real_scoped_discovery(live_mcp_url, api_user_ids, monkeypatch):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    token = eval_token(live_mcp_url, api_user_ids)
    monkeypatch.setattr(llm, "generate", AsyncMock(return_value=reply(text="Which cuisine?")))
    trace = agent.TurnTrace()
    answer = asyncio.run(agent.run_turn("find desserts under 180 without tree nuts", token, trace=trace))
    assert trace.tools == [{"name": "search_restaurants", "outcome": "success"}]
    state = agent.sessions.sessions[agent.verify_access_token(token), "default"]
    assert state.choices and state.choices[0]["name"] in answer
    assert all(d["price"] < 180 and "tree_nut" not in d["allergens"] and d["veg_type"] == "veg"
               for d in state.choices)
