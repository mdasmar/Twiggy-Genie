from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from unittest.mock import patch

import pytest
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.cart import add_cart_item, get_cart
from app.cart import update_cart_restrictions
from app.checkout import ConfirmationConsumedError
from app.checkout import EmptyCartError
from app.checkout import InvalidConfirmationError
from app.checkout import StaleConfirmationError
from app.checkout import preview_order
from app.db import SessionLocal
from app.models import Cart
from app.models import Dish
from app.models import Order, OrderConfirmation, User
from app.models import OrderItem
from app.models import Restaurant
from app.orders import OrderCancellationError, validate_order_cancellation
from app.orders import OrderNotFound, get_order_detail
from app.orders import build_order
from app.orders import cancel_order
from app.orders import get_order_history
from app.orders import get_order_status
from app.orders import place_order
from app.schemas import CartRestrictionsUpdateRequest


def test_successful_order_placement(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    add_cart_item(db_session, user_id, "D0001", 2)
    original = add_cart_item(db_session, user_id, "D0005", 1)
    preview = preview_order(db_session, user_id)

    result = place_order(db_session, user_id, preview.confirmation_id)

    order = db_session.get(Order, result.order_id)
    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    cart = get_cart(db_session, user_id)

    assert result.status == "PLACED"
    assert order.user_id == user_id
    assert order.total == result.total == 972
    assert len(order.items) == 2
    assert confirmation.consumed_at == order.placed_at
    assert cart.items == []
    assert cart.revision == original.revision + 1


def test_high_value_order_placement(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, "D0001", 7)
    preview = preview_order(db_session, user_id)

    first = place_order(db_session, user_id, preview.confirmation_id)

    assert first.status == "ADDITIONAL_CONFIRMATION_REQUIRED"
    assert first.total == 2401
    assert get_cart(db_session, user_id) == original
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None

    result = place_order(
        db_session, user_id, preview.confirmation_id,
        first.second_confirmation_id,
    )

    order = db_session.get(Order, result.order_id)
    assert result.status == "PLACED"
    assert order.total == result.total == 2401
    assert order.user_id == user_id
    assert get_cart(db_session, user_id).items == []


def test_order_placement_rollback(db_session, monkeypatch):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, "D0001", 2)
    preview = preview_order(db_session, user_id)
    inserted_ids = []

    def fail_commit():
        order = db_session.scalar(select(Order).where(Order.user_id == user_id))
        assert order is not None
        assert len(order.items) == 1
        inserted_ids.append(order.id)
        raise RuntimeError("Simulated commit failure")

    monkeypatch.setattr(db_session, "commit", fail_commit)
    with pytest.raises(RuntimeError, match="Simulated commit failure"):
        place_order(db_session, user_id, preview.confirmation_id)

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert db_session.get(Order, inserted_ids[0]) is None
    assert db_session.get(OrderItem, (inserted_ids[0], "D0001")) is None
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == original


def test_purchased_cart_restrictions_reset(db_session):
    owner = User(
        is_eval=True, city="Bengaluru", diet="veg",
        allergens=["peanut"], default_budget=500,
    )
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    add_cart_item(db_session, user_id, "D0001", 1)
    restrictions = CartRestrictionsUpdateRequest(
        allergens=["milk"], budget={"amount": 800, "under": True},
    )
    original = update_cart_restrictions(db_session, user_id, restrictions)
    preview = preview_order(db_session, user_id)
    place_order(db_session, user_id, preview.confirmation_id)

    cart = db_session.scalar(select(Cart).where(Cart.user_id == user_id))
    assert cart.current_allergens == []
    assert cart.current_budget is None
    assert cart.budget_under is False
    assert cart.restaurant_id is None
    assert cart.revision == original.revision + 1
    assert owner.allergens == ["peanut"]
    assert owner.default_budget == 500


