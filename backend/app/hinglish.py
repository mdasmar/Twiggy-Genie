"""Normalize only user input. Approval and edit grammars must match the whole turn."""
import re

from app.references import ORDINALS, SAME, position

MARKERS = re.compile(
    r"\b(?:kuchh*|bh(?:oo|u+)kh?|khaa?ne|koi|mujhe|mera|meri|mere|mujhko|chahiye|dikha\w*|karo|karna|kardo|wala|wali|"
    r"haan|han|nahi|nahin|mat|abhi|hai|hain|andar|tak|pich\w*|kya|se|bina|khana|batao|"
    r"iski|isko|hata|kar do|naashta|nashta|teekha|tikha|baje)\b"
)
COUNT = {"ek": "1", "do": "2", "teen": "3", "char": "4", "chaar": "4", "paanch": "5"}
PAUSE = "Please clarify the request. Nothing was changed."


def normalize(text):
    if not MARKERS.search(text):
        return text
    # Never derive authorization by stripping filler, negations or question marks.
    if re.fullmatch(r"ha+n,? (?:order|confirm) (?:karo|kar do|kardo)", text):
        return "yes"
    if re.fullmatch(r"(?:dobara|phir se) confirm (?:karo|kar do|kardo)", text):
        return "confirm again"
    if re.fullmatch(r"(?:nahi|nahin)(?:,? cancel (?:karo|kar do))?", text):
        return "no"
    if re.match(r"^(?:ha+n|nahi|nahin)\b", text) or re.search(r"\bmat\b", text):
        return PAUSE
    if re.fullmatch(r"(?:mera )?order (?:confirm|preview) (?:karo|kar do|dikhao)", text):
        return "checkout"
    if re.fullmatch(r"(?:mera )?order (?:kaha[n]? (?:tak )?(?:hai|pahucha|pahuncha)|track karo)\??", text):
        return "track order"
    if re.fullmatch(r"(?:mera )?order cancel (?:karo|kar do)", text):
        return "cancel order"
    if re.fullmatch(r"(?:mera )?usual (?:order|dinner) (?:dikhao|batao)\??", text):
        return "show my usual dinner" if "dinner" in text else "show my usual"
    if re.fullmatch(r"pichh?li baar (?:maine )?kya (?:order kiya|mangaya)(?: tha)?\??", text):
        return "what did i order last time"
    text = re.sub(r"\b(?:anda|ande)\b", "egg", text)
    text = re.sub(r"\b(?:moongfali|mungfali)\b", "peanut", text)
    allergy = re.fullmatch(
        r"(?:mujhe |mujhko )?([\w ]+?)(?: se| ki)? allergy hai(?:[, ]+(.+))?", text
    )
    if allergy:
        if not allergy[2]:
            return "no " + allergy[1]
        # Carry the exclusion even if the rest of the request needs clarification.
        text = f"{allergy[2]}, without {allergy[1]}"
    elif "allergy" in text:
        return PAUSE
    if re.search(r"\b(?:nahi|nahin)\b", text):
        restriction = re.fullmatch(r"(?:mujhe )?([\w]+|tree nuts?) nahi[n]?(?: hona)?(?: chahiye)?", text)
        return "no " + restriction[1] if restriction else PAUSE
    selection = re.fullmatch(r"(.+?) (?:cart mein )?add (?:karo|kar do|kardo|karna)", text)
    if selection:
        if selection[1] in SAME:
            return "add " + selection[1]
        index = position(selection[1])
        if index in ORDINALS.values():
            return "add the " + list(ORDINALS)[index - 1] + " one"
        if index is not None:
            return "add " + selection[1]
    quantity = re.fullmatch(r"(?:iski |isko )?(?:quantity )?(\w+) (?:kar do|kardo)", text)
    if quantity and (quantity[1] in COUNT or quantity[1].isdecimal()):
        return "make it " + COUNT.get(quantity[1], quantity[1])
    remove = re.fullmatch(r"([a-z0-9 ]+?) (?:hata do|hatao|remove karo)", text)
    if remove:
        return "remove " + remove[1]
    if re.fullmatch(r"(?:abhi )?kya (?:khaun|khau|khaoon|khana chahiye)\??", text):
        return "what should i eat now"
    # Browsing vocabulary never produces a write or an approval.
    text = re.sub(r"\b(?:teekha|tikha|teekhi)\b", "spicy", text)
    text = re.sub(r"\b(?:naashta|nashta)\b", "breakfast", text)
    text = re.sub(r"\b(?:halka|halki)\b", "light", text)
    text = re.sub(r"\b(\d+) (?:rupaye |rs )?(?:ke andar|tak)\b", r"up to \1", text)
    text = re.sub(r"\b(\d+) se (?:kam|kum)\b", r"under \1", text)
    text = re.sub(r"\b(?:bina )(tree nuts?|\w+)\b", r"without \1,", text)
    text = re.sub(r"\b(?:kuchh*|bh(?:oo|u+)kh?|khaa?ne|koi|mujhe|mujhko|acha|achha|chahiye|dikhao|dikha do|batao|"
                  r"suggest karo|recommend karo|khana|abhi)\b", " ", text)
    return "find " + " ".join(text.split())


