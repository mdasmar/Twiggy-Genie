import asyncio
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest.mock import AsyncMock

import pytest

from app import llm, providers
from app.capabilities import verify_model
from app.genie_mcp import APPROVED_TOOLS
from verify_providers import free_models
from test_agent import reply


@pytest.fixture(autouse=True)
def config(monkeypatch, tmp_path):
    monkeypatch.setattr(providers, "READINESS", tmp_path / "proof")
    monkeypatch.setattr(providers, "cooldowns", {})
    monkeypatch.setenv("LLM_PRIMARY_PROVIDER", "groq")
    monkeypatch.setenv("LLM_FALLBACK_ORDER", "openrouter,groq,gemini")
    monkeypatch.setenv("LLM_FALLBACK_ENABLED", "true")
    for name in providers.PREFIX:
        monkeypatch.setenv(name.upper() + "_API_KEY", "private-test")
    monkeypatch.setenv("AZURE_OPENAI_DEPLOYMENT", "deployment-example")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "a" * 32)
    monkeypatch.setenv("AMD_MODEL", "test")
    monkeypatch.setenv("AMD_API_BASE", "https://api.tokenlab.amd.com/v1")
    for name in providers.priority():
        settings = providers.configure(name)
        providers.activate(name, settings, {"status": "verified", "native": True,
                                            "continuation": True, "model": settings.model})


@pytest.mark.parametrize("provider", providers.PREFIX)
def test_configured(provider):
    cfg = providers.configure(provider)
    assert cfg.model.startswith(providers.PREFIX[provider] + "/")
    assert "private-test" not in repr(cfg)
    assert "tools" in llm.request_options(cfg, [{"type": "function"}])