def test_placement_wrong_owner(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    other = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add_all([owner, other])
    db_session.flush()

    owner_id = owner.id
    other_id = other.id

    owner_cart = add_cart_item(db_session, owner_id, "D0001", 1)
    other_cart = add_cart_item(db_session, other_id, "D0001", 1)
    preview = preview_order(db_session, owner_id)

    with pytest.raises(InvalidConfirmationError):
        place_order(db_session, other_id, preview.confirmation_id)

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert get_cart(db_session, owner_id) == owner_cart
    assert get_cart(db_session, other_id) == other_cart
    assert get_order_history(db_session, owner_id) == []
    assert get_order_history(db_session, other_id) == []


def test_reject_reused_confirmation(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)
    result = place_order(db_session, user_id, preview.confirmation_id)

    new_cart = add_cart_item(db_session, user_id, "D0001", 1)

    with pytest.raises(ConfirmationConsumedError):
        place_order(db_session, user_id, preview.confirmation_id)

    orders = db_session.scalars(
        select(Order).where(Order.user_id == user_id)
    ).all()

    assert len(orders) == 1
    assert orders[0].id == result.order_id
    assert get_cart(db_session, user_id) == new_cart


def test_immediate_duplicate_placement(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)
    result = place_order(db_session, user_id, preview.confirmation_id)
    cleared_cart = get_cart(db_session, user_id)

    with pytest.raises(EmptyCartError):
        place_order(db_session, user_id, preview.confirmation_id)

    orders = db_session.scalars(
        select(Order).where(Order.user_id == user_id)
    ).all()

    assert len(orders) == 1
    assert orders[0].id == result.order_id
    assert cleared_cart.items == []
    assert get_cart(db_session, user_id) == cleared_cart


@pytest.mark.parametrize("different_previews", [False, True])
def test_concurrent_placement(committed_cart_owner, different_previews):
    user_id = committed_cart_owner
    with SessionLocal() as db:
        add_cart_item(db, user_id, "D0001", 1)
        preview = preview_order(db, user_id)
        first_id = preview.confirmation_id
        second_id = first_id
        if different_previews:
            second_id = preview_order(db, user_id).confirmation_id
            assert first_id != second_id
            first = db.get(OrderConfirmation, first_id)
            second = db.get(OrderConfirmation, second_id)
            assert first.cart_revision == second.cart_revision
    start = Barrier(2, timeout=10)

    def place_one(confirmation_id):
        with SessionLocal() as db:
            db.connection().exec_driver_sql("SET LOCAL lock_timeout = '10s'")
            start.wait()
            try:
                return place_order(db, user_id, confirmation_id)
            except EmptyCartError:
                return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [
            pool.submit(place_one, first_id),
            pool.submit(place_one, second_id),
        ]
        results = [task.result(timeout=30) for task in pending]

    assert results.count(None) == 1
    with SessionLocal() as db:
        assert len(get_order_history(db, user_id)) == 1
        assert get_cart(db, user_id).items == []


def test_multiple_previews_same_cart_revision(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    add_cart_item(db_session, user_id, "D0001", 1)
    first = preview_order(db_session, user_id)
    second = preview_order(db_session, user_id)

    assert first.confirmation_id != second.confirmation_id
    first_record = db_session.get(OrderConfirmation, first.confirmation_id)
    second_record = db_session.get(OrderConfirmation, second.confirmation_id)
    assert first_record.cart_revision == second_record.cart_revision

    result = place_order(db_session, user_id, first.confirmation_id)
    new_cart = add_cart_item(db_session, user_id, "D0001", 1)

    with pytest.raises(StaleConfirmationError, match="Cart has changed"):
        place_order(db_session, user_id, second.confirmation_id)

    orders = db_session.scalars(select(Order).where(Order.user_id == user_id)).all()
    assert len(orders) == 1
    assert orders[0].id == result.order_id
    assert second_record.consumed_at is None
    assert get_cart(db_session, user_id) == new_cart


def test_unique_order_confirmation_id(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)
    result = place_order(db_session, user_id, preview.confirmation_id)

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    duplicate = build_order(confirmation, result.placed_at)
    duplicate.cart_revision += 1

    with pytest.raises(IntegrityError) as error:
        db_session.add(duplicate)
        db_session.flush()

    db_session.rollback()
    assert error.value.orig.sqlstate == "23505"

    orders = db_session.scalars(select(Order).where(Order.user_id == user_id)).all()
    assert len(orders) == 1
    assert orders[0].id == result.order_id


def test_unique_order_cart_revision(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    add_cart_item(db_session, user_id, "D0001", 1)
    first = preview_order(db_session, user_id)
    second = preview_order(db_session, user_id)
    assert first.confirmation_id != second.confirmation_id

    result = place_order(db_session, user_id, first.confirmation_id)
    confirmation = db_session.get(OrderConfirmation, second.confirmation_id)
    duplicate = build_order(confirmation, result.placed_at)

    with pytest.raises(IntegrityError) as error:
        db_session.add(duplicate)
        db_session.flush()

    db_session.rollback()
    assert error.value.orig.sqlstate == "23505"
    assert error.value.orig.diag.constraint_name == "unique_order_cart_revision"

    orders = db_session.scalars(select(Order).where(Order.user_id == user_id)).all()
    assert len(orders) == 1
    assert orders[0].id == result.order_id


def test_order_history_sorting(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    assert get_order_history(db_session, user_id) == []

    base_time = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    order_ids = []

    for minutes in [10, 10, 5]:
        add_cart_item(db_session, user_id, "D0001", 1)
        preview = preview_order(db_session, user_id)
        result = place_order(db_session, user_id, preview.confirmation_id)
        order = db_session.get(Order, result.order_id)
        order.placed_at = base_time + timedelta(minutes=minutes)
        order_ids.append(order.id)
        db_session.flush()

    history = get_order_history(db_session, user_id)
    returned_ids = [order.order_id for order in history]

    assert returned_ids == [order_ids[1], order_ids[0], order_ids[2]]


def test_order_history_user_isolation(db_session):
    alice = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    bob = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add_all([alice, bob])
    db_session.flush()

    alice_id = alice.id
    bob_id = bob.id

    add_cart_item(db_session, alice_id, "D0001", 1)
    alice_preview = preview_order(db_session, alice_id)
    alice_order = place_order(db_session, alice_id, alice_preview.confirmation_id)

    add_cart_item(db_session, bob_id, "D0001", 2)
    bob_preview = preview_order(db_session, bob_id)
    bob_order = place_order(db_session, bob_id, bob_preview.confirmation_id)

    alice_history = get_order_history(db_session, alice_id)
    bob_history = get_order_history(db_session, bob_id)

    assert len(alice_history) == 1
    assert len(bob_history) == 1
    assert alice_history[0].order_id == alice_order.order_id
    assert bob_history[0].order_id == bob_order.order_id


def test_order_detail_ownership(db_session):
    alice = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    bob = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add_all([alice, bob])
    db_session.flush()

    alice_id = alice.id
    bob_id = bob.id

    add_cart_item(db_session, alice_id, "D0001", 1)
    preview = preview_order(db_session, alice_id)
    result = place_order(db_session, alice_id, preview.confirmation_id)

    detail = get_order_detail(db_session, alice_id, result.order_id)
    assert detail.order_id == result.order_id
    assert detail.total == 343

    with pytest.raises(OrderNotFound, match="^Order not found$"):
        get_order_detail(db_session, bob_id, result.order_id)

    missing_id = db_session.scalar(select(func.max(Order.id))) + 1

    with pytest.raises(OrderNotFound, match="^Order not found$"):
        get_order_detail(db_session, alice_id, missing_id)


def test_historical_order_items(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    dish = Dish(
        id="TEST_HISTORY_DISH", restaurant_id="R001", name="Original Dosa",
        veg_type="veg", jain_friendly=False, spice_level=2,
        allergens=[], price=300, prep_minutes=15, rating=4,
    )
    db_session.add_all([owner, dish])
    db_session.flush()
    user_id = owner.id

    add_cart_item(db_session, user_id, dish.id, 2)
    preview = preview_order(db_session, user_id)
    result = place_order(db_session, user_id, preview.confirmation_id)

    dish.name = "Premium Dosa"
    dish.price = 500
    db_session.flush()

    detail = get_order_detail(db_session, user_id, result.order_id)
    item = detail.items[0]

    assert item.dish_name == "Original Dosa"
    assert item.unit_price == 300
    assert item.quantity == 2
    assert item.subtotal == 600
    assert detail.total == 600


def test_historical_restaurant_and_delivery(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg",
                 allergens=[], address="Original Address")
    restaurant = Restaurant(
        id="TEST_HISTORY_R", name="Original Kitchen", city="Bengaluru",
        cuisine="Indian", description="", lat=12.97, lng=77.59,
        rating=4, open_hours="09:00-22:00", is_open=True, price_band=2,
    )
    dish = Dish(
        id="TEST_HISTORY_D", restaurant=restaurant, name="Dosa",
        veg_type="veg", jain_friendly=False, spice_level=2,
        allergens=[], price=300, prep_minutes=15, rating=4,
    )
    db_session.add_all([owner, restaurant, dish])
    db_session.flush()
    user_id = owner.id
    add_cart_item(db_session, user_id, dish.id, 1)
    preview = preview_order(db_session, user_id)
    result = place_order(db_session, user_id, preview.confirmation_id)

    restaurant.name = "Renamed Kitchen"
    owner.address = "New Address"
    db_session.flush()

    detail = get_order_detail(db_session, user_id, result.order_id)
    assert detail.restaurant_name == "Original Kitchen"
    assert detail.delivery == preview.delivery


@pytest.mark.parametrize("seconds, expected", [
    (0, "PLACED"),
    (29, "PLACED"),
    (30, "ACCEPTED"),
    (59, "ACCEPTED"),
    (60, "PREPARING"),
    (89, "PREPARING"),
    (90, "OUT_FOR_DELIVERY"),
    (119, "OUT_FOR_DELIVERY"),
    (120, "DELIVERED"),
])
def test_order_status_boundaries(seconds, expected):
    placed_at = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    order = Order(placed_at=placed_at, cancelled_at=None)
    now = placed_at + timedelta(seconds=seconds)

    assert get_order_status(order, now) == expected


@pytest.mark.parametrize("cancelled, expected", [
    (False, "DELIVERED"),
    (True, "CANCELLED"),
])
def test_order_status_after_reload(db_session, cancelled, expected):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)
    result = place_order(db_session, user_id, preview.confirmation_id)

    order = db_session.get(Order, result.order_id)
    placed_at = order.placed_at

    if cancelled:
        order.cancelled_at = placed_at + timedelta(seconds=45)
        db_session.flush()

    db_session.expunge_all()
    reloaded = db_session.get(Order, result.order_id)

    for seconds in [120, 3600, 86400]:
        now = placed_at + timedelta(seconds=seconds)
        assert get_order_status(reloaded, now) == expected


def test_order_status_in_responses(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)
    result = place_order(db_session, user_id, preview.confirmation_id)

    stages = [
        (0, "PLACED"),
        (30, "ACCEPTED"),
        (60, "PREPARING"),
        (90, "OUT_FOR_DELIVERY"),
        (120, "DELIVERED"),
    ]

    with patch("app.orders.datetime") as clock:
        for seconds, expected in stages:
            clock.now.return_value = result.placed_at + timedelta(seconds=seconds)
            history = get_order_history(db_session, user_id)
            detail = get_order_detail(db_session, user_id, result.order_id)

            assert history[0].status == expected
            assert detail.status == expected


@pytest.mark.parametrize("seconds", [0, 29, 30, 59, 59.999999])
def test_cancellation_allowed(seconds):
    placed_at = datetime(2026, 1, 1, 12, tzinfo=UTC)
    order = Order(placed_at=placed_at, cancelled_at=None)
    now = placed_at + timedelta(seconds=seconds)

    assert validate_order_cancellation(order, now) is None


@pytest.mark.parametrize("seconds", [-1, 60, 90, 120])
def test_cancellation_rejected(seconds):
    placed_at = datetime(2026, 1, 1, 12, tzinfo=UTC)
    order = Order(placed_at=placed_at, cancelled_at=None)
    now = placed_at + timedelta(seconds=seconds)

    with pytest.raises(OrderCancellationError, match="cannot be cancelled"):
        validate_order_cancellation(order, now)


@pytest.mark.parametrize("seconds", [50, 3600])
def test_repeated_cancellation_rejected(seconds):
    placed_at = datetime(2026, 1, 1, 12, tzinfo=UTC)
    order = Order(placed_at=placed_at, cancelled_at=placed_at + timedelta(seconds=45))
    now = placed_at + timedelta(seconds=seconds)

    with pytest.raises(OrderCancellationError, match="already cancelled"):
        validate_order_cancellation(order, now)


def test_concurrent_cancellation(committed_cart_owner):
    user_id = committed_cart_owner
    with SessionLocal() as db:
        add_cart_item(db, user_id, "D0001", 1)
        preview = preview_order(db, user_id)
        result = place_order(db, user_id, preview.confirmation_id)
    start = Barrier(2, timeout=10)
    cancelled_at = result.placed_at + timedelta(seconds=45)

    def cancel_one():
        with SessionLocal() as db:
            db.connection().exec_driver_sql("SET LOCAL lock_timeout = '10s'")
            start.wait()
            try:
                return cancel_order(db, user_id, result.order_id).status
            except OrderCancellationError as error:
                return str(error)

    with patch("app.orders.datetime") as clock:
        clock.now.return_value = cancelled_at
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(cancel_one) for _ in range(2)]
            results = [task.result(timeout=30) for task in pending]

    assert sorted(results) == ["CANCELLED", "Order is already cancelled"]
    with SessionLocal() as db:
        order = db.get(Order, result.order_id)
        assert order.cancelled_at == cancelled_at


@pytest.mark.parametrize("seconds", [15, 45])
def test_successful_order_cancellation(db_session, seconds):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)
    result = place_order(db_session, user_id, preview.confirmation_id)
    cancelled_at = result.placed_at + timedelta(seconds=seconds)

    with patch("app.orders.datetime") as clock:
        clock.now.return_value = cancelled_at
        response = cancel_order(db_session, user_id, result.order_id)

    assert response.status == "CANCELLED"
    assert response.order_id == result.order_id
    assert not db_session.in_transaction()

    db_session.expunge_all()
    order = db_session.get(Order, result.order_id)
    assert order.cancelled_at == cancelled_at

    history = get_order_history(db_session, user_id)
    detail = get_order_detail(db_session, user_id, result.order_id)
    assert history[0].status == detail.status == "CANCELLED"


@pytest.mark.parametrize("seconds, repeated", [
    (60, False),
    (90, False),
    (120, False),
    (45, True),
])
def test_rejected_order_cancellation(db_session, seconds, repeated):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id
    add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)
    result = place_order(db_session, user_id, preview.confirmation_id)
    original = None

    with patch("app.orders.datetime") as clock:
        if repeated:
            original = result.placed_at + timedelta(seconds=15)
            clock.now.return_value = original
            cancel_order(db_session, user_id, result.order_id)
        clock.now.return_value = result.placed_at + timedelta(seconds=seconds)
        with pytest.raises(OrderCancellationError):
            cancel_order(db_session, user_id, result.order_id)

    assert not db_session.in_transaction()
    order = db_session.get(Order, result.order_id)
    assert order.cancelled_at == original


def test_cancellation_ownership(db_session):
    alice = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    bob = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add_all([alice, bob])
    db_session.flush()

    alice_id = alice.id
    bob_id = bob.id

    add_cart_item(db_session, alice_id, "D0001", 1)
    preview = preview_order(db_session, alice_id)
    result = place_order(db_session, alice_id, preview.confirmation_id)

    with patch("app.orders.datetime") as clock:
        clock.now.return_value = result.placed_at + timedelta(seconds=15)

        with pytest.raises(OrderNotFound, match="Order not found"):
            cancel_order(db_session, bob_id, result.order_id)

        assert not db_session.in_transaction()
        order = db_session.get(Order, result.order_id)
        assert order.user_id == alice_id
        assert order.cancelled_at is None

        response = cancel_order(db_session, alice_id, result.order_id)
        assert response.status == "CANCELLED"


def test_cancellation_rollback(db_session, monkeypatch):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)
    result = place_order(db_session, user_id, preview.confirmation_id)
    now = result.placed_at + timedelta(seconds=15)
    statement = select(Order.cancelled_at).where(Order.id == result.order_id)

    def fail_commit():
        stored = db_session.connection().execute(statement).scalar_one()
        assert stored == now
        raise RuntimeError("Simulated cancellation failure")

    monkeypatch.setattr(db_session, "commit", fail_commit)

    with patch("app.orders.datetime") as clock:
        clock.now.return_value = now
        with pytest.raises(RuntimeError, match="Simulated cancellation failure"):
            cancel_order(db_session, user_id, result.order_id)

    assert not db_session.in_transaction()
    order = db_session.get(Order, result.order_id)
    assert order.cancelled_at is None
    assert order.user_id == user_id


@pytest.mark.parametrize("refill_cart", [False, True])
def test_cancellation_preserves_purchase(db_session, refill_cart):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    add_cart_item(db_session, user_id, "D0001", 2)
    preview = preview_order(db_session, user_id)
    result = place_order(db_session, user_id, preview.confirmation_id)
    original = get_order_detail(db_session, user_id, result.order_id)

    if refill_cart:
        add_cart_item(db_session, user_id, "D0005", 1)
    cart = get_cart(db_session, user_id)

    with patch("app.orders.datetime") as clock:
        clock.now.return_value = result.placed_at + timedelta(seconds=15)
        cancel_order(db_session, user_id, result.order_id)

    detail = get_order_detail(db_session, user_id, result.order_id)
    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert detail.status == "CANCELLED"
    assert detail.items == original.items
    assert detail.total == original.total
    assert detail.delivery == original.delivery
    assert confirmation.consumed_at == result.placed_at
    assert get_cart(db_session, user_id) == cart