def localize(answer, state):
    """Keep verified names, amounts, status strings and item rows intact."""
    if not state.hinglish:
        return answer
    if answer == PAUSE:
        return "Thoda clear batayein. Maine kuch change nahi kiya."
    if state.approval:
        if state.approval.second:
            return (f"Rs. {state.approval.total} ke liye pehli approval mili. Order abhi place nahi hua. "
                    "Doosri approval ke liye ‘dobara confirm karo’ ya rokne ke liye ‘nahi’ likhein.")
        return "Order check kar lein. ‘Haan, order kar do’ ya ‘nahi’ likhein.\n" + answer
    if answer.startswith("No typical "):
        return "Is meal ke liye exact match nahi mila. Abhi ye options available hain:\n" + answer.partition("\n")[2]
    if " picks from restaurants open now," in answer:
        return "Abhi khule restaurants se meal aur rating ke hisaab se ye options hain:\n" + answer.partition("\n")[2]
    if answer.startswith("I found no matching"):
        return "Abhi aapke filters mein koi dish nahi mili. Kya badalna chahenge?"
    if answer.startswith("I saved"):
        return "Is order ke liye aapki restrictions save kar li hain."
    if answer.startswith("I found no delivered"):
        return "Abhi koi matching delivered order nahi mila. Kya try karna chahenge?"
    if answer.startswith("No repeated"):
        return "Abhi koi usual meal nahi mila. Pichla order dikhau?"
    if answer.startswith("Your last delivered order was "):
        return "Pichli baar aapne ye order kiya tha: " + answer.removeprefix("Your last delivered order was ")
    if answer.startswith("You ordered this meal "):
        return re.sub(r"^You ordered this meal (\d+) times from (.+?)\. At current prices, ",
                      r"Aapne ye meal \1 baar order kiya tha. Restaurant: \2. Aaj ka price: ",
                      answer).replace(" costs Rs.", " — Rs.")
    if answer.startswith(("Checkout stopped", "Okay, I won't")):
        return "Theek hai, order place nahi kiya."
    if answer.startswith("Please request an order preview"):
        return "Pehle order preview dekhein, phir confirm karein."
    if answer.startswith("Order #"):
        return answer.replace(" status is ", " ka status hai ").replace(" placed for ", " place ho gaya, total ")
    if answer.startswith("Cart total exceeds"):
        return "Cart ka total aapke budget se zyada hai."
    if answer.startswith("Dish contains a restricted allergen"):
        return "Is dish mein aapka restricted allergen hai."
    if answer.startswith("Dish does not match"):
        return "Ye dish aapki diet se match nahi karti."
    if answer.startswith("Do you mean peanuts"):
        return "Peanut, tree nuts ya dono avoid karne hain?"
    if answer.startswith("The catalogue lacks"):
        return "Is allergy ke liye catalogue mein kaafi data nahi hai. Pehle restriction clear karein."
    if answer.startswith("Which dish"):
        return "Kaunsi dish? Naam ya list number batayein."
    if "Total Rs." in answer:
        return "Aapka cart:\n" + answer
    if state.choices and "1. " in answer:
        return "Aapke liye ye options hain:\n" + answer
    return answer
