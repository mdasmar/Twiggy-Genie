"""Resolve explicit user instructions against displayed choices and fresh MCP data."""

import re
from time import monotonic

from app.genie_mcp import ToolFailure
from app.quantity import change_quantity, quantity_change
from app.references import NUMBERS, clarification_choice, position, replacement_reply


NUTS = "Do you mean peanuts, tree nuts, or both?"
NUT_TYPES = {"peanuts": ["peanut"], "peanut": ["peanut"], "tree nuts": ["tree_nut"],
             "both": ["peanut", "tree_nut"]}
BUDGET = re.compile(
    r"\b(under|below|less than|up to|at most|no more than|budget(?: of| is)?)\s*"
    r"(?:rs\.?|\u20b9|inr)?\s*(\d{1,3}(?:,\d{3})+|\d{1,9})\b(?![.,]\d|\s*(?:min|minute|minutes|mins|hours)\b)"
)
EXCLUDE = re.compile(
    r"\b(?:no|without|avoid|allergic to|exclude)\s+([a-z_ -]+?)"
    r"(?=$|[,.;!?]|\s+(?:under|below|up to|please|for|with|and add|and show)\b)"
)


READ_ONLY_CART = re.compile(
    r"\b(?:and )?without (?:changing|modifying|editing|updating|touching) (?:my |the )?cart\b"
)


def parse_restrictions(text):
    text = READ_ONLY_CART.sub(",", text)
    budgets = {(int(amount.replace(",", "")), mode in {"under", "below", "less than"})
               for mode, amount in BUDGET.findall(text)}
    if len(budgets) > 1 or any(amount == 0 for amount, _ in budgets):
        raise ToolFailure("What single positive budget should I use for this order?")
    changes = {}
    if budgets:
        amount, strict = budgets.pop()
        changes["budget"] = {"amount": amount, "under": strict}
    labels = []
    for match in EXCLUDE.findall(BUDGET.sub(",", text)):
        labels.extend(re.split(r"\s+(?:and|or)\s+(?:no |without )?", match.strip()))
    labels.extend(re.findall(r"\b(tree nuts?|[a-z_]+)[ -]free\b", text))
    if labels:
        changes["allergens"] = labels
    return changes


def resolve(reference, items, *, selected=None):
    reference = reference.removeprefix("the ").strip()
    if reference in ("", "it", "that", "that one", "another one"):
        matches = [item for item in items if item.get("dish_id") == selected and selected]
        if not selected:
            matches = items
    else:
        index = position(reference)
        if index is not None:
            matches = items[index - 1:index] if index > 0 else []
        else:
            matches = [item for item in items
                       if reference == item.get("dish_id", item.get("id", "")).lower()
                       or reference in item.get("dish_name", item.get("name", "")).lower()]
    if len(matches) != 1:
        raise ToolFailure("Which dish do you mean? Please give its name or list number.")
    return matches[0]


def cart_summary(cart):
    lines = [f'{i}. {item["quantity"]} x {item["dish_name"]} - Rs. {item["subtotal"]}'
             for i, item in enumerate(cart["items"], 1)]
    return "\n".join(lines + [f'Total Rs. {cart["total"]}.'])


async def apply_restrictions(state, cart, changes, call):
    pending = state.pending
    if "allergens" in changes:
        pending["allergens"] = sorted(set(pending.get("allergens", [])) | set(changes["allergens"]))
    if "budget" in changes:
        pending["budget"] = changes["budget"]
    patch = dict(pending)
    if "allergens" in patch:
        patch["allergens"] = sorted(set(cart["current_allergens"]) | set(patch["allergens"]))
        # The MCP server owns catalogue label support and alias handling.
        await call("search_restaurants", {"exclude_allergen": patch["allergens"]})
    await call("update_cart", {"action": "set_restrictions", "restrictions": patch})
    state.pending = {}
    state.browsing_exclusions = ()
    state.filters = {}


async def bind_search_filters(state, call, cart=None):
    """Carry the user's search constraints into the order only on an explicit edit."""
    if not state.filters:
        return
    if cart is None:
        cart = await call("view_cart", {})
    changes = {}
    labels = state.filters.get("exclude_allergen")
    if labels:
        changes["allergens"] = labels
    limit = state.filters.get("budget")
    current = cart["current_budget"]
    strict = state.filters.get("under", False)
    if limit is not None and (
        current is None or limit < current or (limit == current and strict and not cart["budget_under"])
    ):
        changes["budget"] = {"amount": limit, "under": strict}
    if changes:
        await apply_restrictions(state, cart, changes, call)
    else:
        state.filters = {}


