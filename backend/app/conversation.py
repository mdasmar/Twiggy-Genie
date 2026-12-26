"""Bounded, process-local conversation state. No credentials or database sessions."""

from contextlib import contextmanager
from dataclasses import dataclass, field
from time import monotonic

from app.order_dialogue import Approval
from app.references import label


@dataclass
class Conversation:
    history: list[dict] = field(default_factory=list)
    choices: list[dict] = field(default_factory=list)
    selected: str | None = None
    selected_revision: int | None = None
    focused: str | None = None
    restaurant: str | None = None
    order_id: int | None = None
    approval: Approval | None = field(default=None, repr=False)
    pending_add: tuple[list[dict], int, float] | None = None
    replacing: tuple[str, int] | None = None
    filters: dict = field(default_factory=dict)
    browsing_exclusions: tuple[str, ...] = ()
    pending: dict = field(default_factory=dict)
    hinglish: bool = False
    touched: float = field(default_factory=monotonic)

    def selected_for(self, cart):
        if self.selected_revision is not None and self.selected_revision != cart["revision"]:
            return None
        return self.selected

    def remember(self, message, answer, turns):
        self.history.extend([
            {"role": "user", "content": message[:2000]},
            {"role": "assistant", "content": answer[:2000]},
        ])
        del self.history[:-2 * turns]

    def show(self, result, *, cheaper=None, milder=None):
        if "restaurants" in result:
            dishes = [dict(dish, restaurant_name=row["name"])
                      for row in result["restaurants"] for dish in row["matching_dishes"]]
        elif result["is_open"]:
            dishes = [dict(dish, restaurant_name=result["restaurant_name"])
                      for dish in result["dishes"]]
        else:
            dishes = []
        if cheaper is not None:
            dishes = sorted((d for d in dishes if d["price"] < cheaper), key=lambda d: d["price"])
        if milder is not None:
            dishes = [d for d in dishes if 0 < d["spice_level"] < milder]
        # A menu keeps catalogue order. Search prefers distinct dishes before variants.
        unique, variants = [], []
        ids, names = set(), set()
        for dish in dishes:
            if dish["id"] in ids:
                continue
            ids.add(dish["id"])
            key = (dish["restaurant_id"], dish["name"].casefold())
            if "restaurants" in result and key in names:
                variants.append(dish)
            else:
                unique.append(dish)
            names.add(key)
        self.pending_add = None
        self.focused = None
        self.choices = (unique + variants)[:5]
        if not self.choices:
            self.restaurant = None
            return "I found no matching dishes. Which preference would you like to change?"
        self.restaurant = self.choices[0]["restaurant_id"] if len({
            dish["restaurant_id"] for dish in self.choices
        }) == 1 else None
        return "\n".join(f"{i}. {label(dish, self.choices)}"
                         for i, dish in enumerate(self.choices, 1))


class ConversationStore:
    """Use one worker. Eviction or restart forgets dialogue, never the MCP cart."""

    def __init__(self, capacity=256, ttl=1800):
        self.capacity = capacity
        self.ttl = ttl
        self.sessions = {}
        self.busy = set()

    def invalidate_approvals(self, user_id):
        for (owner, _), state in self.sessions.items():
            if owner == user_id:
                state.approval = None
                state.pending_add = None
                state.focused = None

    @contextmanager
    def acquire(self, user_id, conversation_id):
        # One in-flight turn per owner because conversations share the same cart.
        if user_id in self.busy:
            yield None
            return
        now = monotonic()
        for key, state in list(self.sessions.items()):
            if key[0] not in self.busy and now - state.touched >= self.ttl:
                del self.sessions[key]
        key = (user_id, conversation_id)
        if key not in self.sessions and len(self.sessions) >= self.capacity:
            inactive = [k for k in self.sessions if k[0] not in self.busy]
            if not inactive:
                yield None
                return
            del self.sessions[min(inactive, key=lambda k: self.sessions[k].touched)]
        state = self.sessions.setdefault(key, Conversation())
        self.busy.add(user_id)
        try:
            yield state
        finally:
            state.touched = monotonic()
            self.busy.remove(user_id)
