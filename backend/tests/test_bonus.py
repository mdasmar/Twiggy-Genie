import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app import agent, genie_mcp, llm, meals
from app.cart_dialogue import parse_restrictions
from app.conversation import Conversation
from app.hinglish import normalize, PAUSE
from app.order_dialogue import Approval
from app.recommendations import search_hints
from app.security import create_access_token
from test_agent import reply


@pytest.mark.parametrize("hour,expected", [
    (0, "late night"), (4, "late night"), (5, "breakfast"), (10, "breakfast"),
    (11, "lunch"), (15, "lunch"), (16, "snacks"), (17, "snacks"),
    (18, "dinner"), (22, "dinner"), (23, "late night"),
])
def test_windows(hour, expected):
    now = datetime(2026, 1, 1, hour, tzinfo=meals.INDIA)
    assert meals.meal_at(now.astimezone(UTC)) == expected
    assert meals.requested_meal("What should I eat now?", now) == expected
    assert meals.requested_meal("Suggest breakfast now", now) == "breakfast"


def test_open_hours_and_fallback():
    place = SimpleNamespace(id="a", is_open=True, open_hours="18:00-02:00")
    now = datetime(2026, 4, 1, 1, 59, tzinfo=meals.INDIA)
    assert meals.open_now(place, now)
    assert not meals.open_now(place, now + timedelta(minutes=1))
    dishes = [SimpleNamespace(id=i, name=name, rating=4, prep_minutes=10, restaurant_id="a")
              for i, name in enumerate(["Noodles", "Idli", "Dosa"])]
    assert meals.ranked_menu([place], dishes, "breakfast", True, now)[1][0].name == "Idli"
    assert meals.ranked_menu([place], dishes[:1], "breakfast", False, now)[1] == dishes[:1]
    place.is_open = False
    assert meals.ranked_menu([place], dishes, "dinner", False, now) == ([], [])


@pytest.mark.parametrize("raw,expected", [
    ("dusra wala add karo", "add the second one"), ("iski quantity do kar do", "make it 2"),
    ("paneer hata do", "remove paneer"), ("mera usual order dikhao", "show my usual"),
    ("pichli baar kya order kiya tha?", "what did i order last time"),
    ("mera order kaha tak pahucha?", "track order"), ("mera order cancel karo", "cancel order"),
    ("nahi, cancel karo", "no"), ("order confirm karo", "checkout"),
    ("egg nahi hona chahiye", "no egg"), ("mujhe peanut allergy hai", "no peanut"),
    ("abhi kya khaun?", "what should i eat now"), ("haan?", PAUSE),
    ("order mat karo", PAUSE), ("haan order kar do aur dosa add karo", PAUSE),
])
def test_dialogue(raw, expected):
    assert normalize(raw) == expected


def test_search_and_limits():
    assert search_hints(normalize("kuch spicy veg dikhao")) == {"spicy_only": True, "diet": "veg"}
    assert search_hints(normalize("jain food chahiye")) == {"diet": "jain"}
    for phrase, strict in [("ke andar", False), ("se kam", True), ("tak", False)]:
        changes = parse_restrictions(normalize(f"300 {phrase} kuch acha suggest karo"))
        assert changes == {"budget": {"amount": 300, "under": strict}}


@pytest.mark.parametrize("total", [2000, 2001])
def test_approved_turns(monkeypatch, total):
    expires = datetime.now(UTC) + timedelta(minutes=1)
    reference = str(uuid4())
    state = Conversation(approval=Approval(reference, expires, total, total > 2000))
    placed = {"result": {"status": "PLACED", "order_id": 7, "total": total}}
    second = {"result": {"status": "ADDITIONAL_CONFIRMATION_REQUIRED", "total": total,
              "confirmation_id": reference, "second_confirmation_id": str(uuid4()), "expires_at": expires.isoformat()}}
    execute = AsyncMock(side_effect=[second, placed] if total > 2000 else [placed])
    monkeypatch.setattr(genie_mcp, "execute", execute)

    def ask(text):
        return asyncio.run(agent._conversation(None, {}, text, agent.Limits(), (), state, 1, agent.TurnTrace()))

    ask("Haan, order kar do.")
    if total > 2000:
        assert state.approval.second and not state.order_id
        ask("Haan, order kar do.")
        assert execute.await_count == 1
        ask("Dobara confirm karo")
    assert state.order_id == 7
    ask("Haan, order kar do.")
    assert execute.await_count == (2 if total > 2000 else 1)


