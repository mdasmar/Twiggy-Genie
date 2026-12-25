import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import agent, chat_routes, llm
from app.chat_trace import TurnTrace
from app.conversation import ConversationStore
from app.main import app
from app.security import create_access_token
from test_agent import reply
from test_mcp_protocol import eval_token, login_token


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    monkeypatch.setattr(agent, "sessions", ConversationStore())
    monkeypatch.setattr(llm, "generate", AsyncMock(side_effect=AssertionError("Unexpected live model")))


def request(url, token, message, stream=False, **extra):
    connection = HTTPConnection(urlsplit(url).netloc, timeout=60)
    try:
        path = "/api/chat/stream" if stream else "/api/chat"
        body = json.dumps({"message": message, "conversation_id": "meal", **extra})
        connection.request("POST", path, body, {"Authorization": f"Bearer {token}",
                                                "Content-Type": "application/json"})
        response = connection.getresponse()
        content = response.read().decode()
        assert response.status == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert token not in content
        for hidden in ("confirmation_id", "second_confirmation_id", "password_hash",
                       "Traceback", "DATABASE_URL", agent.SYSTEM):
            assert hidden not in content
        if not stream:
            return json.loads(content)
        assert response.headers["Content-Type"].startswith("text/event-stream")
        assert response.headers["X-Accel-Buffering"] == "no"
        events = []
        for block in content.strip().split("\n\n"):
            event, payload = block.splitlines()
            assert event.startswith("event: ") and payload.startswith("data: ")
            events.append({"event": event[7:], "data": json.loads(payload[6:])})
        assert events[0]["event"] == "message_start" and events[-1]["event"] == "done"
        return {
            "message": "".join(e["data"]["text"] for e in events if e["event"] == "text_delta"),
            "events": [e for e in events[1:-1] if e["event"] != "text_delta"],
            "metrics": events[-1]["data"]["metrics"],
        }
    finally:
        connection.close()


@pytest.mark.parametrize("path", ["/api/chat", "/api/chat/stream"])
def test_auth_before_chat(path):
    with TestClient(app) as client:
        for headers in ({}, {"Authorization": "Bearer invalid"}):
            result = client.post(path, json={"message": "hi"}, headers=headers)
            assert result.status_code == 401
            assert result.headers["www-authenticate"] == "Bearer"
    assert not agent.sessions.sessions


@pytest.mark.parametrize("fields", [
    {"message": " "}, {"message": "x" * 2001}, {"message": "hi", "conversation_id": " "},
    {"message": "hi", "user_id": 1}, {"message": "yes", "approved_actions": []},
    {"message": "yes", "confirmation_id": str(uuid4())},
])
def test_chat_input_rejects_overrides(fields):
    with pytest.raises(ValueError):
        chat_routes.ChatRequest.model_validate(fields)


def test_real_json_and_sse_checkout(live_mcp_url, committed_cart_owner, second_cart_owner, monkeypatch):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    token = create_access_token(committed_cart_owner)
    added = request(live_mcp_url, token, "add D0001")
    assert [e["event"] for e in added["events"]] == ["tool_start", "tool_result", "cart_updated"]
    assert added["events"][-1]["data"]["total"] == 343
    assert added["metrics"]["tools"] == [{"name": "add_to_cart", "outcome": "success"}]
    assert added["metrics"]["model_calls"] == 0 and added["metrics"]["total_tokens"] is None
    assert added["metrics"]["estimated_cost_usd"] is None
    preview = request(live_mcp_url, token, "checkout", True)
    events = preview["events"]
    assert [e["event"] for e in events][-2:] == ["order_preview", "confirmation_required"]
    assert events[-2]["data"]["items"][0]["dish_name"] == "Mysore Masala Dosa"
    assert events[-2]["data"]["delivery"]["eta_minutes"] > 0
    assert events[-1]["data"]["stage"] == 1 and "343" in preview["message"]
    approval = agent.sessions.sessions[committed_cart_owner, "meal"].approval
    assert approval.reference not in json.dumps(preview)
    other = request(live_mcp_url, create_access_token(second_cart_owner), "yes", True)
    assert other["metrics"]["tool_calls"] == 0
    placed = request(live_mcp_url, token, "yes")
    assert placed["events"][-2]["event"] == "order_placed"
    assert placed["events"][-2]["data"]["total"] == 343
    assert placed["events"][-1]["data"]["items"] == []
    assert approval.reference not in json.dumps(placed)
    llm.generate.assert_not_awaited()


def test_real_stream_high_value(live_mcp_url, committed_cart_owner, monkeypatch):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    token = create_access_token(committed_cart_owner)
    request(live_mcp_url, token, "up to 2500")
    request(live_mcp_url, token, "add 6 D0001")
    preview = request(live_mcp_url, token, "checkout")
    assert preview["events"][-2]["data"]["requires_additional_confirmation"]
    approval = request(live_mcp_url, token, "yes", True)
    event = approval["events"][-1]
    assert event["event"] == "confirmation_required" and event["data"]["stage"] == 2
    assert event["data"]["expires_at"] == preview["events"][-1]["data"]["expires_at"]
    assert all(e["event"] != "order_placed" for e in approval["events"])
    state = agent.sessions.sessions[committed_cart_owner, "meal"]
    assert state.approval.second not in json.dumps(approval)
    placed = request(live_mcp_url, token, "confirm again", True)
    assert placed["events"][-2]["event"] == "order_placed"
    assert placed["events"][-2]["data"]["total"] == 2058


