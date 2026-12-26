"""Only explicit, standalone reorder instructions can change a cart."""

import re

from app.cart_dialogue import cart_summary


def describe(state, data, mode, dinner=False):
    if mode in {"usual", "recommend"}:
        state.choices = []
        state.restaurant = None
    if not data.get("order_id"):
        period = " dinner" if dinner else ""
        return f"I found no delivered{period} orders yet. What would you like to try?"
    count = data["frequency"]
    restaurant = data["restaurant"]
    if mode == "restaurants":
        if count < 2:
            return "I haven't seen repeated visits yet, so I can't identify a favourite."
        return f"Your most frequent restaurant is {restaurant} with {count} delivered orders."
    if mode == "last":
        items = ", ".join(f'{i["quantity"]} × {i["dish_name"]}' for i in data["purchased"])
        return f"Your last delivered order was {items} from {restaurant}."
    if mode == "usual" and count < 2:
        return "No repeated meal yet. Would you like to review your last order?"
    if not data["current"]:
        return "I couldn't find a matching past meal within your current restrictions and availability."
    state.restaurant = data["current"][0]["restaurant_id"]
    state.choices = [
        dict(id=i["dish_id"], name=i["dish_name"], price=i["unit_price"],
             restaurant_id=i["restaurant_id"], spice_level=i["spice_level"],
             restaurant_name=restaurant) for i in data["current"]
    ]
    reason = f"You ordered this meal {count} times" if count > 1 else "Based on one delivered meal"
    items = ", ".join(f'{i["quantity"]} × {i["dish_name"]}' for i in data["current"])
    return f"{reason} from {restaurant}. At current prices, {items} costs Rs. {data['total']}."


async def handle_memory(text, state, call):
    request = text.removeprefix("please ").removesuffix(" please")
    usual = re.fullmatch(r"(?:order|get|add) my usual(?: dinner)?", request)
    repeat = request in {"repeat my last order", "reorder my last order"}
    show_usual = request in {"show my usual", "show my usual dinner"}
    if show_usual:
        mode = "usual"
    elif usual or repeat:
        mode = "usual" if usual else "last"
    elif re.fullmatch(r"what did i order last time|what was my last order", request.rstrip("?")):
        mode = "last"
    elif re.fullmatch(r"(?:do i have any |what are my |my )?favou?rite restaurants?", request.rstrip("?")):
        mode = "restaurants"
    elif re.fullmatch(r"(?:recommend|suggest) (?:something |a meal )?based on my (?:past|previous) orders",
                      request.rstrip("?")):
        mode = "recommend"
    else:
        return None
    if state.pending or (state.filters and (usual or repeat or show_usual or mode == "recommend")):
        return "Please resolve or apply your current search restrictions before using a past meal."
    dinner = request.endswith(" dinner")
    data = await call("get_preferences", {"mode": mode, "dinner": dinner})
    answer = describe(state, data, mode, dinner)
    if not (usual or repeat) or not data.get("order_id") or (usual and data["frequency"] < 2):
        return answer
    if not data["current"]:
        return "I can't repeat that meal now. " + data["reason"]
    cart = await call("update_cart", {"action": "repeat", "order_id": data["order_id"]})
    state.selected = cart["items"][0]["dish_id"] if len(cart["items"]) == 1 else None
    state.choices = []
    state.restaurant = cart["restaurant_id"]
    return f"{answer}\nUpdated cart:\n{cart_summary(cart)}\nSay checkout to review before ordering."
