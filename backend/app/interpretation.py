"""Bridge between a user's words and untrusted native tool proposals."""

import re

from app.references import position


def direct_command(text):
    """Strip only polite edges of complete commands, never questions or approvals."""
    clean = re.sub(r"^(?:(?:please|kindly|yaar|hey|genie)[, ]+)+", "", text)
    clean = re.sub(r"[, ]+(?:please|thanks|pls|yaar)$", "", clean)
    # A basket instruction needs both an imperative and an explicit destination.
    move = re.fullmatch(r"(?:put|pop|drop|add) (.+?) (?:in|into|to) (?:my |the )?(?:cart|basket)", clean)
    if move and position(move[1]) is not None:
        return "add " + move[1]
    if clean.startswith(("add ", "make ", "increase ", "reduce ", "decrease ", "double ",
                         "remove ", "replace ", "swap ", "show ", "find ", "track ")):
        return clean
    return text


def redact_private_text(text):
    """Filter likely private inputs before sending free text or history to a provider."""
    text = re.sub(r"(?i)\b(?:bearer|password|api[_ -]?key|token|address|confirmation[_ ]?id)\b"
                  r"[\s:=]+.*", "[private]", text, flags=re.S)
    return re.sub(r"\S+@\S+|\beyJ[\w-]*\.[\w-]+\.[\w-]+|\bsk-[\w-]+|"
                  r"\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b", "[private]", text)


def proposal_prompt(name, arguments, choices, cart):
    """An interpretation can suggest an explicit next command, never grant permission."""
    if name == "cancel_order":
        return "Which order do you want to cancel? Please say cancel order and its number."
    if name == "add_to_cart":
        for i, dish in enumerate(choices, 1):
            if arguments.get("dish_id") == dish["id"] and arguments.get("quantity") == 1:
                return f'Did you mean {dish["name"]}? Say “add option {i}” to add one.'
        return "Which dish should I add? Please say add and its displayed number."
    if arguments.get("action") == "set_restrictions":
        return "What limit or exclusion should I use? State it directly, for example “under 400”."
    if cart and len(cart["items"]) == 1:
        item = cart["items"][0]
        if item["dish_id"] == arguments.get("dish_id"):
            return (f'You have {item["quantity"]} × {item["dish_name"]}. '
                    'Say “make it” followed by the quantity you want, or “remove it”.')
    return "Which cart item should change, and what quantity would you like?"
