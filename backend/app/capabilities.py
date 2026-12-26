"""Read-only native tool round trip with the same definitions and messages as Genie."""

import json
from time import perf_counter

from app import genie_mcp, llm
from app.agent import SYSTEM, model_data


async def verify_model(settings, client, tools):
    definitions = [genie_mcp.definition(tool) for name, tool in tools.items()
                   if name != "place_order"]
    report = {"model": settings.model, "native": False, "continuation": False}
    started = perf_counter()
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": "Call get_menu once with restaurant_id R001 and no other "
         "arguments. After receiving the menu, reply with only the first dish's ID."},
    ]
    try:
        if tools.keys() != genie_mcp.APPROVED_TOOLS:
            raise llm.GatewayError("missing_schema")
        llm.request_options(settings, definitions)
        response = await llm.generate(messages, definitions, settings=settings)
        report["usage_available"] = getattr(getattr(response, "usage", None), "total_tokens", None) is not None
        message = response.choices[0].message
        calls = message.tool_calls or []
        if len(calls) != 1 or calls[0].function.name != "get_menu":
            raise llm.GatewayError("unexpected_call")
        call = calls[0]
        arguments = json.loads(call.function.arguments)
        if arguments != {"restaurant_id": "R001"} or not call.id.strip():
            raise llm.GatewayError("invalid_call")
        report["native"] = True
        menu = await genie_mcp.execute(client, tools, "get_menu", arguments)
        if not menu["dishes"]:
            raise llm.GatewayError("empty_test_menu")
        messages.append({"role": "assistant", "content": message.content, "tool_calls": [{
            "id": call.id, "type": "function", "function": {
                "name": "get_menu", "arguments": call.function.arguments,
            },
        }]})
        messages.append({"role": "tool", "tool_call_id": call.id,
                         "content": json.dumps(model_data(menu), ensure_ascii=False)})
        final = await llm.generate(messages, definitions, settings=settings)
        answer = final.choices[0].message
        if answer.tool_calls or (answer.content or "").strip() != menu["dishes"][0]["id"]:
            raise llm.GatewayError("invalid_continuation")
        report["continuation"] = True
        report["status"] = "verified"
    except llm.GatewayError as error:
        report["status"] = error.code
        if getattr(error, "status", None):
            report["http_status"] = error.status
        if getattr(error, "retry_after", 0):
            report["retry_after"] = error.retry_after
    except genie_mcp.ToolFailure:
        report["status"] = "mcp_error"
    report["latency_ms"] = round(1000 * (perf_counter() - started))
    return report
