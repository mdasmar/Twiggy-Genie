import asyncio
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest.mock import AsyncMock

import pytest

from app import llm


MESSAGES = [{"role": "user", "content": "Show my cart"}]
TOOLS = [{"type": "function", "function": {
    "name": "view_cart", "description": "Show cart",
    "parameters": {"type": "object", "properties": {}},
}}]
CALL = {"id": "call_cart", "type": "function",
        "function": {"name": "view_cart", "arguments": "{}"}}


@pytest.fixture(autouse=True)
def clean_provider_environment(monkeypatch):
    for key in list(os.environ):
        if key.startswith(("LLM_", "GROQ_", "AZURE_", "OPENAI_")):
            monkeypatch.delenv(key)


def settings(**kwargs):
    return llm.ModelSettings(model="groq/llama-3.3-70b-versatile", api_key="fake-key", **kwargs)


@pytest.mark.parametrize("model", ["azure/gpt-5-mini", "azure/gpt-6.2-sol"])
def test_azure_env(model, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", model)
    monkeypatch.setenv("AZURE_API_KEY", "fake-key")
    monkeypatch.setenv("AZURE_API_BASE", "https://example.invalid")
    monkeypatch.setenv("AZURE_API_VERSION", "test-version")
    monkeypatch.setenv("LLM_MAX_OUTPUT_TOKENS", "256")
    monkeypatch.setenv("LLM_REASONING_EFFORT", "low")
    config = llm.ModelSettings.from_env()
    assert "fake-key" not in repr(config)
    assert llm.request_options(config, TOOLS) == {
        "tools": TOOLS, "api_base": "https://example.invalid", "api_version": "test-version",
        "max_completion_tokens": 256, "reasoning_effort": "low",
    }
    monkeypatch.setenv("LLM_TEMPERATURE", "0.2")
    with pytest.raises(llm.GatewayError, match="unsupported_parameter"):
        llm.request_options(llm.ModelSettings.from_env(), None)


@pytest.mark.parametrize("field,value", [
    ("LLM_MODEL", ""), ("GROQ_API_KEY", ""), ("LLM_TIMEOUT_SECONDS", "0"),
    ("LLM_MAX_RETRIES", "3"), ("LLM_TEMPERATURE", "nan"),
    ("LLM_MAX_OUTPUT_TOKENS", "-1"), ("LLM_API_BASE", "http://example.invalid"),
    ("LLM_MODEL", "azure/gpt-5-mini"),
])
def test_invalid_configuration(field, value, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "groq/llama-3.3-70b-versatile")
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv(field, value)
    with pytest.raises(llm.GatewayError, match="^configuration$"):
        asyncio.run(llm.generate(MESSAGES))


def test_groq_defaults(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "groq/llama-3.3-70b-versatile")
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    config = llm.ModelSettings.from_env()
    assert llm.request_options(config, None) == {}
    assert llm.request_options(settings(temperature=0), TOOLS) == {"tools": TOOLS, "temperature": 0}
    with pytest.raises(llm.GatewayError, match="unsupported_parameter"):
        llm.request_options(settings(reasoning_effort="low"), None)
    with pytest.raises(llm.GatewayError, match="unsupported_parameter"):
        llm.request_options(settings(api_version="unused"), None)


@pytest.mark.parametrize("status,code", [
    (401, "authentication"), (408, "timeout"), (429, "rate_limit"),
    (404, "configuration"), (500, "provider_error"),
])
def test_safe_errors(monkeypatch, status, code):
    error = RuntimeError("private upstream context")
    error.status_code = status
    mock = AsyncMock(side_effect=error)
    monkeypatch.setattr(llm.litellm, "acompletion", mock)
    with pytest.raises(llm.GatewayError) as caught:
        asyncio.run(llm.generate(MESSAGES, settings=settings()))
    assert str(caught.value) == code
    assert mock.await_count == 1


def test_network_retry_limit(monkeypatch):
    mock = AsyncMock(side_effect=ConnectionError("DNS"))
    monkeypatch.setattr(llm.litellm, "acompletion", mock)
    with pytest.raises(llm.GatewayError, match="network"):
        asyncio.run(llm.generate(MESSAGES, settings=settings(max_retries=1)))
    assert mock.await_count == 2
    assert mock.call_args.kwargs["max_retries"] == 0


def test_deadline(monkeypatch):
    async def stall(**kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(llm.litellm, "acompletion", stall)
    with pytest.raises(llm.GatewayError, match="timeout"):
        asyncio.run(llm.generate(MESSAGES, settings=settings(timeout_seconds=0.02)))


@pytest.mark.parametrize("message,finish", [
    ({"content": " "}, "stop"), ({"content": "partial"}, "length"),
    ({"content": None, "tool_calls": [CALL, CALL]}, "tool_calls"),
    ({"content": "missing call"}, "tool_calls"),
    ({"tool_calls": [{**CALL, "function": {"name": "view_cart", "arguments": "{"}}]}, "tool_calls"),
    ({"tool_calls": [{**CALL, "function": {"name": "view_cart", "arguments": "[]"}}]}, "tool_calls"),
])
def test_bad_response(monkeypatch, message, finish):
    response = llm.litellm.ModelResponse(choices=[
        {"message": {"role": "assistant", **message}, "finish_reason": finish, "index": 0}
    ])
    monkeypatch.setattr(llm.litellm, "acompletion", AsyncMock(return_value=response))
    with pytest.raises(llm.GatewayError, match="invalid_response"):
        asyncio.run(llm.generate(MESSAGES, settings=settings()))


def test_local_provider_text_and_native_call():
    requests = []

    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(data)
            tool = "tools" in data
            message = {"role": "assistant", "content": None if tool else "Hello"}
            if tool:
                message["tool_calls"] = [CALL]
            body = json.dumps({
                "id": "completion", "object": "chat.completion", "created": 1,
                "model": "gpt-5-mini", "choices": [{"index": 0, "message": message,
                "finish_reason": "tool_calls" if tool else "stop"}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    async def check(config):
        text = await llm.generate(MESSAGES, settings=config)
        assert text.choices[0].message.content == "Hello"
        assert text.usage.total_tokens == 7
        result = await llm.generate(MESSAGES, TOOLS, settings=config)
        call = result.choices[0].message.tool_calls[0]
        assert (call.id, call.function.name, call.function.arguments) == ("call_cart", "view_cart", "{}")

    with HTTPServer(("127.0.0.1", 0), Provider) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            config = llm.ModelSettings(
                model="azure/gpt-5-mini", api_key="fake-key", api_version="2024-10-21",
                api_base=f"http://127.0.0.1:{server.server_port}", timeout_seconds=10,
            )
            asyncio.run(check(config))
        finally:
            server.shutdown()
            thread.join()
    assert len(requests) == 2
    assert "tools" not in requests[0] and requests[1]["tools"] == TOOLS
    for body in requests:
        assert not {"temperature", "max_tokens", "max_completion_tokens", "reasoning_effort"} & body.keys()
