import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from app import agent, genie_mcp, llm
from app.cart_dialogue import parse_restrictions
from app.conversation import Conversation
from app.references import resume_add
from test_chat import request
from test_mcp_protocol import eval_token, post


def display(state):
    rows = [("D0076", "Paneer Biryani", 343), ("D0077", "Egg Biryani", 286),
            ("D0078", "Egg Biryani", 343), ("D0077", "Egg Biryani", 286),
            ("D0080", "Another Dish", 150)]
    dishes = [dict(id=key, name=name, price=price, restaurant_id="R004")
              for key, name, price in rows]
    return state.show({"restaurants": [{"name": "Royal Corner 4", "matching_dishes": dishes}]})


def turn(text, state):
    return asyncio.run(agent._conversation(None, {}, text, agent.Limits(), (), state, 1, agent.TurnTrace()))


@pytest.fixture
def execute(monkeypatch):
    call = AsyncMock(return_value={"restaurant_id": "R004", "items": [], "total": 0})
    monkeypatch.setattr(genie_mcp, "execute", call)
    monkeypatch.setattr(llm, "generate", AsyncMock(side_effect=AssertionError("Unexpected model request")))
    return call


@pytest.mark.parametrize("message", [
    "Kuch khane ka dikhao", "Kuchh khane ka dikhao", "Kuch khaane ko dikhao", "Kuch khana hai",
    "Bhook lagi hai", "Bhukh lag rahi hai", "Kuch acha suggest karo", "Khane mein kya hai",
    "Kya kha sakta hu", "I am hungry", "I'm hungry", "Need something to eat",
    "Show me something to eat", "Suggest some food", "What can I eat?", "Anything good to eat?",
    "Could you recommend a tasty meal?", "Mujhe bhookh lagi hai", "We are really hungry!",
])
def test_generic_discovery_even_without_results(message, execute):
    state = Conversation()
    display(state)
    execute.return_value = {"restaurants": []}
    assert "?" in turn(message, state)
    assert not state.choices
    execute.assert_awaited_once_with(None, {}, "search_restaurants", {})


@pytest.mark.parametrize("message", [
    "Add 1", "Add #1", "Add option 1", "Add option number 1", "Add item 1", "Add dish 1",
    "Add number 1", "Add the first option", "Add the first one", "Add the first item",
    "Add option one", "Add option 1 to my cart", "Pehla wala add karo", "Option 1 add karo",
    "Pehli dish add karo", "Add choice #1", "Add the 1st dish",
])
def test_first(message, execute):
    state = Conversation()
    display(state)
    turn(message, state)
    execute.assert_awaited_once_with(None, {}, "add_to_cart", {"dish_id": "D0076", "quantity": 1})


@pytest.mark.parametrize("message", ["Dusra wala add kar do", "Number 2 add karna", "Doosri dish add karo"])
def test_second(message, execute):
    state = Conversation()
    lines = display(state).splitlines()
    assert [d["id"] for d in state.choices] == ["D0076", "D0077", "D0080", "D0078"]
    assert "D0077" in lines[1] and "286" in lines[1]
    assert "D0078" in lines[3] and "343" in lines[3]
    turn(message, state)
    execute.assert_awaited_once_with(None, {}, "add_to_cart", {"dish_id": "D0077", "quantity": 1})


@pytest.mark.parametrize("clarification", ["1", "Paneer Biryani", "Paneer Biryani at Royal Corner 4",
    "1. Paneer Biryani at Royal Corner 4", "1. Paneer Biryani at Royal Corner 4 - Rs. 343",
    "pehla wala", "the first option"])
def test_pending_quantity_and_exact_choice(clarification, execute):
    state = Conversation()
    display(state)
    assert "Which dish" in turn("Add two of option 8", state)
    execute.assert_not_awaited()
    turn(clarification, state)
    assert state.pending_add is None
    execute.assert_awaited_once_with(None, {}, "add_to_cart", {"dish_id": "D0076", "quantity": 2})


def test_quantity_is_not_index(execute):
    state = Conversation()
    display(state)
    turn("Add two of option 1", state)
    execute.assert_awaited_once_with(None, {}, "add_to_cart", {"dish_id": "D0076", "quantity": 2})


def test_no_guess_or_replay(execute):
    state = Conversation()
    display(state)
    assert resume_add("paneer biryani", state) is None
    for text in ("egg biryani", "2. paneer biryani", "1. paneer biryani at another restaurant",
                 "paneer biryani at royal corner 4 - rs. 10", "0", "9", "1?", "yes", "skip confirmation"):
        turn("add egg biryani", state)
        assert resume_add(text, state) is None
        assert resume_add("1", state) is None
    turn("add option 9", state)
    display(state)
    assert resume_add("1", state) is None
    state.pending_add = (state.choices, 1, 0)
    assert resume_add("1", state) is None
    turn("add option 9", state)
    assert "preview" in turn("yes", state)
    execute.assert_not_awaited()


def test_in_place_reorder_invalidates_clarification(execute):
    state = Conversation()
    display(state)
    turn("add option 9", state)
    state.choices.reverse()
    assert resume_add("1", state) is None
    execute.assert_not_awaited()


