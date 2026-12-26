"""Ground simple food requests in the authenticated catalogue search."""

import re

from app.cart_dialogue import BUDGET, EXCLUDE
from app.meals import score


CUISINES = ("north indian", "south indian", "street food", "chinese", "seafood", "desserts", "healthy")
DIETS = {"vegetarian": "veg", "veg": "veg", "jain": "jain", "eggetarian": "eggetarian",
         "non vegetarian": "nonveg", "non veg": "nonveg", "nonveg": "nonveg"}
DISH = re.compile(r"(?:(?:chicken|egg|paneer|prawn|fish|mutton|mushroom|cheese|tofu|potato) )?"
                  r"(?:fried rice|biryani|curry|dosa|noodles|soup|pizza|burger|sandwich|salad|pasta)")


HUNGER = set("hungry starving famished ravenous peckish eat bhook bhookh bhukh bhuk khane khana kha khila".split())
REQUEST = set("suggest recommend find get show dikhao batao give having".split())
OPEN_ENDED = set("something anything kuch koi meal food".split())
FILLER = set("""
    i i'm im am we are me us you a an some need want would could can to what for like feel feeling available
    tasty good nice really very options please right now yar kuchh bahut bohot bhi achha acha accha mann
    ka ko dikha do hai hain laga lagi lag rahi raha mujhe karo kar mein kya sakta sakti hu hun um uh hey
""".split())


def food_tokens(text):
    for word in text.strip(" ?!").replace("’", "'").replace(",", " ").split():
        yield word, re.sub(r"([ah])\1+", r"\1", word)


def food_words(text):
    """Retain original spelling for possible dish names, restrictions and prices."""
    filler = HUNGER | REQUEST | OPEN_ENDED | FILLER
    return [word for word, normalized in food_tokens(text) if normalized not in filler]


def food_intent(text):
    """Recognize hunger first. Unknown words require interpretation with the original context."""
    words = {normalized for _, normalized in food_tokens(text)}
    if words & {"add", "remove", "order", "cart", "cancel", "checkout", "replace", "usual", "repeat"}:
        return None
    if not (words & HUNGER or (words & REQUEST and words & OPEN_ENDED)):
        return None
    if words - HUNGER - REQUEST - OPEN_ENDED - FILLER:
        return "scoped"
    return "generic"


def search_hints(message):
    """Only recover a read when the whole request is understood. Leave complex turns to the model."""
    text = " ".join(message.lower().split()).strip(" .!?")
    # These restrictions have already been bound to the cart or the conversation.
    text = EXCLUDE.sub(" ", BUDGET.sub(" ", text))
    text = re.sub(r"\b(?:for )?(?:breakfast|lunch|dinner|late night|evening snacks?)\b", " ", text)
    text = re.sub(r"\b(?:tree nuts?|\w+)[ -]free\b", " ", text)
    text = re.sub(r"\b(?:show|find|suggest|recommend|get|order|please|i want|i am|me|a|some|something"
                  r"|for (?:two|one|\d+)|breakfast|lunch|dinner|meal|food|options)\b", " ", text)
    text = " ".join(text.replace(",", " ").replace("-", " ").split())
    text = text.replace("jain friendly", "jain")
    hints = {}
    eta = re.search(r"\b(?:that arrives in|within|in) (\d+) (?:mins?|minutes?)\b", text)
    if eta:
        hints["max_eta_minutes"] = int(eta[1])
        text = text.replace(eta[0], "").strip()
    if "spicy" in text.split():
        hints["spicy_only"] = True
        text = re.sub(r"\bspicy\b", "", text).strip()
    for diet, value in sorted(DIETS.items(), key=lambda pair: -len(pair[0])):
        if text == diet or text.startswith(diet + " "):
            hints["diet"] = value
            text = text[len(diet):].strip()
            break
    if text == "dessert":
        text = "desserts"
    if text in CUISINES:
        hints["cuisine"] = text.title()
    elif DISH.fullmatch(text):
        hints["dish_name"] = text
    elif text:
        return {}
    return hints


async def recommend(state, hints, arguments, search, remaining):
    """Use the same scoped MCP search for native calls and incomplete read-only replies."""
    if remaining < 1:
        return "I reached the tool limit. Please narrow your request."
    filters = {key: arguments[key] for key in ("min_rating", "max_eta_minutes", "diet", "spicy_only")
               if arguments.get(key) is not None}
    if "meal" in hints:
        # Preserve specific user requests. A generic meal label is not a dish name.
        for key in ("dish_name", "cuisine"):
            value = arguments.get(key)
            if (isinstance(value, str) and value.strip() and value.lower() != hints["meal"]
                    and value.lower() in hints.get("query", "").lower()):
                filters[key] = value
    filters.update(hints)
    filters.pop("query", None)
    filters.update(state.filters)
    excluded = arguments.get("exclude_allergen") or []
    if not isinstance(excluded, list) or not all(isinstance(a, str) for a in excluded):
        return "Which allergens should I exclude?"
    if excluded:
        filters["exclude_allergen"] = sorted(set(excluded) | set(filters.get("exclude_allergen", [])))
    result = await search(filters)
    answer = state.show(result)
    if "meal" in hints and state.choices:
        meal = hints["meal"]
        if score(state.choices[0]["name"], meal, hints.get("light", False)):
            reason = f"{meal.title()} picks from restaurants open now, ranked by meal fit and rating."
        else:
            reason = f"No typical {meal} picks available. Here are eligible alternatives open now."
        return reason + "\n" + answer
    if state.choices or remaining < 2:
        return answer
    # A specific topping can be unavailable or restricted. Keep the same base dish.
    ingredient, _, family = hints.get("dish_name", "").partition(" ")
    if family not in {"fried rice", "pizza", "sandwich", "burger", "dosa", "pasta"}:
        return answer
    filters = dict(filters, dish_name=family)
    if ingredient == "egg":
        filters["exclude_allergen"] = sorted(set(filters.get("exclude_allergen", [])) | {ingredient})
    alternative = state.show(await search(filters))
    if state.choices:
        return f"No exact match. Other {family} options within your filters:\n{alternative}"
    return answer
