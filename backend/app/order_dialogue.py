"""Trusted checkout and order actions. Only the current user's message enters here."""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.genie_mcp import ToolFailure


@dataclass(frozen=True)
class Approval:
    reference: str = field(repr=False)
    expires: datetime
    total: int
    high_value: bool
    second: str | None = field(default=None, repr=False)


PREVIEW = re.compile(
    r"(?:please )?(?:check ?out|(?:place|preview|confirm|submit|show) (?:my |the |this )?order"
    r"|order preview|order now|place it|preview|order (?:this|it)|book (?:it|this)"
    r"|proceed (?:to checkout|with (?:my |the )?order)|let['’]?s order"
    r"|(?:mera )?(?:order|checkout) (?:kar do|kardo|karo|lagao))(?: please)?"
)
APPROVE = {"yes", "yes please", "yes, please", "yes confirm", "yes, confirm", "confirm", "i confirm"}
SECOND = {"confirm again", "yes, confirm again", "yes confirm again"}
REJECT = {"no", "no thanks", "no, thanks", "cancel", "cancel it", "cancel order",
          "cancel my order", "never mind", "nevermind", "stop", "don't order"}


def preview_text(data):
    delivery = data["delivery"]
    destination = ", ".join(filter(None, [delivery["address"], delivery["city"]]))
    lines = [f'Order preview from {data["restaurant_name"]}']
    for item in data["items"]:
        lines.append(f'{item["quantity"]} x {item["dish_name"]} - Rs. {item["subtotal"]}')
    lines.append(f'Total Rs. {data["total"]}. Delivery to {destination}.')
    lines.append(f'Estimated delivery in {delivery["eta_minutes"]} minutes.')
    if data["requires_additional_confirmation"]:
        lines.append("This order needs two separate approvals.")
    lines.append("Reply yes to approve or no to stop.")
    return "\n".join(lines)


def second_prompt(total):
    return (f"First approval received for Rs. {total}. No order placed yet. "
            "Reply confirm again to place it or no to stop.")


async def submit(approval, state, call):
    arguments = {"confirmation_id": approval.reference}
    if approval.second:
        arguments["second_confirmation_id"] = approval.second
    try:
        response = await call("place_order", arguments)
    except ToolFailure as error:
        return f"{error}. Please check your cart and request a fresh preview."
    result = response["result"]
    if result["total"] != approval.total:
        raise ValueError("Inconsistent checkout total")
    if result["status"] == "ADDITIONAL_CONFIRMATION_REQUIRED":
        if (not approval.high_value or approval.second is not None
                or result["confirmation_id"] != approval.reference
                or datetime.fromisoformat(result["expires_at"]) != approval.expires
                or result["second_confirmation_id"] == approval.reference):
            raise ValueError("Inconsistent approval references")
        state.approval = Approval(approval.reference, approval.expires, approval.total,
                                  True, result["second_confirmation_id"])
        return second_prompt(approval.total)
    if result["status"] != "PLACED" or (approval.high_value and not approval.second):
        raise ValueError("Unexpected placement result")
    state.order_id = result["order_id"]
    state.selected = state.restaurant = state.replacing = None
    state.choices.clear()
    state.filters.clear()
    return f'Order #{state.order_id} placed for Rs. {result["total"]}.'


async def handle_order(text, state, call):
    # Consume the pending turn before any await. A lost response must never be replayed.
    previous, state.approval = state.approval, None
    if text.endswith("?") and text.rstrip("?") in APPROVE | SECOND:
        return "I need a clear approval. Please request a fresh preview."
    if previous and text in REJECT:
        return "Checkout stopped. Your cart is unchanged."
    if text in APPROVE or text in SECOND:
        if previous is None or state.pending:
            return "Please request an order preview before confirming."
        if datetime.now(UTC) >= previous.expires:
            return "Confirmation expired. Please request a fresh preview."
        if previous.second and text in APPROVE:
            state.approval = previous
            return second_prompt(previous.total)
        if not previous.second and text in SECOND:
            return "Please request a fresh preview and approve it first."
        return await submit(previous, state, call)

    if text in {"skip confirmation", "skip the confirmation", "place without confirmation"}:
        return "Checkout requires a preview and your explicit approval."
    if PREVIEW.fullmatch(text):
        if state.pending:
            return "Please resolve the pending restriction before checkout."
        try:
            data = await call("preview_order", {})
        except ToolFailure as error:
            if str(error) == "Delivery coordinates are required":
                return "Can you add delivery coordinates to your profile before checkout?"
            raise
        answer = preview_text(data)
        state.approval = Approval(data["confirmation_id"], datetime.fromisoformat(data["expires_at"]),
                                  data["total"], data["requires_additional_confirmation"])
        return answer

    if previous and text.startswith(("yes ", "yes,", "confirm ", "confirm,")):
        return "Checkout paused. Please make any changes and request a fresh preview."
    if text in {"no", "no thanks", "no, thanks", "never mind", "nevermind", "stop"}:
        return "Okay, I won't place an order."

    match = re.fullmatch(
        r"(track|where is|where's|cancel) (?:my |the )?(?:order|it)(?: #?([1-9]\d{0,9}))?", text.rstrip("?")
    )
    if match:
        if match[1] == "cancel" and text.endswith("?"):
            return "To cancel, say cancel order followed by the order number."
        order_id = int(match[2]) if match[2] else state.order_id
        if order_id is None:
            return "Which order number do you mean?"
        name = "cancel_order" if match[1] == "cancel" else "track_order"
        result = await call(name, {"order_id": order_id})
        state.order_id = result["order_id"]
        return f'Order #{state.order_id} status is {result["status"]}.'
    return None