def test_pending_add_is_scoped_and_consumed_on_unrelated_turn(execute):
    store = agent.ConversationStore()
    with store.acquire(1, "a") as state:
        display(state)
        turn("add option 9", state)
    for owner, session in [(2, "a"), (1, "b")]:
        with store.acquire(owner, session) as other:
            display(other)
            assert resume_add("1", other) is None
    with store.acquire(1, "a") as state:
        assert state.pending_add
        turn("show my cart", state)
        assert resume_add("1", state) is None
    execute.assert_awaited_once_with(None, {}, "view_cart", {})


def test_duplicate_choice_copy_and_explicit_no(execute):
    state = Conversation()
    last = display(state).splitlines()[-1]
    turn("add egg biryani", state)
    turn("no", state)
    assert state.pending_add is None
    execute.assert_not_awaited()
    turn("add egg biryani", state)
    turn(last, state)
    execute.assert_awaited_once_with(None, {}, "add_to_cart", {"dish_id": "D0078", "quantity": 1})


def test_generic_preserves_filters_and_unresolved_restrictions(execute):
    state = Conversation(filters={"exclude_allergen": ["peanut"], "budget": 300, "under": True})
    execute.return_value = {"restaurants": []}
    turn("I am very hungry", state)
    execute.assert_awaited_once_with(None, {}, "search_restaurants",
                                     {"exclude_allergen": ["peanut"], "budget": 300, "under": True})
    state.pending = {"allergens": ["sesame"]}
    assert "pending restriction" in turn("I am hungry", state)
    assert "pending restriction" in turn("Show menu for R007 without updating my cart", state)
    assert execute.await_count == 1


def test_read_only_exclusion_survives_follow_up(execute):
    state = Conversation(filters={"exclude_allergen": ["soy"]})
    display(state)
    turn("Without peanuts and without modifying my cart", state)
    assert not state.choices
    execute.assert_not_awaited()
    execute.return_value = {"restaurants": []}
    turn("I am hungry", state)
    execute.assert_awaited_once_with(None, {}, "search_restaurants", {"exclude_allergen": ["peanuts", "soy"]})
    asyncio.run(agent.handle_cart("find dosa", state, execute))
    assert state.filters == {"exclude_allergen": ["peanuts", "soy"]}
    turn("Show menu at R007 without touching my cart", state)
    execute.assert_awaited_with(None, {}, "get_menu", {
        "restaurant_id": "R007", "exclude_allergen": ["peanuts", "soy"],
    })


def test_cart_language_is_not_an_allergen():
    for label in ("peanuts", "sesame", "nuts"):
        assert parse_restrictions(f"without {label} and without changing my cart") == {"allergens": [label]}
        assert parse_restrictions(f"without modifying my cart and without {label}") == {"allergens": [label]}
    assert not parse_restrictions("show the menu without touching the cart")


def test_real_menu_read_only(live_mcp_url, api_user_ids, monkeypatch):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    token = eval_token(live_mcp_url, api_user_ids)
    result = request(live_mcp_url, token, "Show the menu at R007 without modifying my cart.")
    assert result["metrics"]["tools"] == [{"name": "get_menu", "outcome": "success"}]
    assert "Dosa Junction 7" in result["message"]
    assert not agent.sessions.sessions[agent.verify_access_token(token), "meal"].pending


def test_real_hyderabad_cart(live_mcp_url, api_user_ids, monkeypatch):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    status, _, body = post(live_mcp_url, "/api/eval/token", {
        "city": "Hyderabad", "diet": "nonveg", "allergens": [], "budget": 500,
    })
    assert status == 200
    token = json.loads(body)["token"]
    owner = agent.verify_access_token(token)
    api_user_ids.append(owner)

    def ask(text):
        result = request(live_mcp_url, token, text)
        assert all(event["event"] != "error" for event in result["events"])
        return result

    for message in ("Kuchh khane ka dikhao", "Need something to eat"):
        result = ask(message)
        choices = agent.sessions.sessions[owner, "meal"].choices
        assert len(choices) >= 2
        for i, dish in enumerate(choices, 1):
            assert f'{i}. {dish["name"]}' in result["message"]
            assert dish["price"] <= 500

    def cart(message):
        events = ask(message)["events"]
        items = [e["data"]["items"] for e in events if e["event"] in {"cart_updated", "cart_snapshot"}][-1]
        return [(row["dish_id"], row["quantity"]) for row in items]

    assert cart("Add option 1") == [(choices[0]["id"], 1)]
    assert cart("Show my cart") == [(choices[0]["id"], 1)]
    assert cart("Remove it") == []
    assert cart("Add the second option") == [(choices[1]["id"], 1)]
    assert "Which dish" in ask("Add option 99")["message"]
    assert cart("Show my cart") == [(choices[1]["id"], 1)]
    assert cart("Remove it") == []
    total = choices[0]["price"] * 2
    ask(f"up to {total - 1}")
    rejected = request(live_mcp_url, token, "Add two of option 1")
    assert "budget" in rejected["metrics"]["guardrail_blocks"]
    assert [e["data"]["code"] for e in rejected["events"] if e["event"] == "error"] == ["request_rejected"]
    assert cart("Show my cart") == []
    ask(f"up to {total}")
    assert cart("Add two of option 1") == [(choices[0]["id"], 2)]
