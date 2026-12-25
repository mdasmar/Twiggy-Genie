from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.cart import CartRestaurantConflict, get_eligible_cart_dish
from app.cart import load_cart_for_mutation, validate_cart_budget, validate_cart_restaurant
from app.cart import requires_additional_confirmation
from app.delivery import estimate_dish_delivery, resolve_delivery_location
from app.discovery import combine_allergen_restrictions
from app.models import Cart, Dish, OrderConfirmation, User
from app.schemas import AdditionalConfirmationResponse
from app.schemas import CartItemResponse, OrderDeliveryResponse
from app.schemas import OrderConfirmationSnapshot
from app.schemas import OrderPreviewResponse
from app.schemas import OrderRestrictionsSnapshot


class EmptyCartError(ValueError):
    """Checkout requires a non-empty cart."""


def load_checkout_cart(db: Session, user_id: int) -> tuple[User, Cart]:
    owner, cart = load_cart_for_mutation(db, user_id)

    if cart is None or not cart.items:
        raise EmptyCartError("Cannot checkout an empty cart")

    return owner, cart


def validate_checkout_dishes(db: Session, owner: User, cart: Cart) -> dict[str, Dish]:
    if cart.restaurant_id is None:
        raise CartRestaurantConflict("Cart has no restaurant")

    statement = (
        select(Dish)
        .where(Dish.id.in_([item.dish_id for item in cart.items]))
        .options(joinedload(Dish.restaurant, innerjoin=True))
        .execution_options(populate_existing=True)
    )
    dishes = {dish.id: dish for dish in db.scalars(statement)}

    for item in cart.items:
        dish = get_eligible_cart_dish(
            db, owner, item.dish_id, cart.current_allergens
        )
        validate_cart_restaurant(cart, dish)

    return dishes


def calculate_checkout_total(
    owner: User, cart: Cart, dishes: dict[str, Dish],
) -> int:
    total = 0

    for item in cart.items:
        dish = dishes[item.dish_id]
        total += dish.price * item.quantity

    validate_cart_budget(cart, owner, total)
    return total


class DeliveryLocationError(ValueError):
    """Checkout requires a resolvable delivery location."""


def calculate_checkout_eta(
    owner: User, dishes: dict[str, Dish],
) -> tuple[float, int, Literal["profile", "city_reference"]]:
    location = resolve_delivery_location(
        owner.city, owner.lat, owner.lng, is_eval=owner.is_eval
    )

    slowest_dish = max(dishes.values(), key=lambda dish: dish.prep_minutes)
    restaurant = slowest_dish.restaurant

    estimate = estimate_dish_delivery(
        restaurant.lat, restaurant.lng, slowest_dish.prep_minutes, location
    )

    if estimate is None:
        raise DeliveryLocationError("Delivery coordinates are required")

    return estimate


@dataclass
class CheckoutResult:
    owner: User
    cart: Cart
    dishes: dict[str, Dish]
    total: int
    distance_km: float
    eta_minutes: int
    eta_source: Literal["profile", "city_reference"]


def validate_checkout(db: Session, user_id: int) -> CheckoutResult:
    owner, cart = load_checkout_cart(db, user_id)
    dishes = validate_checkout_dishes(db, owner, cart)
    total = calculate_checkout_total(owner, cart, dishes)
    distance, eta, source = calculate_checkout_eta(owner, dishes)

    return CheckoutResult(
        owner=owner,
        cart=cart,
        dishes=dishes,
        total=total,
        distance_km=distance,
        eta_minutes=eta,
        eta_source=source,
    )


def build_preview_items(
    checkout: CheckoutResult,
) -> list[CartItemResponse]:
    items = []

    for item in sorted(checkout.cart.items, key=lambda item: item.dish_id):
        dish = checkout.dishes[item.dish_id]

        items.append(
            CartItemResponse(
                dish_id=dish.id,
                dish_name=dish.name,
                quantity=item.quantity,
                unit_price=dish.price,
                subtotal=dish.price * item.quantity,
            )
        )

    return items