def test_missing_account_and_unverified_changes(monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID")
    with pytest.raises(llm.GatewayError):
        providers.configure("cloudflare")
    monkeypatch.setenv("GROQ_MODEL", "new")
    monkeypatch.setenv("OPENROUTER_API_KEY", "changed")
    assert [p for p, _ in providers.candidates()] == ["gemini"]
    monkeypatch.setenv("LLM_FALLBACK_ENABLED", "false")
    assert not list(providers.candidates())
    with pytest.raises(llm.GatewayError):
        providers.activate("groq", providers.configure("groq"), {"status": "verified"})


def test_azure_v1_wire(monkeypatch):
    calls = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, data["model"]))
            body = json.dumps({"id": "sample", "object": "chat.completion", "model": "test",
                               "created": 1, "choices": [{"index": 0, "finish_reason": "stop",
                               "message": {"role": "assistant", "content": "OK"}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    root = "https://example.openai.azure.com"
    for path in ["", "/", "/openai/v1", "/openai/v1/"]:
        assert providers.endpoint(root + path, azure=True) == root + "/openai/v1/"
    with pytest.raises(llm.GatewayError):
        providers.endpoint("https://example.openai.azure.com.evil.invalid", azure=True)
    cfg = providers.configure("azure_openai")
    assert cfg.api_version is None
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            local = cfg.model_copy(update={"api_base": f"http://127.0.0.1:{server.server_port}/openai/v1/"})
            asyncio.run(llm.generate([{"role": "user", "content": "Hi"}], settings=local))
        finally:
            server.shutdown()
            thread.join()
    assert calls == [("/openai/v1/chat/completions", "deployment-example")]


@pytest.mark.parametrize("failures", [[], ["timeout"], ["network"], ["authentication"],
    ["unsupported_parameter"], ["configuration"], ["rate_limit", "unavailable"]])
def test_fallback(monkeypatch, failures):
    messages = [{"role": "assistant", "tool_calls": [{"id": "call1", "type": "function",
                 "function": {"name": "view_cart", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "call1", "content": "{}"}]
    tools = [{"type": "function", "function": {"name": "view_cart", "parameters": {"type": "object"}}}]
    mock = AsyncMock(side_effect=[llm.GatewayError(code) for code in failures] + [reply(text="OK")])
    monkeypatch.setattr(llm, "generate", mock)
    log = []
    marker = providers.attempt_log.set(log)
    try:
        asyncio.run(providers.complete(messages, tools))
    finally:
        providers.attempt_log.reset(marker)
    assert [a["provider"] for a in log] == ["groq", "openrouter", "gemini"][:len(failures)+1]
    assert [a["outcome"] for a in log] == failures + ["success"]
    assert all(c.args == (messages, tools) for c in mock.call_args_list)
    assert log[-1]["fallback"] == bool(failures)
    assert "private-test" not in json.dumps(log)


@pytest.mark.parametrize("reason", ["safety_refusal", "invalid_request", "invalid_response"])
def test_no_bypass(monkeypatch, reason):
    mock = AsyncMock(side_effect=llm.GatewayError(reason))
    monkeypatch.setattr(llm, "generate", mock)
    with pytest.raises(llm.GatewayError, match=reason):
        asyncio.run(providers.complete([], []))
    assert mock.await_count == 1


def test_exhausted_and_cooldown(monkeypatch):
    failure = llm.GatewayError("rate_limit")
    failure.retry_after = 500
    mock = AsyncMock(side_effect=failure)
    monkeypatch.setattr(llm, "generate", mock)
    for code in ("rate_limit", "cooldown"):
        with pytest.raises(llm.GatewayError, match=code):
            asyncio.run(providers.complete([], []))
    assert mock.await_count == 3


def test_free_tools_filter():
    valid = {"pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": ["tools"]}
    assert free_models({"a:free": valid, "b": valid, "c:free": {}}, "b") == ["a:free"]


def test_text_is_not_a_tool_probe(monkeypatch):
    from types import SimpleNamespace
    tools = {n: SimpleNamespace(name=n, description=n, input_schema={"type": "object"})
             for n in APPROVED_TOOLS}
    monkeypatch.setattr(llm, "generate", AsyncMock(return_value=reply(text="OK")))
    result = asyncio.run(verify_model(providers.configure("groq"), None, tools))
    assert not result["native"] and result["status"] != "verified"


def test_fallback_after_mutation_preserves_history_without_replay(monkeypatch):
    from types import SimpleNamespace
    from app import agent, genie_mcp
    from app.chat_trace import TurnTrace
    from app.conversation import Conversation
    from app.order_dialogue import Approval
    from datetime import UTC, datetime

    args = {"dish_id": "D0001", "quantity": 1}
    action = ("add_to_cart", args)
    tool = SimpleNamespace(name="add_to_cart", description="Add", input_schema={"type": "object"})
    execute = AsyncMock(return_value={"items": [], "revision": 1, "total": 343})
    monkeypatch.setattr(genie_mcp, "execute", execute)
    failure = RuntimeError("private")
    failure.status_code = 503
    provider = AsyncMock(side_effect=[reply(("abc", *action)), failure, reply(text="OK")])
    monkeypatch.setattr(llm.litellm, "acompletion", provider)
    pending = Approval("private-ref", datetime.now(UTC), 343, False)
    state = Conversation(approval=pending)
    trace = TurnTrace()
    asyncio.run(agent._loop(None, {"add_to_cart": tool}, "add", agent.Limits(), [action], state, trace))
    execute.assert_awaited_once()
    assert state.approval is pending
    assert provider.await_count == 3
    retry = provider.call_args_list[-1].kwargs["messages"]
    assert retry == provider.call_args_list[-2].kwargs["messages"]
    assert retry[-1]["tool_call_id"] == "abc"
    assert "private-ref" not in json.dumps(retry)
    assert [a["outcome"] for a in trace.attempts] == ["success", "unavailable", "success"]


def test_safe_probe_does_not_invoke_unexpected_mutations(monkeypatch):
    from types import SimpleNamespace
    from app import genie_mcp
    tools = {n: SimpleNamespace(name=n, description=n, input_schema={"type": "object"})
             for n in APPROVED_TOOLS}
    execute = AsyncMock()
    monkeypatch.setattr(genie_mcp, "execute", execute)
    monkeypatch.setattr(llm, "generate", AsyncMock(return_value=reply(("bad", "cancel_order", {"order_id": 1}))))
    report = asyncio.run(verify_model(providers.configure("groq"), None, tools))
    assert report["status"] == "unexpected_call"
    execute.assert_not_awaited()


def test_verified_alternative_and_configuration_change(monkeypatch):
    cfg = providers.configure("groq", "openai/gpt-oss-20b")
    providers.activate("groq", cfg, {"model": cfg.model, "status": "verified",
                                      "native": True, "continuation": True})
    assert next(providers.candidates())[1].model == cfg.model
    monkeypatch.setenv("LLM_MODEL", "groq/different")
    assert "groq" not in dict(providers.candidates())


@pytest.mark.parametrize("name, base", [
    ("nvidia", "https://integrate.api.nvidia.com/v1"),
    ("amd", "https://api.tokenlab.amd.com/v1"),
])
def test_trusted_provider_base(name, base, monkeypatch):
    monkeypatch.setenv(name.upper() + "_API_BASE", base + "/")
    assert providers.configure(name).api_base == base + "/"
    for invalid in (base + "/v1", "https://example.invalid/v1"):
        monkeypatch.setenv(name.upper() + "_API_BASE", invalid)
        with pytest.raises(llm.GatewayError):
            providers.configure(name)


def test_cloudflare_account_endpoint(monkeypatch):
    monkeypatch.setenv("CLOUDFARE_API_KEY", "old")
    settings = providers.configure("cloudflare")
    assert settings.api_key.get_secret_value() == "private-test"
    assert settings.api_base == "https://api.cloudflare.com/client/v4/accounts/" + "a" * 32 + "/ai/v1/"


def test_discovery_skips_plain_text_and_activates_alternative(monkeypatch):
    import verify_providers as discovery
    monkeypatch.delenv("AMD_MODEL")
    monkeypatch.setenv("LLM_PRIMARY_PROVIDER", "amd")
    rows = {"A": {"supported_parameters": []}, "B": {"supported_parameters": ["tools"]},
            "C": {"supported_parameters": ["tools"]}}
    monkeypatch.setattr(discovery, "catalogue", lambda *args: rows)
    calls = []

    async def verify(cfg, *args):
        calls.append(cfg.model)
        if len(calls) == 1:
            return {"model": cfg.model, "status": "unexpected_call"}
        return {"model": cfg.model, "status": "verified", "native": True, "continuation": True}

    monkeypatch.setattr(discovery, "verify_model", verify)
    result = asyncio.run(discovery.probe(None, {}, "amd"))
    assert result["status"] == "verified"
    assert calls == ["openai/B", "openai/C"]
    assert next(providers.candidates())[1].model == "openai/C"


@pytest.mark.parametrize("status, expected", [(402, "quota_exhausted"), (429, "rate_limit"), (404, "configuration"),
    (401, "authentication"), (503, "unavailable"), (408, "timeout"), (None, "network")])
def test_wire_failure_then_fallback(status, expected, monkeypatch):
    import socket
    from types import SimpleNamespace
    failure = RuntimeError("private") if status else socket.gaierror("private")
    failure.status_code = status
    failure.response = SimpleNamespace(headers={"retry-after": "90"})
    mock = AsyncMock(side_effect=[failure, reply(text="OK")])
    monkeypatch.setattr(llm.litellm, "acompletion", mock)
    attempts = []
    marker = providers.attempt_log.set(attempts)
    before = providers.time.monotonic()
    try:
        asyncio.run(providers.complete([{"role": "user", "content": "Hello"}], None))
    finally:
        providers.attempt_log.reset(marker)
    assert [a["outcome"] for a in attempts] == [expected, "success"]
    assert next(iter(providers.cooldowns.values())) >= before + 90
    assert attempts[1]["fallback"]


@pytest.mark.parametrize("code, fallback", [("tool_use_failed", True), ("tools_not_supported", True),
                                            ("content_filter", False), ("invalid_request", False)])
def test_provider_tool_failure_vs_bad_input(monkeypatch, code, fallback):
    failure = RuntimeError("private")
    failure.status_code, failure.code = 400, code
    mock = AsyncMock(side_effect=[failure, reply(text="OK")])
    monkeypatch.setattr(llm.litellm, "acompletion", mock)
    attempts = []
    marker = providers.attempt_log.set(attempts)
    try:
        if fallback:
            asyncio.run(providers.complete([], None))
        else:
            with pytest.raises(llm.GatewayError):
                asyncio.run(providers.complete([], None))
    finally:
        providers.attempt_log.reset(marker)
    assert attempts[0]["http_status"] == 400
    assert len(attempts) == (2 if fallback else 1)
    assert "private" not in json.dumps(attempts)