async def handle_cart(text, state, call):
    """Return an answer for a resolved turn, otherwise let the model handle discovery."""
    if re.search(r"\b(?:vegetarian|veg)\s+(?:and|or)\s+non[ -]?veg", text):
        return "Do you want vegetarian or non-vegetarian options?"
    if text in {"something nice", "something", "food", "anything", "order something"}:
        return "Which cuisine or dish would you like?"
    if text in {"clear cart", "clear my cart", "empty my cart"}:
        result = await call("update_cart", {"action": "clear"})
        state.selected = None
        return cart_summary(result)
    if text in {"what is my total", "what's my total", "show my cart", "view cart", "my cart"}:
        return cart_summary(await call("view_cart", {}))
    change = quantity_change(text)
    if text.startswith("remove ") and not change:
        cart = await call("view_cart", {})
        item = resolve(text[7:], cart["items"], selected=state.selected_for(cart))
        result = await call("update_cart", {"action": "remove", "dish_id": item["dish_id"]})
        state.selected = None
        return cart_summary(result)

    if text in {"discard the pending restriction", "discard pending restriction"}:
        state.pending = {}
        return "I discarded the unsaved change. Saved restrictions still apply."
    changes = parse_restrictions(text)
    browsing = re.match(r"^(?:show|find|search|browse|recommend|list|suggest)\b", text)
    # Embedded constraints narrow a search. Only a direct instruction edits this cart.
    standalone = BUDGET.fullmatch(text) or EXCLUDE.fullmatch(text) or re.fullmatch(r"[\w -]+[ -]free", text)
    if changes and not standalone and not state.pending:
        browsing = True
    if (browsing and not state.pending and text != "show cheaper options"
            and ("budget" in changes or not re.search(r"\b(?:order|cart|my budget)\b", text))):
        state.filters = {}
        if "budget" in changes:
            state.filters.update(budget=changes["budget"]["amount"], under=changes["budget"]["under"])
        exclusions = set(state.browsing_exclusions).union(changes.get("allergens", []))
        if exclusions:
            state.filters["exclude_allergen"] = sorted(exclusions)
        if changes:
            return None
    if "budget" in changes and not BUDGET.fullmatch(text):
        return "Please state the order limit separately, for example “under 400”."
    labels = state.pending.get("allergens", [])
    if "nuts" in labels and text in NUT_TYPES:
        state.pending["allergens"] = [label for label in labels if label != "nuts"] + NUT_TYPES[text]
    if changes or state.pending:
        cart = await call("view_cart", {})
        if ("nuts" in labels and text not in NUT_TYPES) or "nuts" in changes.get("allergens", []):
            state.pending.update(changes)
            state.pending["allergens"] = sorted(set(labels + changes.get("allergens", [])))
            return NUTS
        try:
            await apply_restrictions(state, cart, changes, call)
        except ToolFailure as error:
            if "lacks data" in str(error):
                return f"{error} Ordering is paused. Do you want to discard the pending restriction?"
            raise
        if text in NUT_TYPES or standalone:
            return "I saved those restrictions for this order."

    if text in {"show cheaper options", "something cheaper", "something less spicy", "less spicy"}:
        if not state.choices:
            return "Which dish should I compare against?"
        anchor = next((d for d in state.choices if d["id"] == state.selected), state.choices[0])
        menu = await call("get_menu", {"restaurant_id": anchor["restaurant_id"], **state.filters})
        if "cheaper" in text:
            return state.show(menu, cheaper=anchor["price"])
        if not anchor["spice_level"]:
            return "The spice level is unspecified. Which dish should I compare against?"
        return state.show(menu, milder=anchor["spice_level"])

    if change:
        result = await change_quantity(change, state, call)
        return cart_summary(result) if isinstance(result, dict) else result

    if state.replacing and replacement_reply(text):
        target, revision = state.replacing
        cart = await call("view_cart", {})
        if cart["revision"] != revision:
            state.replacing = None
            return "Your cart changed. Which dish should I replace?"
        text = f"replace {target.lower()} with {text.removeprefix('with ')}"
    state.replacing = None
    if text.startswith(("replace ", "swap ")):
        parts = re.split(r" (?:with|for) ", text.split(" ", 1)[1], maxsplit=1)
        cart = await call("view_cart", {})
        item = resolve(parts[0], cart["items"], selected=state.selected_for(cart))
        if len(parts) == 1:
            state.replacing = (item["dish_id"], cart["revision"])
            return "Which dish should replace it?"
        choice = resolve(parts[1], state.choices)
        await bind_search_filters(state, call, cart)
        result = await call("update_cart", {"action": "replace", "dish_id": item["dish_id"],
                                            "replacement_dish_id": choice["id"]})
    elif text.startswith("add "):
        reference = text[4:].removesuffix(" to my cart").removesuffix(" to cart")
        quantity = 1
        count = re.fullmatch(r"(\d{1,5}|one|two|three|four|five) (.+)", reference)
        if count and position(reference) is None:
            quantity = NUMBERS[count[1]] if count[1] in NUMBERS else int(count[1])
            reference = count[2].removeprefix("of ")
        if re.fullmatch(r"d\d{4}", reference):
            choice = {"id": reference.upper()}
        else:
            choice = clarification_choice(reference.removeprefix("the "), state.choices, state.selected)
            if not choice:
                if state.choices and quantity > 0:
                    state.pending_add = ([dish.copy() for dish in state.choices], quantity, monotonic() + 120)
                return "Which dish do you mean? Please give its name or list number."
        await bind_search_filters(state, call)
        result = await call("add_to_cart", {"dish_id": choice["id"], "quantity": quantity})
    else:
        return None
    state.selected = choice["id"]
    state.selected_revision = result.get("revision")
    state.restaurant = result["restaurant_id"]
    return cart_summary(result)