def build_preview_delivery(
    checkout: CheckoutResult,
) -> OrderDeliveryResponse:
    return OrderDeliveryResponse(
        city=checkout.owner.city,
        address=checkout.owner.address,
        distance_km=checkout.distance_km,
        eta_minutes=checkout.eta_minutes,
        eta_source=checkout.eta_source,
    )


def build_restrictions_snapshot(
    checkout: CheckoutResult,
) -> OrderRestrictionsSnapshot:
    owner = checkout.owner
    cart = checkout.cart

    allergens = combine_allergen_restrictions(
        owner.allergens, cart.current_allergens
    )

    budget = owner.default_budget
    if cart.current_budget is not None:
        budget = cart.current_budget

    return OrderRestrictionsSnapshot(
        diet=owner.diet,
        allergens=sorted(allergens),
        budget=budget,
        budget_under=cart.budget_under,
    )

def build_confirmation_snapshot(
    checkout: CheckoutResult,
) -> OrderConfirmationSnapshot:
    owner = checkout.owner
    first_item = checkout.cart.items[0]
    restaurant = checkout.dishes[first_item.dish_id].restaurant

    location = resolve_delivery_location(
        owner.city, owner.lat, owner.lng, is_eval=owner.is_eval
    )
    if location is None:
        raise DeliveryLocationError("Delivery coordinates are required")

    return OrderConfirmationSnapshot(
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        restaurant_city=restaurant.city,
        items=build_preview_items(checkout),
        total=checkout.total,
        delivery=build_preview_delivery(checkout),
        delivery_lat=location[0],
        delivery_lng=location[1],
        restrictions=build_restrictions_snapshot(checkout),
        requires_additional_confirmation=requires_additional_confirmation(
            checkout.total
        ),
    )


def build_order_confirmation(
    checkout: CheckoutResult,
) -> OrderConfirmation:
    snapshot = build_confirmation_snapshot(checkout)
    created_at = datetime.now(UTC)

    return OrderConfirmation(
        id=uuid4(),
        user_id=checkout.owner.id,
        cart_id=checkout.cart.id,
        cart_revision=checkout.cart.revision,
        preview_snapshot=snapshot.model_dump(mode="json"),
        created_at=created_at,
        expires_at=created_at + timedelta(minutes=5),
    )


def create_order_confirmation(
    db: Session, user_id: int,
) -> OrderConfirmation:
    checkout = validate_checkout(db, user_id)
    confirmation = build_order_confirmation(checkout)

    db.add(confirmation)
    db.flush()

    return confirmation


def build_order_preview_response(
    confirmation: OrderConfirmation,
) -> OrderPreviewResponse:
    snapshot = OrderConfirmationSnapshot.model_validate(
        confirmation.preview_snapshot
    )

    return OrderPreviewResponse(
        confirmation_id=confirmation.id,
        expires_at=confirmation.expires_at,
        restaurant_id=snapshot.restaurant_id,
        restaurant_name=snapshot.restaurant_name,
        items=snapshot.items,
        total=snapshot.total,
        delivery=snapshot.delivery,
        requires_additional_confirmation=(
            snapshot.requires_additional_confirmation
        ),
    )


def preview_order(
    db: Session, user_id: int,
) -> OrderPreviewResponse:
    try:
        confirmation = create_order_confirmation(db, user_id)
        response = build_order_preview_response(confirmation)
        db.commit()
        return response
    except Exception:
        db.rollback()
        raise


class ConfirmationExpiredError(ValueError):
    """The confirmation has expired."""


def validate_confirmation_expiration(
    confirmation: OrderConfirmation,
    now: datetime,
) -> None:
    if now >= confirmation.expires_at:
        raise ConfirmationExpiredError(
            "Confirmation expired. Please preview your order again."
        )


class InvalidConfirmationError(ValueError):
    """The requested confirmation is invalid."""


