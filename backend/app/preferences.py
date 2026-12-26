"""Owner-scoped order memory. Only delivered receipts contribute evidence."""
from collections import Counter
from datetime import UTC, datetime, timedelta, timezone

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app import cart, orders
from app.models import Cart, Order
from app.schemas import CartItemResponse


class CurrentItem(CartItemResponse):
    restaurant_id: str
    spice_level: int


class Preference(BaseModel):
    order_id: int | None = None
    restaurant: str | None = None
    frequency: int = 0
    purchased: list[CartItemResponse] = Field(default_factory=list)
    current: list[CurrentItem] = Field(default_factory=list)
    total: int | None = None
    reason: str | None = None


def completed(db, owner_id, dinner=False):
    history = db.scalars(
        select(Order).where(Order.user_id == owner_id, Order.cancelled_at.is_(None))
        .options(selectinload(Order.items)).order_by(Order.placed_at.desc(), Order.id.desc())
    )
    now = datetime.now(UTC)
    india = timezone(timedelta(hours=5, minutes=30))
    return [o for o in history if orders.get_order_status(o, now) == "DELIVERED"
            and (not dinner or 18 <= o.placed_at.astimezone(india).hour < 23)]


def rank(history, mode):
    # Counter keeps insertion order for ties. History arrives newest first.
    latest = {}
    counts = Counter()
    for order in history:
        key = order.restaurant_id
        if mode != "restaurants":
            key = (key, tuple(sorted((i.dish_id, i.quantity) for i in order.items)))
        latest.setdefault(key, order)
        counts[key] += 1
    if mode == "last":
        return [(history[0], 1)] if history else []
    return [(latest[key], count) for key, count in counts.most_common()]


def validate_basket(db, owner, basket, order):
    current = []
    if not order.items:
        raise cart.CartDishIneligible("No matching completed order")
    for item in sorted(order.items, key=lambda row: row.dish_id):
        dish = cart.get_eligible_cart_dish(
            db, owner, item.dish_id, basket.current_allergens if basket else None
        )
        if dish.restaurant_id != order.restaurant_id:
            raise cart.CartDishIneligible("The menu has changed")
        current.append((dish, item.quantity))
    total = sum(d.price * quantity for d, quantity in current)
    cart.validate_cart_budget(basket, owner, total)
    return current, total


def preferences(db, owner, mode, dinner):
    basket = db.scalar(select(Cart).where(Cart.user_id == owner.id))
    ranked = rank(completed(db, owner.id, dinner), mode)
    response = Preference()
    for order, count in ranked:
        response = Preference(order_id=order.id, restaurant=order.restaurant_name, frequency=count)
        if mode == "restaurants":
            return response
        if mode == "last":
            response.purchased = orders.build_order_item_responses(order)
        try:
            items, total = validate_basket(db, owner, basket, order)
        except (cart.CartBudgetExceeded, cart.CartDishIneligible, cart.CartDishNotFound) as exc:
            response.reason = str(exc)
            if mode == "recommend":
                continue
            return response
        if mode != "last":
            response.restaurant = items[0][0].restaurant.name
        response.current = [
            CurrentItem(dish_id=d.id, dish_name=d.name, unit_price=d.price,
                        quantity=q, subtotal=q * d.price, restaurant_id=d.restaurant_id,
                        spice_level=d.spice_level) for d, q in items
        ]
        response.total = total
        return response
    return response


def repeat_order(db, owner_id, order_id):
    """Recheck under the normal cart lock and add the entire basket or nothing."""
    try:
        owner, basket = cart.load_cart_for_mutation(db, owner_id)
        if cart.get_cart(db, owner.id).items:
            raise cart.CartDishIneligible("Review your existing cart before repeating an order")
        order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == owner.id))
        if not order or orders.get_order_status(order, datetime.now(UTC)) != "DELIVERED":
            raise cart.CartDishIneligible("No matching completed order")
        items, _ = validate_basket(db, owner, basket, order)
        if basket is None:
            basket = Cart(user_id=owner.id, revision=0)
            db.add(basket)
        for dish, quantity in items:
            cart.apply_cart_addition(db, owner.id, basket, dish, quantity)
        db.flush()
        result = cart.get_cart(db, owner.id)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
