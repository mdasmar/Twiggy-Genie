import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from app import agent, genie_mcp, llm
from app.conversation import Conversation
from app.order_dialogue import Approval
from test_agent import reply
from test_chat import request
from test_dialogue_fixes import display, turn
from test_mcp_protocol import post


@pytest.fixture
def execute(monkeypatch):
    mock = AsyncMock()
    monkeypatch.setattr(genie_mcp, "execute", mock)
    monkeypatch.setattr(llm, "generate", AsyncMock(side_effect=AssertionError("Unexpected inference")))
    return mock


@pytest.mark.parametrize("text", [
    "Bhookh laga hai kuch khane ko batao", "Bhook lagi hai kuch khila do", "Bahut bhook lag rahi hai",
    "Kuch bhi suggest kar do", "Kuch accha khane ka mann hai", "Yaar kuch khane ko batao",
    "I'm starving", "Get me something good", "Anything available to eat?",
    "Suggest something nice", "I feel like having something", "I'm really famished!",
    "Hey, I'm hungry", "Yaar bohot bhukh lagi hai", "Um, can you suggest a meal?",
    "Kuchh bhi recommend karo", "We are starving", "Anything tasty to eat?",
    "Could you get me some food?", "I’m very hungry", "Yaar mujhe bhookh lagi hai",
    "Please show us something tasty", "I am feeling peckish",
])
def test_hunger_routes_to_authenticated_discovery(text, execute):
    state = Conversation(filters={"exclude_allergen": ["egg"]})
    execute.return_value = {"restaurants": []}
    assert "?" in turn(text, state)
    execute.assert_awaited_once_with(None, {}, "search_restaurants", state.filters)


def item(key, number=2):
    return dict(dish_id=key, dish_name="Meal " + key, quantity=number, subtotal=number * 100)


def cart(*items):
    return dict(items=list(items), total=sum(row["subtotal"] for row in items), revision=3)


@pytest.mark.parametrize("text,expected", [
    ("Add another serving", 3), ("Another portion please", 3), ("Make it 0", 0),
    ("Add one more", 3), ("Add another one", 3), ("One more please", 3),
    ("Add two more", 4), ("Increase it by one", 3), ("Make it double", 4),
    ("Ek aur add karo", 3), ("Ek aur de do", 3), ("Ek aur chahiye", 3),
    ("Do aur add karo", 4), ("Quantity badha do", 3), ("Ek kam kar do", 1),
    ("Remove one", 1), ("Reduce it by one", 1), ("Make it one", 1),
    ("Please raise it by two", 4), ("Please lower that by 1", 1), ("Double that", 4),
    ("3 more servings please", 5), ("Do aur de do", 4), ("Teen aur chahiye", 5),
    ("Set the quantity to 3", 3), ("Please set it to one", 1), ("Make that 5", 5),
    ("Decrease the quantity by 2", 0), ("One more portion", 3), ("Double the quantity", 4),
    ("Remove one serving", 1), ("Ek aur add kardo", 3),
])
def test_relative_and_absolute_use_fresh_cart(text, expected, execute):
    execute.side_effect = [cart(item("A")), cart(item("A", expected)) if expected else cart()]
    state = Conversation(selected="stale")
    turn(text, state)
    assert [c.args[2] for c in execute.await_args_list] == ["view_cart", "update_cart"]
    assert execute.await_args.args[-1] == {"action": "set_quantity", "quantity": expected, "dish_id": "A"}


def test_stale_multi_item_selection_after_external_edit(execute):
    state = Conversation()
    display(state)
    execute.side_effect = [dict(cart(item("D0076")), restaurant_id="R004"),
                           dict(cart(item("D0076"), item("D0077")), revision=4)]
    turn("add option 1", state)
    assert "Which dish" in turn("add another serving", state)
    assert [c.args[2] for c in execute.await_args_list] == ["add_to_cart", "view_cart"]


def test_overflow_and_excess_decrease_do_not_write(execute):
    execute.return_value = cart(item("A", 2_147_483_647))
    assert "too large" in turn("double it", Conversation())
    execute.return_value = cart(item("A", 1))
    assert "only 1" in turn("remove two", Conversation())
    assert all(c.args[2] == "view_cart" for c in execute.await_args_list)