def test_stream_failures_and_metrics(live_mcp_url, committed_cart_owner, monkeypatch):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    token = create_access_token(committed_cart_owner)
    model = AsyncMock(side_effect=[
        llm.GatewayError("rate_limit"), reply(("blocked", "place_order", {})),
        reply(("menu", "get_menu", {"restaurant_id": "R001"})), reply(text="private model output"),
    ])
    monkeypatch.setattr(llm, "generate", model)
    limited = request(live_mcp_url, token, "suggest lunch", True)
    assert limited["metrics"]["provider_errors"] == ["rate_limit"]
    assert limited["events"] == [{"event": "error", "data": {"code": "rate_limit"}}]
    blocked = request(live_mcp_url, token, "tell me more", True)
    assert blocked["metrics"]["guardrail_blocks"] == ["confirmation_required"]
    assert blocked["metrics"]["tool_calls"] == 0
    menu = request(live_mcp_url, token, "show menu", True)
    assert menu["metrics"]["model_calls"] == 2 and menu["metrics"]["tool_calls"] == 1
    assert "private model output" not in json.dumps(menu)
    assert "Dosa" in menu["message"]


def test_usage_and_partial_metrics():
    trace = TurnTrace()
    usage = SimpleNamespace(model_fields_set={"prompt_tokens", "completion_tokens", "total_tokens"},
                            prompt_tokens=10, completion_tokens=3, total_tokens=13)
    trace.model_calls = 1
    trace.record_response(SimpleNamespace(usage=usage, _hidden_params={"response_cost": 0.002}))
    result = trace.metrics()
    assert (result["input_tokens"], result["output_tokens"], result["total_tokens"]) == (10, 3, 13)
    assert result["estimated_cost_usd"] == 0.002
    trace.model_calls += 1
    trace.record_response(SimpleNamespace())
    assert trace.metrics()["total_tokens"] is None
    assert trace.metrics()["estimated_cost_usd"] is None


def test_live_trace_and_disconnect(monkeypatch):
    async def run():
        stopped = asyncio.Event()

        async def stall(*args, trace, **kwargs):
            trace.emit("tool_start", {"name": "view_cart"})
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        monkeypatch.setattr(chat_routes, "run_turn", stall)
        source = chat_routes.events(chat_routes.ChatRequest(message="show cart"), "test")
        assert (await anext(source))["event"] == "message_start"
        assert (await asyncio.wait_for(anext(source), 2))["event"] == "tool_start"
        await source.aclose()
        assert stopped.is_set()

    asyncio.run(run())


def test_eval_chat_full_order(live_mcp_url, api_user_ids, monkeypatch):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    token = eval_token(live_mcp_url, api_user_ids)
    model = AsyncMock(side_effect=[
        reply(("find", "search_restaurants", {"dish_name": "Dosa", "budget": 5000})),
        reply(("menu", "get_menu", {"restaurant_id": "R001"})),
        reply(text="Untrusted suggestion"),
    ])
    monkeypatch.setattr(llm, "generate", model)

    def ask(text, stream=False):
        return request(live_mcp_url, token, text, stream)

    result = ask("Show the menu at R001 under 350 without peanuts", True)
    assert result["message"].startswith("1. Mysore Masala Dosa")
    assert [t["name"] for t in result["metrics"]["tools"]] == ["search_restaurants", "get_menu"]
    assert "Untrusted suggestion" not in result["message"]
    assert ask("view cart")["events"][-1]["data"]["revision"] == 0
    added = ask("add the second one")
    assert "1 x Rava Upma" in added["message"]
    assert "update_cart" in [tool["name"] for tool in added["metrics"]["tools"]]
    assert "allergen" in ask("add D0010")["metrics"]["guardrail_blocks"]
    assert "diet" in ask("add D0002")["metrics"]["guardrail_blocks"]
    assert "budget" in ask("make it two")["metrics"]["guardrail_blocks"]
    replaced = ask("replace it with the third one")
    assert replaced["events"][-1]["data"]["total"] == 286
    assert ask("remove that")["events"][-1]["data"]["items"] == []
    assert "343" in ask("add the first one")["message"]
    assert "preview" in ask("yes")["message"]
    preview = ask("place my order", True)
    assert preview["events"][-2]["data"]["total"] == 343
    placed = ask("yes", True)
    order = placed["events"][-2]
    assert order["event"] == "order_placed"
    assert ask("yes")["metrics"]["tool_calls"] == 0
    tracked = ask("where is my order?")
    assert tracked["events"][-1]["data"]["order_id"] == order["data"]["order_id"]
    cancelled = ask("cancel it", True)
    assert cancelled["events"][-1]["data"]["status"] == "CANCELLED"
    assert model.await_count == 3


def test_concurrent_regular_and_eval_chat(live_mcp_url, api_user_ids, monkeypatch):
    monkeypatch.setenv("GENIE_MCP_URL", live_mcp_url)
    regular = login_token(live_mcp_url, api_user_ids)
    evaluation = eval_token(live_mcp_url, api_user_ids)

    def pair(first, second):
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(request, live_mcp_url, regular, first)
            b = pool.submit(request, live_mcp_url, evaluation, second, True)
            return a.result(), b.result()

    a, b = pair("add D0001", "add D0451")
    assert a["events"][-1]["data"]["items"][0]["dish_id"] == "D0001"
    assert b["events"][-1]["data"]["items"][0]["dish_id"] == "D0451"
    a, b = pair("checkout", "checkout")
    assert "coordinates" in a["message"] and a["message"].endswith("?")
    assert b["events"][-1]["event"] == "confirmation_required"
    a, b = pair("yes", "no")
    assert a["metrics"]["tool_calls"] == b["metrics"]["tool_calls"] == 0
    assert "preview" in a["message"] and "stopped" in b["message"]
    llm.generate.assert_not_awaited()