@pytest.mark.parametrize("message", ["haan", "haan, order kar do?", "nahi, cancel karo", "order mat karo"])
def test_never_approve_ambiguity(message, monkeypatch):
    state = Conversation(approval=Approval("ref", datetime.now(UTC) + timedelta(minutes=1), 200, False))
    execute = AsyncMock()
    monkeypatch.setattr(genie_mcp, "execute", execute)
    asyncio.run(agent._conversation(None, {}, message, agent.Limits(), (), state, 1, agent.TurnTrace()))
    execute.assert_not_awaited()
    assert state.approval is None


def test_real_meal_search(live_mcp_url, committed_cart_owner, monkeypatch):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    monkeypatch.setattr(llm, "generate", AsyncMock(return_value=reply(text="Which city?")))
    original = meals.open_now
    noon = datetime(2026, 2, 1, 12, tzinfo=meals.INDIA)
    monkeypatch.setattr(meals, "open_now", lambda restaurant, now: original(restaurant, noon))
    token = create_access_token(committed_cart_owner)
    async def run():
        for text in ("Mujhe peanut allergy hai", "Egg nahi hona chahiye"):
            assert "save" in await agent.run_turn(text, token)
        answer = await agent.run_turn("Kuch halka veg breakfast 350 se kam dikhao", token)
        state = agent.sessions.sessions[committed_cart_owner, "default"]
        assert "rating" in answer and state.choices
        assert all(d["veg_type"] == "veg" and d["price"] < 350 and not
                   {"peanut", "egg"}.intersection(d["allergens"]) for d in state.choices)
        assert "cart" in await agent.run_turn("Dusra wala add karo", token)
    asyncio.run(run())


def test_combined_filters_and_named_dish():
    text = normalize("mujhe peanut allergy hai, kuch veg breakfast 250 se kam dikhao")
    assert parse_restrictions(text) == {"allergens": ["peanut"], "budget": {"amount": 250, "under": True}}
    assert search_hints("suggest paneer biryani for breakfast") == {"dish_name": "paneer biryani"}


def test_expired_hinglish_approval(monkeypatch):
    state = Conversation(approval=Approval("ref", datetime.now(UTC) - timedelta(seconds=1), 120, False))
    execute = AsyncMock()
    monkeypatch.setattr(genie_mcp, "execute", execute)
    result = asyncio.run(agent._conversation(None, {}, "haan, order kar do", agent.Limits(),
                                             (), state, 1, agent.TurnTrace()))
    assert "expired" in result and state.approval is None
    execute.assert_not_awaited()


def test_hinglish_cart_edit_and_tracking(monkeypatch):
    state = Conversation(selected="D0001", order_id=17)
    item = dict(dish_id="D0001", quantity=1, dish_name="Paneer", subtotal=120)
    cart = dict(items=[item], total=120)
    execute = AsyncMock(side_effect=[cart, cart, cart, {"items": [], "total": 0},
                                    {"order_id": 17, "status": "ACCEPTED"},
                                    {"order_id": 17, "status": "CANCELLED"}])
    monkeypatch.setattr(genie_mcp, "execute", execute)

    def ask(text):
        return asyncio.run(agent._conversation(None, {}, text, agent.Limits(), (), state, 1, agent.TurnTrace()))

    ask("iski quantity do kar do")
    assert execute.await_args.args[-1] == {"action": "set_quantity", "quantity": 2, "dish_id": "D0001"}
    ask("paneer hata do")
    assert execute.await_args.args[-1] == {"action": "remove", "dish_id": "D0001"}
    assert "ACCEPTED" in ask("mera order kaha tak pahucha?")
    assert "CANCELLED" in ask("mera order cancel karo")
    assert execute.await_args.args[-2:] == ("cancel_order", {"order_id": 17})