def test_two_explicit_increments_read_current_quantity_once_each(execute):
    state = Conversation()
    execute.side_effect = [cart(item("A", n)) for n in (1, 2, 2, 3)]
    for _ in range(2):
        turn("add one more", state)
    assert [c.args[3]["quantity"] for c in execute.await_args_list if c.args[2] == "update_cart"] == [2, 3]


def test_multi_item_cart_requires_a_valid_selection(execute):
    state = Conversation()
    current = cart(item("A"), item("B", 4))
    execute.return_value = current
    for selected in (None, "gone"):
        state.selected = selected
        assert "Which dish" in turn("Double it", state)
    assert all(c.args[2] == "view_cart" for c in execute.await_args_list)
    state.selected = "B"
    turn("Increase that by two", state)
    assert execute.await_args.args[-1] == {"action": "set_quantity", "dish_id": "B", "quantity": 6}


@pytest.mark.parametrize("text", [
    "Don't add another one.", "Order mat karna.", "Do not change my cart.",
    "What happens if I add one more?", "Can you tell me the price of two?",
    "I don't want another one.", "What if I increase the quantity?", "Please don't double it",
    "Never remove one", "Yes?", "Yes and add two more", "Make it double?", "One more?",
    "Make it -1", "Make it 999999999999", "Add zero more", "Should I checkout?", "Maybe confirm", "Suppose I add another serving",
])
def test_no_mutations_from_questions_negations_or_model_proposals(text, execute, monkeypatch):
    monkeypatch.setattr(llm, "generate", AsyncMock(return_value=reply(("id", "update_cart", {"action": "clear"}))))
    state = Conversation(approval=Approval("ref", datetime.now(UTC) + timedelta(minutes=2), 300, False))
    assert turn(text, state)
    assert state.approval is None
    execute.assert_not_awaited()


@pytest.mark.parametrize("text", [
    "Order kar do", "Order kardo", "Order lagao", "Mera order kar do", "Checkout karo",
    "Place my order", "Order this", "Proceed with the order", "Let's order", "Book it",
    "Please proceed to checkout", "Place this order please", "Mera order lagao",
    "Let's order please", "Book this", "Checkout kar do", "Proceed with my order",
])
def test_preview_only_even_with_existing_approval(text, execute):
    state = Conversation(approval=Approval("ref", datetime.now(UTC) + timedelta(minutes=2), 300, False))
    execute.side_effect = genie_mcp.ToolFailure("Cannot checkout an empty cart")
    with pytest.raises(genie_mcp.ToolFailure, match="empty cart"):
        turn(text, state)
    execute.assert_awaited_once_with(None, {}, "preview_order", {})
    assert not state.approval


@pytest.mark.parametrize("reference", [
    "Pahla wala option", "Pehla wala", "First wala", "Wahi wala", "Same one", "That one",
    "Jo pehle dikhaya tha", "Previous option", "Pehli wali choice", "First wali dish",
])
def test_reference_requires_authorization(reference, execute):
    state = Conversation(selected="D0076")
    display(state)
    turn(reference, state)
    execute.assert_not_awaited()
    turn("Add option 9", state)
    execute.return_value = dict(cart(item("D0076", 1)), restaurant_id="R004")
    turn(reference, state)
    execute.assert_awaited_once_with(None, {}, "add_to_cart", {"dish_id": "D0076", "quantity": 1})


def test_selected_reference_and_stale_context(execute):
    state = Conversation()
    display(state)
    assert "Which dish" in turn("Usko add karo", state)
    turn("never mind", state)
    turn("Pahla wala option", state)
    execute.assert_not_awaited()
    turn("second wala", state)
    execute.assert_not_awaited()
    execute.return_value = dict(cart(item("D0077")), restaurant_id="R004")
    turn("Usko add karo", state)
    assert execute.await_args.args[-1]["dish_id"] == "D0077"


