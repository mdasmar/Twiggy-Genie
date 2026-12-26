from sqlalchemy import select
from sqlalchemy.orm import Session

from app.discovery import (
    dish_has_restricted_allergen,
    is_dish_compatible_with_diet,
    is_price_within_budget,
    normalize_allergen_labels,
    validate_allergen_restrictions,
)
from app.models import Cart, CartItem, Dish, User
from app.schemas import CartItemResponse, CartResponse, CartRestrictionsUpdateRequest, CartViewResponse


def get_cart(db: Session, user_id: int) -> CartResponse:
    response, _ = _read_cart(db, user_id)
    return response


def get_cart_view(db: Session, user_id: int) -> CartViewResponse:
    response, cart = _read_cart(db, user_id)
    return CartViewResponse(
        **response.model_dump(),
        current_allergens=cart.current_allergens if cart else [],
        current_budget=cart.current_budget if cart else None,
        budget_under=cart.budget_under if cart else False,
    )


def _read_cart(db: Session, user_id: int) -> tuple[CartResponse, Cart | None]:
    statement = (
        select(Cart, CartItem, Dish).select_from(Cart)
        .outerjoin(CartItem, CartItem.cart_id == Cart.id)
        .outerjoin(Dish, Dish.id == CartItem.dish_id)
        .where(Cart.user_id == user_id)
        .order_by(CartItem.dish_id)
    )
    rows = db.execute(statement).all()
    if not rows:
        return CartResponse(restaurant_id=None, revision=0, items=[], total=0), None
    cart = rows[0][0]
    items = [
        CartItemResponse(
            dish_id=dish.id, dish_name=dish.name, quantity=item.quantity,
            unit_price=dish.price, subtotal=dish.price * item.quantity,
        )
        for _, item, dish in rows if item is not None
    ]
    return CartResponse(
        restaurant_id=cart.restaurant_id, revision=cart.revision,
        items=items, total=sum(item.subtotal for item in items),
    ), cart


class CartDishNotFound(LookupError):
    """The requested dish does not exist."""


class CartDishIneligible(ValueError):
    """The requested dish violates a cart rule."""


def get_eligible_cart_dish(
    db: Session, user: User, dish_id: str, current_allergens: list[str] | None = None,
) -> Dish:
    dish = db.get(Dish, dish_id)
    if dish is None:
        raise CartDishNotFound("Dish not found")
    restaurant = dish.restaurant
    if not restaurant.is_open:
        raise CartDishIneligible("Restaurant is closed")
    if restaurant.city.strip().lower() != user.city.strip().lower():
        raise CartDishIneligible("Restaurant is outside your delivery city")
    if not is_dish_compatible_with_diet(dish, user.diet):
        raise CartDishIneligible("Dish does not match your diet")
    restricted = user.allergens + (current_allergens or [])
    validate_allergen_restrictions(restricted)
    if dish_has_restricted_allergen(dish, restricted):
        raise CartDishIneligible("Dish contains a restricted allergen")
    return dish


class CartBudgetExceeded(ValueError):
    """Keep the public REST error stable and the rejected quote available to MCP."""

    def __init__(self, total, limit, under):
        super().__init__("Cart total exceeds the active budget")
        self.total = total
        self.limit = limit
        self.under = under


def validate_cart_budget(cart: Cart | None, user: User, total: int) -> None:
    current_budget = cart.current_budget if cart is not None else None
    under = cart.budget_under if cart is not None else False
    if not is_price_within_budget(
        total, user.default_budget, requested_budget=current_budget, under=under
    ):
        raise CartBudgetExceeded(total, current_budget or user.default_budget, under)


class CartRestaurantConflict(ValueError):
    """The cart already belongs to a different restaurant."""


def validate_cart_restaurant(cart: Cart | None, dish: Dish) -> None:
    if cart is None or cart.restaurant_id is None:
        return

    if cart.restaurant_id != dish.restaurant_id:
        raise CartRestaurantConflict("Cart already contains items from another restaurant")