def load_order_confirmation(
    db: Session, user_id: int, confirmation_id: UUID,
) -> OrderConfirmation:
    statement = (
        select(OrderConfirmation)
        .where(
            OrderConfirmation.id == confirmation_id,
            OrderConfirmation.user_id == user_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    confirmation = db.scalar(statement)

    if confirmation is None:
        raise InvalidConfirmationError("Invalid confirmation ID")

    return confirmation


class ConfirmationConsumedError(ValueError):
    """The confirmation has already been used."""


def validate_confirmation_unused(
    confirmation: OrderConfirmation,
) -> None:
    if confirmation.consumed_at is not None:
        raise ConfirmationConsumedError(
            "Confirmation has already been used."
        )


class StaleConfirmationError(ValueError):
    """The confirmation no longer matches the checkout."""


def validate_confirmation_cart(
    confirmation: OrderConfirmation, cart: Cart,
) -> None:
    if (
        confirmation.cart_id != cart.id
        or confirmation.cart_revision != cart.revision
    ):
        raise StaleConfirmationError(
            "Cart has changed. Please preview your order again."
        )


def validate_confirmation_snapshot(
    confirmation: OrderConfirmation,
    checkout: CheckoutResult,
) -> None:
    original = OrderConfirmationSnapshot.model_validate(
        confirmation.preview_snapshot
    )
    current = build_confirmation_snapshot(checkout)

    if original != current:
        raise StaleConfirmationError(
            "Checkout details changed. Please preview your order again."
        )


def validate_order_confirmation(
    db: Session,
    user_id: int,
    confirmation_id: UUID,
) -> tuple[OrderConfirmation, CheckoutResult]:
    checkout = validate_checkout(db, user_id)
    confirmation = load_order_confirmation(
        db, user_id, confirmation_id
    )

    validate_confirmation_unused(confirmation)
    validate_confirmation_expiration(
        confirmation, datetime.now(UTC)
    )
    validate_confirmation_cart(confirmation, checkout.cart)
    validate_confirmation_snapshot(confirmation, checkout)

    return confirmation, checkout


def record_first_approval(
    db: Session,
    confirmation: OrderConfirmation,
    checkout: CheckoutResult,
) -> None:
    if not requires_additional_confirmation(checkout.total):
        raise InvalidConfirmationError(
            "Additional confirmation is not required."
        )

    if confirmation.first_approved_at is not None:
        raise InvalidConfirmationError(
            "First approval has already been recorded."
        )

    now = datetime.now(UTC)
    validate_confirmation_expiration(confirmation, now)

    confirmation.first_approved_at = now
    confirmation.second_confirmation_id = uuid4()
    db.flush()


def handle_first_approval(
    db: Session,
    confirmation: OrderConfirmation,
    checkout: CheckoutResult,
) -> AdditionalConfirmationResponse:
    if confirmation.first_approved_at is None:
        record_first_approval(db, confirmation, checkout)

    if confirmation.second_confirmation_id is None:
        raise InvalidConfirmationError(
            "Second confirmation reference is missing."
        )

    return AdditionalConfirmationResponse(
        status="ADDITIONAL_CONFIRMATION_REQUIRED",
        confirmation_id=confirmation.id,
        second_confirmation_id=confirmation.second_confirmation_id,
        expires_at=confirmation.expires_at,
        total=checkout.total,
    )


def validate_second_confirmation(
    confirmation: OrderConfirmation,
    second_confirmation_id: UUID | None,
) -> None:
    if confirmation.first_approved_at is None:
        raise InvalidConfirmationError(
            "First approval is required."
        )

    if second_confirmation_id is None:
        raise InvalidConfirmationError(
            "Second confirmation ID is required."
        )

    if second_confirmation_id != confirmation.second_confirmation_id:
        raise InvalidConfirmationError(
            "Invalid second confirmation ID."
        )


def process_order_approval(
    db: Session,
    user_id: int,
    confirmation_id: UUID,
    second_confirmation_id: UUID | None = None,
) -> AdditionalConfirmationResponse | tuple[OrderConfirmation, CheckoutResult]:
    confirmation, checkout = validate_order_confirmation(
        db, user_id, confirmation_id
    )

    if requires_additional_confirmation(checkout.total):
        if second_confirmation_id is None:
            return handle_first_approval(db, confirmation, checkout)

        validate_second_confirmation(
            confirmation, second_confirmation_id
        )

    elif second_confirmation_id is not None:
        raise InvalidConfirmationError(
            "Additional confirmation is not required."
        )

    return confirmation, checkout
