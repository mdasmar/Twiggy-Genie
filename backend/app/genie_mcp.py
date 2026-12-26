"""Per-turn access to the authenticated Twiggy MCP server."""

import os
import re
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator
from mcp import Client
from mcp.client.oauth import BearerAuth


APPROVED_TOOLS = frozenset({
    "search_restaurants", "get_menu", "add_to_cart", "view_cart", "update_cart",
    "preview_order", "place_order", "track_order", "cancel_order", "get_preferences",
})


class ToolFailure(Exception):
    """A safe message for the agent, without raw transport or database details."""


def connect(token: str) -> Client:
    port = os.getenv("PORT", "8000")
    if not port.isascii() or not port.isdecimal() or len(port) > 5 or not 1 <= int(port) <= 65535:
        raise ToolFailure("Invalid application port.")
    url = os.getenv("GENIE_MCP_URL") or f"http://127.0.0.1:{port}/mcp"
    endpoint = urlsplit(url)
    local = endpoint.hostname in {"127.0.0.1", "localhost", "::1"}
    if (not endpoint.hostname or endpoint.username is not None or endpoint.path != "/mcp"
            or endpoint.query or endpoint.fragment
            or not (endpoint.scheme == "https" or (local and endpoint.scheme == "http"))):
        raise ToolFailure("Invalid MCP endpoint configuration.")
    if not token.strip():
        raise ToolFailure("Please sign in again.")
    return Client(url, auth=BearerAuth(token), mode="legacy", input_required_max_rounds=0)


def inline_schema(schema: dict) -> dict:
    """Expand the local Pydantic definitions used by update_cart."""
    definitions = schema.get("$defs", {})

    def expand(value, seen):
        if isinstance(value, list):
            return [expand(item, seen) for item in value]
        if not isinstance(value, dict):
            return value
        result = {}
        if "$ref" in value:
            ref = value["$ref"]
            key = ref.removeprefix("#/$defs/")
            if not ref.startswith("#/$defs/") or key not in definitions or key in seen:
                raise ToolFailure("Unsupported tool schema.")
            result.update(expand(definitions[key], seen | {key}))
        for name, item in value.items():
            if name not in ("$defs", "$ref", "title", "default"):
                result[name] = expand(item, seen)
        return result

    return expand(schema, set())


async def discover(client: Client) -> dict:
    listing = await client.list_tools()
    tools = {tool.name: tool for tool in listing.tools if tool.name in APPROVED_TOOLS}
    if tools.keys() != APPROVED_TOOLS or any(not t.output_schema for t in tools.values()):
        raise ToolFailure("The ordering service is missing required tools or schemas.")
    return tools


def definition(tool) -> dict:
    parameters = inline_schema(tool.input_schema)
    parameters["additionalProperties"] = False
    return {"type": "function", "function": {
        "name": tool.name, "description": tool.description, "parameters": parameters,
    }}


BUDGET_QUOTE = re.compile(r"Cart total exceeds the active budget: (\d{1,20}), (under|up to) (\d{1,12})\.")


def safe_error(result) -> str:
    text = getattr(result.content[0], "text", "") if result.content else ""
    quote = BUDGET_QUOTE.search(text)
    if quote:
        return quote[0]
    for reason in (
        "Clarify nuts as peanut, tree_nut or both.",
        "The catalogue lacks data for some requested allergens.",
        "Cart total exceeds the active budget", "Dish contains a restricted allergen",
        "Dish does not match your diet", "Restaurant is closed", "Restaurant not found",
        "Restaurant is outside your delivery city", "Cart item not found", "Dish not found",
        "Cart already contains items from another restaurant", "Cannot checkout an empty cart",
        "Delivery coordinates are required", "Confirmation expired", "Cart has changed",
        "Checkout details changed", "Confirmation has already been used",
        "No matching completed order", "Review your existing cart before repeating an order",
        "Order not found", "Order cannot be cancelled at this stage", "Order is already cancelled",
    ):
        if reason in text:
            return reason
    return "The ordering service rejected this request. Check the details."


async def execute(client: Client, tools: dict, name: str, arguments: dict) -> dict:
    """Validate both sides of one MCP call. Never replay an uncertain operation."""
    if name not in APPROVED_TOOLS or name not in tools:
        raise ToolFailure("Unknown tool.")
    tool = tools[name]
    schema = definition(tool)["function"]["parameters"]
    if not Draft202012Validator(schema).is_valid(arguments):
        raise ToolFailure(f"Invalid arguments for {name}. Check the tool schema.")
    result = await client.call_tool(name, arguments)
    if result.is_error:
        raise ToolFailure(safe_error(result))
    data = result.structured_content
    if not isinstance(data, dict) or not Draft202012Validator(tool.output_schema).is_valid(data):
        raise ValueError("Invalid MCP response")
    return data