def lock_cart_owner(db: Session, user_id: int) -> User:
    statement = (
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return db.execute(statement).scalar_one()


def load_cart_for_mutation(db: Session, user_id: int) -> tuple[User, Cart | None]:
    owner = lock_cart_owner(db, user_id)
    statement = (
        select(Cart)
        .where(Cart.user_id == owner.id)
        .execution_options(populate_existing=True)
    )
    return owner, db.scalar(statement)


def calculate_cart_total(db: Session, cart: Cart) -> int:
    statement = (
        select(CartItem.quantity, Dish.price)
        .join(Dish, Dish.id == CartItem.dish_id)
        .where(CartItem.cart_id == cart.id)
    )
    return sum(units * price for units, price in db.execute(statement))


HIGH_VALUE_ORDER_THRESHOLD = 2_000


def requires_additional_confirmation(total: int) -> bool:
    return total > HIGH_VALUE_ORDER_THRESHOLD


def calculate_addition_total(
    db: Session, cart: Cart | None, dish: Dish, quantity: int,
) -> int:
    current_total = calculate_cart_total(db, cart) if cart is not None else 0
    return current_total + dish.price * quantity


def calculate_quantity_change_total(
    db: Session, cart: Cart, item: CartItem, dish: Dish, quantity: int,
) -> int:
    quantity_delta = quantity - item.quantity
    return calculate_cart_total(db, cart) + dish.price * quantity_delta


class CartQuantityError(ValueError):
    """The requested item quantity cannot be stored."""


def apply_cart_addition(
    db: Session, user_id: int, cart: Cart | None, dish: Dish, quantity: int,
) -> None:
    if quantity <= 0:
        raise CartQuantityError("Quantity must be positive")

    item = db.get(CartItem, (cart.id, dish.id)) if cart is not None else None
    new_quantity = quantity if item is None else item.quantity + quantity
    if new_quantity > 2_147_483_647:
        raise CartQuantityError("Quantity exceeds the database limit")

    if cart is None:
        cart = Cart(user_id=user_id, revision=0)
        db.add(cart)

    if item is None:
        db.add(CartItem(cart=cart, dish_id=dish.id, quantity=new_quantity))
    else:
        item.quantity = new_quantity

    cart.restaurant_id = dish.restaurant_id
    cart.revision += 1


def add_cart_item(
    db: Session, user_id: int, dish_id: str, quantity: int,
) -> CartResponse:
    try:
        owner, cart = load_cart_for_mutation(db, user_id)
        allergens = cart.current_allergens if cart is not None else None
        dish = get_eligible_cart_dish(db, owner, dish_id, allergens)
        validate_cart_restaurant(cart, dish)
        if cart is not None:
            existing_ids = db.scalars(
                select(CartItem.dish_id).where(CartItem.cart_id == cart.id)
            )
            for existing_id in existing_ids:
                if existing_id != dish.id:
                    get_eligible_cart_dish(db, owner, existing_id, allergens)

        total = calculate_addition_total(db, cart, dish, quantity)
        validate_cart_budget(cart, owner, total)
        apply_cart_addition(db, owner.id, cart, dish, quantity)
        db.flush()
        response = get_cart(db, owner.id)
        db.commit()
        return response
    except Exception:
        db.rollback()
        raise


class CartItemNotFound(LookupError):
    """The item is absent from the user's cart."""


def load_cart_item_for_mutation(
    db: Session, user_id: int, dish_id: str,
) -> tuple[User, Cart, CartItem]:
    owner, cart = load_cart_for_mutation(db, user_id)
    if cart is None:
        raise CartItemNotFound("Cart item not found")

    item = db.get(CartItem, (cart.id, dish_id), populate_existing=True)
    if item is None:
        raise CartItemNotFound("Cart item not found")
    return owner, cart, item


def apply_cart_quantity_change(
    db: Session, cart: Cart, item: CartItem, quantity: int,
) -> None:
    if not 0 <= quantity <= 2_147_483_647:
        raise CartQuantityError("Quantity must be between 0 and 2147483647")
    if quantity == item.quantity:
        return

    if quantity == 0:
        remaining_dish_id = db.scalar(
            select(CartItem.dish_id)
            .where(CartItem.cart_id == cart.id, CartItem.dish_id != item.dish_id)
            .limit(1)
        )
        db.delete(item)
        if remaining_dish_id is None:
            cart.restaurant_id = None
    else:
        item.quantity = quantity

    cart.revision += 1


def update_cart_item_quantity(
    db: Session, user_id: int, dish_id: str, quantity: int,
) -> CartResponse:
    try:
        owner, cart, item = load_cart_item_for_mutation(db, user_id, dish_id)
        if quantity > item.quantity:
            allergens = cart.current_allergens
            dish = get_eligible_cart_dish(db, owner, dish_id, allergens)
            validate_cart_restaurant(cart, dish)
            for other_item in cart.items:
                if other_item.dish_id != dish_id:
                    get_eligible_cart_dish(db, owner, other_item.dish_id, allergens)
            total = calculate_quantity_change_total(db, cart, item, dish, quantity)
            validate_cart_budget(cart, owner, total)

        apply_cart_quantity_change(db, cart, item, quantity)
        db.flush()
        response = get_cart(db, owner.id)
        db.commit()
        return response
    except Exception:
        db.rollback()
        raise


def clear_cart(db: Session, user_id: int) -> CartResponse:
    try:
        owner, cart = load_cart_for_mutation(db, user_id)
        if cart is not None and (cart.items or cart.restaurant_id is not None):
            for item in cart.items:
                db.delete(item)
            cart.restaurant_id = None
            cart.revision += 1
            db.flush()

        response = get_cart(db, owner.id)
        db.commit()
        return response
    except Exception:
        db.rollback()
        raise


def calculate_replacement_total(
    db: Session,
    cart: Cart,
    original_item: CartItem,
    original_dish: Dish,
    replacement_dish: Dish,
) -> int:
    price_difference = replacement_dish.price - original_dish.price
    return calculate_cart_total(db, cart) + price_difference * original_item.quantity


def apply_cart_replacement(
    db: Session, cart: Cart, original_item: CartItem, replacement_dish: Dish,
) -> None:
    if original_item.dish_id == replacement_dish.id:
        return

    replacement_item = db.get(
        CartItem, (cart.id, replacement_dish.id), populate_existing=True
    )
    quantity = original_item.quantity
    if replacement_item is not None:
        quantity += replacement_item.quantity
    if quantity > 2_147_483_647:
        raise CartQuantityError("Quantity exceeds the database limit")

    if replacement_item is None:
        db.add(CartItem(cart=cart, dish_id=replacement_dish.id, quantity=quantity))
    else:
        replacement_item.quantity = quantity

    db.delete(original_item)
    cart.revision += 1


def replace_cart_item(
    db: Session, user_id: int, dish_id: str, replacement_dish_id: str,
) -> CartResponse:
    try:
        owner, cart, original_item = load_cart_item_for_mutation(db, user_id, dish_id)
        if dish_id != replacement_dish_id:
            allergens = cart.current_allergens
            replacement = get_eligible_cart_dish(db, owner, replacement_dish_id, allergens)
            validate_cart_restaurant(cart, replacement)
            try:
                get_eligible_cart_dish(db, owner, dish_id, allergens)
            except CartDishIneligible:
                original_ineligible = True
            else:
                original_ineligible = False

            if not original_ineligible:
                for item in cart.items:
                    if item.dish_id not in (dish_id, replacement_dish_id):
                        get_eligible_cart_dish(db, owner, item.dish_id, allergens)
            original_dish = db.get(Dish, dish_id)
            if original_dish is None:
                raise CartDishNotFound("Dish not found")
            if replacement.price >= original_dish.price:
                total = calculate_replacement_total(
                    db, cart, original_item, original_dish, replacement
                )
                validate_cart_budget(cart, owner, total)
            apply_cart_replacement(db, cart, original_item, replacement)
            db.flush()

        response = get_cart(db, owner.id)
        db.commit()
        return response
    except Exception:
        db.rollback()
        raise


def resolve_cart_restrictions(
    cart: Cart | None, data: CartRestrictionsUpdateRequest,
) -> tuple[list[str], int | None, bool]:
    allergens = list(cart.current_allergens) if cart is not None else []
    budget = cart.current_budget if cart is not None else None
    under = cart.budget_under if cart is not None else False

    if "allergens" in data.model_fields_set:
        allergens = sorted(normalize_allergen_labels(data.allergens))
    if "budget" in data.model_fields_set:
        budget = data.budget.amount if data.budget is not None else None
        under = data.budget.under if data.budget is not None else False

    return allergens, budget, under


def validate_cart_restrictions(
    db: Session,
    owner: User,
    cart: Cart | None,
    allergens: list[str],
    budget: int | None,
    under: bool,
) -> None:
    if cart is None or not cart.items:
        return

    for item in cart.items:
        get_eligible_cart_dish(db, owner, item.dish_id, allergens)

    total = calculate_cart_total(db, cart)
    if not is_price_within_budget(
        total, owner.default_budget, requested_budget=budget, under=under
    ):
        raise CartBudgetExceeded(total, budget or owner.default_budget, under)


def update_cart_restrictions(
    db: Session, user_id: int, data: CartRestrictionsUpdateRequest,
) -> CartResponse:
    try:
        owner, cart = load_cart_for_mutation(db, user_id)
        proposed = resolve_cart_restrictions(cart, data)
        if cart is None:
            cart = Cart(
                user_id=owner.id, revision=0, current_allergens=[],
                current_budget=None, budget_under=False,
            )

        current = (cart.current_allergens, cart.current_budget, cart.budget_under)
        if proposed != current:
            validate_cart_restrictions(db, owner, cart, *proposed)
            cart.current_allergens, cart.current_budget, cart.budget_under = proposed
            cart.revision += 1
            db.add(cart)
            db.flush()

        response = get_cart(db, owner.id)
        db.commit()
        return response
    except Exception:
        db.rollback()
        raise
