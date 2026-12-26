"""Whole-turn quantity instructions. Never take quantities from model output."""

import re
from dataclasses import dataclass
from typing import Literal

from app.hinglish import COUNT
from app.references import NUMBERS
from app.genie_mcp import BUDGET_QUOTE, ToolFailure


@dataclass(frozen=True)
class QuantityChange:
    mode: Literal["set", "increase", "decrease", "double"]
    amount: int = 1


def quantity_change(text):
    text = text.removeprefix("please ").removesuffix(" please").strip(", ")
    if text in {"double it", "double that", "double the quantity", "make it double"}:
        return QuantityChange("double")
    if re.fullmatch(r"(?:add )?another (?:serving|portion)", text):
        return QuantityChange("increase")
    if text in {"add another", "add another one", "another one", "quantity badha do",
                "increase it", "increase the quantity"}:
        return QuantityChange("increase")

    words = text.split()
    if not words:
        return None
    # Only accept one count in a complete quantity instruction.
    for i, word in enumerate(words):
        number = str(NUMBERS.get(word, COUNT.get(word, word)))
        if not re.fullmatch(r"[0-9]{1,6}", number):
            continue
        words[i] = "#"
        phrase = " ".join(words)
        amount = int(number)
        if re.fullmatch(r"(?:make (?:it|that)|set (?:it|the quantity|quantity) to) #", phrase):
            return QuantityChange("set", amount)
        if amount == 0:
            return None
        if re.fullmatch(r"(?:add )?# more(?: servings?| portions?)?|# aur(?: (?:add (?:kar do|kardo|karo)|de do|chahiye))?", phrase):
            return QuantityChange("increase", amount)
        if re.fullmatch(r"remove #(?: servings?| portions?)?|# kam (?:kar do|kardo|karo)", phrase):
            return QuantityChange("decrease", amount)
        change = re.fullmatch(r"(increase|reduce|decrease|raise|lower) (?:it|that|the quantity|quantity) by #", phrase)
        if change:
            mode = "increase" if change[1] in {"increase", "raise"} else "decrease"
            return QuantityChange(mode, amount)
        return None
    return None


async def change_quantity(change, state, call):
    cart = await call("view_cart", {})
    items = cart["items"]
    if not items:
        return "Your cart is empty. Which dish would you like to add?"
    selected = state.selected_for(cart)
    item = next((row for row in items if row["dish_id"] == selected), None)
    if len(items) == 1:
        item = items[0]
    if item is None:
        return f'Your cart has {len(items)} dishes. Which dish should I change?'
    current = item["quantity"]
    quantity = change.amount
    if change.mode == "increase":
        quantity = current + change.amount
    elif change.mode == "double":
        quantity = current * 2
    elif change.mode == "decrease":
        quantity = current - change.amount
    if quantity > 2_147_483_647:
        return "That quantity is too large. Please choose a smaller quantity."
    if quantity < 0:
        return f'Your cart has only {current} × {item["dish_name"]}. How many should remain?'
    try:
        result = await call("update_cart", {"action": "set_quantity",
                                            "dish_id": item["dish_id"], "quantity": quantity})
    except ToolFailure as error:
        quote = BUDGET_QUOTE.fullmatch(str(error))
        if not quote:
            raise
        total, mode, limit = int(quote[1]), quote[2], int(quote[3])
        difference = total - limit
        if state.hinglish:
            reason = f"Rs. {difference} zyada" if difference else "limit se kam hona chahiye"
            return (f"Rs. {total} ka total hota. Budget Rs. {limit} hai ({reason}). "
                    "Cart nahi badla. Saste options ke liye “show cheaper options” boliye.")
        reason = f"Rs. {difference} over" if difference else "exactly at the excluded limit"
        return (f"That would total Rs. {total}, {reason} (budget {mode} Rs. {limit}). "
                "Your cart is unchanged. Say “show cheaper options” to compare.")
    state.selected = item["dish_id"] if quantity else None
    state.selected_revision = result.get("revision")
    return result
