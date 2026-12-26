"""Match only the list shown in this conversation, never a model-suggested index."""

import re
from time import monotonic

ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}
NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
POSITIONS = {**ORDINALS, **NUMBERS, "pehla": 1, "pahla": 1, "pehli": 1, "pahli": 1,
             "dusra": 2, "dusri": 2, "doosra": 2, "doosri": 2, "teesra": 3,
             "teesri": 3, "chautha": 4, "chauthi": 4, "paanchva": 5, "paanchvi": 5}


SAME = {"wahi wala", "wohi wala", "same one", "that one", "usko", "jo pehle dikhaya tha",
        "previous option", "the same one", "the previous option"}


def replacement_reply(text):
    return (not text.endswith("?") and
            (text.startswith("with ") or text.removeprefix("the ").removesuffix(" one") in ORDINALS))


def position(text):
    text = re.sub(r" (?:wala|wali) (option|item|dish|choice)$", r" \1", text)
    match = re.fullmatch(
        r"(?:the )?(?:(?:option|item|dish|choice) )?(?:number )?#?\s*"
        r"(\d{1,3}|[a-z]+)(?: (?:one|option|item|dish|choice|wala|wali))?", text
    )
    if match:
        word = match[1]
        return int(word) if word.isdecimal() else POSITIONS.get(word)
    ordinal = re.fullmatch(r"(?:the )?(1st|2nd|3rd|4th|5th)(?: (?:one|option|item|dish))?", text)
    return int(ordinal[1][0]) if ordinal else None


def label(dish, choices):
    name, restaurant = dish["name"], dish["restaurant_name"]
    if sum(d["name"] == name and d["restaurant_name"] == restaurant for d in choices) > 1:
        name += f' [{dish["id"]}]'
    eta = dish.get("eta_minutes")
    suffix = f" ({eta} min)" if eta else ""
    return f'{name} at {restaurant} - Rs. {dish["price"]}{suffix}'


def clarification_choice(text, choices, selected=None):
    if text in SAME:
        if len(choices) == 1 and not selected:
            return choices[0]
        return next((dish for dish in choices if dish["id"] == selected), None)
    index = position(text)
    if index is not None:
        return choices[index - 1] if 1 <= index <= len(choices) else None
    numbered = re.fullmatch(r"(\d{1,3})[.)] (.+)", text)
    if numbered:
        index, text = int(numbered[1]), numbered[2]
    matches = []
    for number, dish in enumerate(choices, 1):
        if index is not None and index != number:
            continue
        name = dish.get("name", "").lower()
        names = {name}
        if "restaurant_name" in dish:
            names.add(f'{name} at {dish["restaurant_name"].lower()}')
            full = label(dish, choices).lower()
            names.update((full, full.split(" - rs. ")[0], re.sub(r" \(\d+ min\)$", "", full)))
        if text and text in names:
            matches.append(dish)
    return matches[0] if len(matches) == 1 else None


def resume_add(text, state):
    pending, state.pending_add = state.pending_add, None
    if not pending or state.approval or state.pending:
        return None
    choices, quantity, deadline = pending
    if choices != state.choices or monotonic() >= deadline:
        return None
    choice = clarification_choice(text, choices, state.selected)
    if choice:
        return f'add {quantity} {choice["id"].lower()}'
