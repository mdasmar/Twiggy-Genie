from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.checkout import process_order_approval
from app.checkout import validate_confirmation_expiration
from app.checkout import validate_confirmation_unused
from app.models import Cart, Order, OrderConfirmation, OrderItem
from app.schemas import AdditionalConfirmationResponse
from app.schemas import CartItemResponse
from app.schemas import OrderConfirmationSnapshot
from app.schemas import OrderDeliveryResponse, OrderDetailResponse
from app.schemas import OrderPlacementResponse
from app.schemas import OrderSummaryResponse


def build_order_items(
    snapshot: OrderConfirmationSnapshot,
) -> list[OrderItem]:
    items = []

    for item in snapshot.items:
        order_item = OrderItem(
            dish_id=item.dish_id,
            dish_name=item.dish_name,
            unit_price=item.unit_price,
            quantity=item.quantity,
        )
        items.append(order_item)

    return items


def build_order(
    confirmation: OrderConfirmation,
    placed_at: datetime,
) -> Order:
    snapshot = OrderConfirmationSnapshot.model_validate(
        confirmation.preview_snapshot
    )

    delivery = snapshot.delivery.model_dump(mode="json")
    delivery["lat"] = str(snapshot.delivery_lat)
    delivery["lng"] = str(snapshot.delivery_lng)

    return Order(
        user_id=confirmation.user_id,
        confirmation_id=confirmation.id,
        cart_id=confirmation.cart_id,
        cart_revision=confirmation.cart_revision,
        restaurant_id=snapshot.restaurant_id,
        restaurant_name=snapshot.restaurant_name,
        restaurant_city=snapshot.restaurant_city,
        total=snapshot.total,
        delivery_snapshot=delivery,
        placed_at=placed_at,
        items=build_order_items(snapshot),
    )


def consume_confirmation(
    confirmation: OrderConfirmation,
    placed_at: datetime,
) -> None:
    validate_confirmation_unused(confirmation)
    validate_confirmation_expiration(confirmation, placed_at)

    confirmation.consumed_at = placed_at


def clear_purchased_cart(db: Session, cart: Cart) -> None:
    for item in cart.items:
        db.delete(item)

    cart.restaurant_id = None
    cart.current_allergens = []
    cart.current_budget = None
    cart.budget_under = False
    cart.revision += 1


def finalize_order(
    db: Session,
    confirmation: OrderConfirmation,
    cart: Cart,
) -> OrderPlacementResponse:
    placed_at = datetime.now(UTC)
    order = build_order(confirmation, placed_at)
    db.add(order)

    consume_confirmation(confirmation, placed_at)
    clear_purchased_cart(db, cart)
    db.flush()

    return OrderPlacementResponse(
        status="PLACED",
        order_id=order.id,
        total=order.total,
        placed_at=placed_at,
    )


def place_order(
    db: Session,
    user_id: int,
    confirmation_id: UUID,
    second_confirmation_id: UUID | None = None,
) -> AdditionalConfirmationResponse | OrderPlacementResponse:
    try:
        approval = process_order_approval(
            db, user_id, confirmation_id, second_confirmation_id
        )

        if isinstance(approval, AdditionalConfirmationResponse):
            db.commit()
            return approval

        confirmation, checkout = approval
        response = finalize_order(db, confirmation, checkout.cart)
        db.commit()
        return response
    except Exception:
        db.rollback()
        raise


def build_order_summary(order: Order) -> OrderSummaryResponse:
    return OrderSummaryResponse(
        order_id=order.id,
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant_name,
        restaurant_city=order.restaurant_city,
        total=order.total,
        placed_at=order.placed_at,
        status=get_order_status(order, datetime.now(UTC)),
    )


def build_order_item_responses(order: Order) -> list[CartItemResponse]:
    items = []

    for item in sorted(order.items, key=lambda item: item.dish_id):
        items.append(
            CartItemResponse(
                dish_id=item.dish_id,
                dish_name=item.dish_name,
                quantity=item.quantity,
                unit_price=item.unit_price,
                subtotal=item.unit_price * item.quantity,
            )
        )

    return items


def build_order_detail(order: Order) -> OrderDetailResponse:
    summary = build_order_summary(order)
    items = build_order_item_responses(order)
    snapshot = order.delivery_snapshot

    delivery = OrderDeliveryResponse(
        city=snapshot["city"],
        address=snapshot["address"],
        distance_km=snapshot["distance_km"],
        eta_minutes=snapshot["eta_minutes"],
        eta_source=snapshot["eta_source"],
    )

    return OrderDetailResponse(
        **summary.model_dump(),
        items=items,
        delivery=delivery,
    )


def get_order_history(
    db: Session,
    user_id: int,
) -> list[OrderSummaryResponse]:
    statement = (
        select(Order)
        .where(Order.user_id == user_id)
        .order_by(Order.placed_at.desc(), Order.id.desc())
    )

    orders = db.scalars(statement).all()

    return [build_order_summary(order) for order in orders]


class OrderNotFound(LookupError):
    """The requested order is unavailable to this user."""


def get_order_detail(
    db: Session,
    user_id: int,
    order_id: int,
) -> OrderDetailResponse:
    statement = (
        select(Order)
        .where(
            Order.id == order_id,
            Order.user_id == user_id,
        )
    )

    order = db.scalar(statement)

    if order is None:
        raise OrderNotFound("Order not found")

    return build_order_detail(order)


def get_order_status(order: Order, now: datetime) -> str:
    if order.cancelled_at is not None:
        return "CANCELLED"

    elapsed = (now - order.placed_at).total_seconds()

    if elapsed >= 120:
        return "DELIVERED"
    if elapsed >= 90:
        return "OUT_FOR_DELIVERY"
    if elapsed >= 60:
        return "PREPARING"
    if elapsed >= 30:
        return "ACCEPTED"

    return "PLACED"


class OrderCancellationError(ValueError):
    """The order cannot be cancelled in its current state."""


def validate_order_cancellation(order: Order, now: datetime) -> None:
    status = get_order_status(order, now)

    if status == "CANCELLED":
        raise OrderCancellationError("Order is already cancelled")

    if now < order.placed_at or status not in ("PLACED", "ACCEPTED"):
        raise OrderCancellationError(
            "Order cannot be cancelled at this stage"
        )


def load_order_for_cancellation(
    db: Session,
    user_id: int,
    order_id: int,
) -> Order:
    statement = (
        select(Order)
        .where(
            Order.id == order_id,
            Order.user_id == user_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    order = db.scalar(statement)

    if order is None:
        raise OrderNotFound("Order not found")

    return order


def cancel_order(
    db: Session,
    user_id: int,
    order_id: int,
) -> OrderSummaryResponse:
    try:
        order = load_order_for_cancellation(db, user_id, order_id)
        now = datetime.now(UTC)

        validate_order_cancellation(order, now)
        order.cancelled_at = now
        db.flush()

        response = build_order_summary(order)
        db.commit()
        return response
    except Exception:
        db.rollback()
        raise