def test_unfamiliar_language_preserves_constraints(execute, monkeypatch):
    message = "Yaar I'm starving, suggest a veggie dosa under 350 without sesame"
    model = AsyncMock(return_value=reply(("id", "search_restaurants", {"dish_name": "dosa", "diet": "veg"})))
    monkeypatch.setattr(llm, "generate", model)
    execute.side_effect = genie_mcp.ToolFailure("The catalogue lacks data for some requested allergens.")
    state = Conversation()
    assert "lacks data" in turn(message, state)
    assert model.await_args.args[0][2]["content"] == message
    execute.assert_awaited_once_with(None, {}, "search_restaurants", {
        "dish_name": "dosa", "diet": "veg", "budget": 350, "under": True, "exclude_allergen": ["sesame"],
    })


@pytest.mark.parametrize("message", ["cancel it", "never mind", "show my cart", "I am hungry", "order kar do"])
def test_unrelated_turn_retires_pending_replacement(message, execute):
    state = Conversation(replacing=("D0077", 3), order_id=12)
    display(state)
    if message == "order kar do":
        execute.side_effect = genie_mcp.ToolFailure("Cannot checkout an empty cart")
        with pytest.raises(genie_mcp.ToolFailure):
            turn(message, state)
    else:
        execute.return_value = {"restaurants": []} if message == "I am hungry" else cart()
        turn(message, state)
    assert state.replacing is None
    turn("first one", state)
    assert all(c.args[2] in {"view_cart", "search_restaurants", "preview_order"} for c in execute.await_args_list)


def test_focus_expires_on_an_unrelated_request(execute):
    state = Conversation()
    display(state)
    turn("first wala", state)
    execute.return_value = cart()
    turn("show my cart", state)
    assert "Which dish" in turn("usko add karo", state)
    execute.assert_awaited_once_with(None, {}, "view_cart", {})


def test_scoped_hunger_cannot_become_a_cart_write(execute, monkeypatch):
    model = AsyncMock(return_value=reply(("id", "add_to_cart", {"dish_id": "D0076", "quantity": 1})))
    monkeypatch.setattr(llm, "generate", model)
    assert "Which dish" in turn("I'm famished, surprise me mate", Conversation())
    execute.assert_not_awaited()


def test_conversational_terms_are_not_dish_names(execute, monkeypatch):
    model = AsyncMock(return_value=reply(("id", "search_restaurants", {"dish_name": "vegetarian dosa"})))
    monkeypatch.setattr(llm, "generate", model)
    execute.return_value = {"restaurants": []}
    turn("Yaar bhookh lagi hai, suggest a vegetarian dosa under 450 without peanuts", Conversation())
    execute.assert_awaited_once_with(None, {}, "search_restaurants", {
        "dish_name": "dosa", "diet": "veg", "budget": 450, "under": True, "exclude_allergen": ["peanuts"],
    })


def test_hyderabad_production_journey(live_mcp_url, api_user_ids, monkeypatch):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    monkeypatch.setattr(llm, "generate", AsyncMock(side_effect=AssertionError("Unexpected inference")))
    status, _, body = post(live_mcp_url, "/api/eval/token", {
        "city": "Hyderabad", "diet": "nonveg", "allergens": [], "budget": 500,
    })
    assert status == 200
    token = json.loads(body)["token"]
    owner = agent.verify_access_token(token)
    api_user_ids.append(owner)

    def ask(message):
        return request(live_mcp_url, token, message)

    for text in ("Bhookh Laga Hai Kuchh khane ko batao", "anything to eat"):
        assert ask(text)["metrics"]["tools"] == [{"name": "search_restaurants", "outcome": "success"}]
    state = agent.sessions.sessions[owner, "meal"]
    dish = state.choices[0]
    added = ask("add 1st option")["events"][-1]["data"]
    assert added["items"][0]["dish_id"] == dish["id"]
    for message in ("Ek Aur add karo", "add one more"):
        result = ask(message)
        assert "budget" in result["metrics"]["guardrail_blocks"]
        for value in (dish["price"] * 2, 500, dish["price"] * 2 - 500):
            assert str(value) in result["message"]
        assert result["events"][2]["data"]["revision"] == added["revision"]
    assert not ask("pahla wala option")["metrics"]["tools"]
    preview = ask("order kar do")
    assert preview["metrics"]["tools"] == [{"name": "preview_order", "outcome": "success"}]
    assert preview["events"][-1]["event"] == "confirmation_required"
    assert state.approval and not state.order_id
    ask("no")
    assert ask("show my cart")["events"][-1]["data"] == added
