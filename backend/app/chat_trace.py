"""One request's public events and evaluation counters. Never retain arguments."""

import math
from time import perf_counter

from app import genie_mcp


LABELS = {
    "search_restaurants": "Finding restaurants",
    "get_menu": "Checking the menu",
    "view_cart": "Reading your cart",
    "get_preferences": "Checking your past orders",
    "add_to_cart": "Adding a dish",
    "update_cart": "Updating your cart",
    "preview_order": "Checking your order",
    "place_order": "Submitting approval",
    "track_order": "Checking order status",
    "cancel_order": "Requesting cancellation",
}


class TurnTrace:
    def __init__(self, emit=None):
        self.has_listener = emit is not None
        self.emit = emit or (lambda event, data: None)
        self.started = perf_counter()
        self.tools = []
        self.attempts = []
        self.model_calls = 0
        self.provider_errors = []
        self.blocked = []
        self.usage = []
        self.costs = []

    def error(self, code):
        self.emit("error", {"code": code})

    def block(self, code):
        self.blocked.append(code)
        self.error(code)

    def record_response(self, response):
        usage = getattr(response, "usage", None)
        fields = getattr(usage, "model_fields_set", set())
        self.usage.append({key: getattr(usage, key, None) for key in fields
                           if key in {"prompt_tokens", "completion_tokens", "total_tokens"}})
        cost = (getattr(response, "_hidden_params", None) or {}).get("response_cost")
        if isinstance(cost, (float, int)) and math.isfinite(cost) and cost >= 0:
            self.costs.append(cost)

    def metrics(self):
        def total(key):
            values = [entry.get(key) for entry in self.usage]
            if values and len(values) == self.model_calls and all(type(v) is int for v in values):
                return sum(values)
            return None

        return {
            "provider_attempts": self.attempts,
            "latency_ms": round((perf_counter() - self.started) * 1000),
            "model_calls": self.model_calls, "tool_calls": len(self.tools), "tools": self.tools,
            "input_tokens": total("prompt_tokens"), "output_tokens": total("completion_tokens"),
            "total_tokens": total("total_tokens"),
            "estimated_cost_usd": sum(self.costs) if self.costs and len(self.costs) == self.model_calls else None,
            "provider_errors": self.provider_errors, "guardrail_blocks": self.blocked,
            # A rejected attempt is not evidence that a constraint was violated.
            "constraint_violations": None,
        }

    async def execute(self, client, tools, name, arguments):
        self.emit("tool_start", {"name": name, "label": LABELS[name]})
        outcome = "unknown"
        try:
            data = await genie_mcp.execute(client, tools, name, arguments)
            outcome = "success"
        except genie_mcp.ToolFailure as error:
            outcome = "rejected"
            for rule, reason in (("diet", "does not match your diet"),
                                 ("allergen", "restricted allergen"),
                                 ("allergen", "Clarify nuts"),
                                 ("allergen", "lacks data"),
                                 ("budget", "exceeds the active budget")):
                if reason in str(error):
                    self.blocked.append(rule)
                    break
            raise
        finally:
            item = {"name": name, "outcome": outcome}
            self.tools.append(item)
            self.emit("tool_result", item)

        if not self.has_listener:
            return data
        if name in {"add_to_cart", "update_cart", "view_cart"}:
            self.emit("cart_updated" if name != "view_cart" else "cart_snapshot", {
                "total": data["total"], "revision": data["revision"],
                "items": [{key: row[key] for key in ("dish_id", "dish_name", "quantity",
                                                     "unit_price", "subtotal")} for row in data["items"]],
            })
        if name in {"track_order", "cancel_order"}:
            self.emit("order_status", {"order_id": data["order_id"], "status": data["status"]})
        return data

    def checkout(self, name, data, state):
        # Called only after the trusted dialogue has checked the MCP response.
        if not self.has_listener:
            return
        if name == "preview_order":
            delivery = data["delivery"]
            self.emit("order_preview", {
                "restaurant_name": data["restaurant_name"], "total": data["total"],
                "items": [{key: row[key] for key in ("dish_name", "quantity", "unit_price", "subtotal")}
                          for row in data["items"]],
                "delivery": {key: delivery[key] for key in ("city", "address", "eta_minutes")},
                "requires_additional_confirmation": data["requires_additional_confirmation"],
            })
        if state.approval:
            self.emit("confirmation_required", {
                "stage": 2 if state.approval.second else 1, "total": state.approval.total,
                "expires_at": state.approval.expires.isoformat(),
            })
        elif name == "place_order" and data["result"]["status"] == "PLACED":
            self.emit("order_placed", {"order_id": state.order_id, "total": data["result"]["total"]})
            self.emit("cart_updated", {"total": 0, "items": []})
