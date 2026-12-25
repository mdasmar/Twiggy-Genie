from datetime import UTC, datetime, timedelta
from secrets import token_hex
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.cart import CartBudgetExceeded, CartDishIneligible, add_cart_item, clear_cart, get_cart
from app.cart import update_cart_item_quantity
from app.checkout import CheckoutResult
from app.checkout import ConfirmationConsumedError
from app.checkout import ConfirmationExpiredError
from app.checkout import InvalidConfirmationError
from app.checkout import StaleConfirmationError
from app.checkout import DeliveryLocationError, EmptyCartError, validate_checkout
from app.checkout import build_confirmation_snapshot
from app.checkout import preview_order
from app.checkout import process_order_approval
from app.checkout import validate_confirmation_expiration
from app.checkout import validate_order_confirmation
from app.discovery import UnresolvedAllergensError
from app.models import Cart, Dish, Restaurant, User
from app.models import CartItem
from app.models import Order, OrderConfirmation
from app.schemas import AdditionalConfirmationResponse
from app.security import verify_access_token


def test_valid_checkout(client, db_session):
    response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [],
        "city": "Bengaluru", "budget": 1000,
    })
    assert response.status_code == 200
    user_id = verify_access_token(response.json()["token"])
    assert user_id is not None

    add_cart_item(db_session, user_id, "D0001", 2)
    add_cart_item(db_session, user_id, "D0005", 1)

    result = validate_checkout(db_session, user_id)

    assert result.owner.id == user_id
    assert result.cart.restaurant_id == "R001"
    assert result.cart.revision == 2
    assert set(result.dishes) == {"D0001", "D0005"}
    assert result.total == 972
    assert result.distance_km == pytest.approx(8.734, abs=0.001)
    assert result.eta_minutes == 57
    assert result.eta_source == "city_reference"


@pytest.mark.parametrize("cleared", [False, True])
def test_checkout_rejects_empty_cart(client, db_session, cleared):
    response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000,
    })
    assert response.status_code == 200
    user_id = verify_access_token(response.json()["token"])
    assert user_id is not None
    if cleared:
        add_cart_item(db_session, user_id, "D0001", 1)
        clear_cart(db_session, user_id)

    with pytest.raises(EmptyCartError, match="Cannot checkout an empty cart"):
        validate_checkout(db_session, user_id)

    cart = db_session.scalar(select(Cart).where(Cart.user_id == user_id))
    if cleared:
        assert cart is not None
        assert cart.revision == 2
        assert not cart.items
    else:
        assert cart is None


@pytest.mark.parametrize("dish_id,change,message", [
    ("D0002", {"diet": "veg"}, "Dish does not match your diet"),
    ("D0004", {"allergens": ["gluten"]}, "Dish contains a restricted allergen"),
    ("D0001", {"city": "Mumbai"}, "Restaurant is outside your delivery city"),
])
def test_checkout_revalidates_profile(client, db_session, dish_id, change, message):
    response = client.post("/api/eval/token", json={
        "diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 1000,
    })
    assert response.status_code == 200
    token = response.json()["token"]
    user_id = verify_access_token(token)
    assert user_id is not None
    headers = {"Authorization": f"Bearer {token}"}

    original = add_cart_item(db_session, user_id, dish_id, 1)
    updated = client.patch("/api/auth/me", headers=headers, json=change)
    assert updated.status_code == 200

    with pytest.raises(CartDishIneligible, match=message):
        validate_checkout(db_session, user_id)

    assert get_cart(db_session, user_id) == original


def test_checkout_revalidates_reduced_budget(client, db_session):
    response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000,
    })
    assert response.status_code == 200
    token = response.json()["token"]
    user_id = verify_access_token(token)
    assert user_id is not None
    headers = {"Authorization": f"Bearer {token}"}

    original = add_cart_item(db_session, user_id, "D0001", 2)
    assert validate_checkout(db_session, user_id).total == 686

    updated = client.patch("/api/auth/me", headers=headers, json={
        "default_budget": 500,
    })
    assert updated.status_code == 200
    assert updated.json()["default_budget"] == 500

    with pytest.raises(CartBudgetExceeded, match="Cart total exceeds the active budget"):
        validate_checkout(db_session, user_id)

    assert get_cart(db_session, user_id) == original


def test_checkout_revalidates_changed_price(db_session):
    owner = User(
        is_eval=True, city="Bengaluru", diet="veg", allergens=[], default_budget=700,
    )
    dish = Dish(
        id="TEST_PRICE", restaurant_id="R001", name="Test Dish",
        veg_type="veg", jain_friendly=False, spice_level=2,
        allergens=[], price=300, prep_minutes=15, rating=4,
    )
    db_session.add_all([owner, dish])
    db_session.flush()

    original = add_cart_item(db_session, owner.id, dish.id, 2)
    assert validate_checkout(db_session, owner.id).total == 600

    statement = Dish.__table__.update().where(Dish.id == dish.id).values(price=400)
    db_session.execute(statement)

    with pytest.raises(CartBudgetExceeded, match="Cart total exceeds the active budget"):
        validate_checkout(db_session, owner.id)

    saved = get_cart(db_session, owner.id)
    assert saved.revision == original.revision
    assert saved.items[0].quantity == 2
    assert saved.total == 800


def test_checkout_rejects_closed_restaurant(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    restaurant = Restaurant(
        id="TEST_CLOSED", name="Test Restaurant", city="Bengaluru",
        cuisine="Indian", description="", lat=12.97, lng=77.59, rating=4,
        open_hours="09:00-22:00", is_open=True, price_band=2,
    )
    dish = Dish(
        id="TEST_CLOSED_DISH", restaurant=restaurant, name="Test Dish",
        veg_type="veg", jain_friendly=False, spice_level=2,
        allergens=[], price=300, prep_minutes=15, rating=4,
    )
    db_session.add_all([owner, restaurant, dish])
    db_session.flush()

    original = add_cart_item(db_session, owner.id, dish.id, 1)
    assert validate_checkout(db_session, owner.id).total == 300

    db_session.execute(
        Restaurant.__table__.update().where(Restaurant.id == restaurant.id).values(is_open=False)
    )

    with pytest.raises(CartDishIneligible, match="Restaurant is closed"):
        validate_checkout(db_session, owner.id)
    assert get_cart(db_session, owner.id) == original


def test_checkout_recalculates_eta_after_address_change(client, db_session):
    response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500,
    })
    assert response.status_code == 200
    token = response.json()["token"]
    user_id = verify_access_token(token)
    assert user_id is not None
    headers = {"Authorization": f"Bearer {token}"}

    location = client.patch("/api/auth/me", headers=headers, json={
        "address": "Original Address", "lat": 13.04221, "lng": 77.61355,
    })
    assert location.status_code == 200
    original = add_cart_item(db_session, user_id, "D0001", 1)
    first = validate_checkout(db_session, user_id)
    assert first.eta_source == "profile"
    assert first.eta_minutes == 10

    updated = client.patch("/api/auth/me", headers=headers, json={"address": "New Address"})
    assert updated.status_code == 200
    second = validate_checkout(db_session, user_id)
    assert second.owner.address == "New Address"
    assert second.eta_source == "city_reference"
    assert second.distance_km == pytest.approx(8.734, abs=0.001)
    assert second.eta_minutes == 37
    assert get_cart(db_session, user_id) == original


@pytest.mark.parametrize("allergen,reason", [
    ("nuts", "ambiguous"),
    ("sesame", "unsupported"),
])
def test_checkout_rejects_unresolved_allergens(client, db_session, allergen, reason):
    response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500,
    })
    assert response.status_code == 200
    token = response.json()["token"]
    user_id = verify_access_token(token)
    assert user_id is not None
    headers = {"Authorization": f"Bearer {token}"}

    original = add_cart_item(db_session, user_id, "D0001", 1)
    updated = client.patch("/api/auth/me", headers=headers, json={
        "allergens": [allergen],
    })
    assert updated.status_code == 200
    assert updated.json()["allergens"] == [allergen]

    with pytest.raises(UnresolvedAllergensError) as error:
        validate_checkout(db_session, user_id)

    assert error.value.unresolved == {allergen: reason}
    assert get_cart(db_session, user_id) == original


def test_regular_checkout_requires_coordinates(client, db_session):
    credentials = {
        "email": "checkout-location@example.com",
        "password": token_hex(16),
    }
    registered = client.post("/api/auth/register", json={
        **credentials, "city": "Bengaluru", "address": "MG Road",
        "diet": "veg", "allergens": [], "default_budget": 500,
    })
    assert registered.status_code == 201

    login = client.post("/api/auth/login", json=credentials)
    assert login.status_code == 200
    user_id = verify_access_token(login.json()["token"])
    assert user_id is not None

    original = add_cart_item(db_session, user_id, "D0001", 1)

    with pytest.raises(DeliveryLocationError, match="Delivery coordinates are required"):
        validate_checkout(db_session, user_id)

    assert get_cart(db_session, user_id) == original


@pytest.mark.parametrize("under", [False, True])
def test_checkout_budget_boundary(db_session, under):
    owner = User(
        is_eval=True, city="Bengaluru", diet="veg", allergens=[], default_budget=500,
    )
    dish = Dish(
        id="TEST_BUDGET", restaurant_id="R001", name="Budget Dish",
        veg_type="veg", jain_friendly=False, spice_level=2,
        allergens=[], price=300, prep_minutes=15, rating=4,
    )
    db_session.add_all([owner, dish])
    db_session.flush()
    cart = Cart(user_id=owner.id, current_budget=700, budget_under=under)
    db_session.add(cart)
    db_session.flush()

    original = add_cart_item(db_session, owner.id, dish.id, 2)
    assert validate_checkout(db_session, owner.id).total == 600
    dish.price = 350
    db_session.flush()

    if under:
        with pytest.raises(CartBudgetExceeded):
            validate_checkout(db_session, owner.id)
    else:
        assert validate_checkout(db_session, owner.id).total == 700
    assert owner.default_budget == 500
    assert cart.revision == original.revision


def test_checkout_enforces_current_order_allergens(db_session):
    owner = User(
        is_eval=True, city="Bengaluru", diet="veg", allergens=[],
    )
    dish = Dish(
        id="TEST_ALLERGEN", restaurant_id="R001", name="Test Dish",
        veg_type="veg", jain_friendly=False, spice_level=2,
        allergens=[], price=300, prep_minutes=15, rating=4,
    )
    db_session.add_all([owner, dish])
    db_session.flush()
    cart = Cart(user_id=owner.id, current_allergens=["peanut"])
    db_session.add(cart)
    db_session.flush()

    original = add_cart_item(db_session, owner.id, dish.id, 1)
    assert validate_checkout(db_session, owner.id).total == 300

    dish.allergens = ["peanut"]
    db_session.flush()

    with pytest.raises(CartDishIneligible, match="Dish contains a restricted allergen"):
        validate_checkout(db_session, owner.id)

    assert owner.allergens == []
    assert cart.current_allergens == ["peanut"]
    assert get_cart(db_session, owner.id) == original


def test_valid_confirmation_snapshot(client, db_session):
    response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [],
        "city": "Bengaluru", "budget": 1000,
    })
    assert response.status_code == 200
    user_id = verify_access_token(response.json()["token"])
    assert user_id is not None

    add_cart_item(db_session, user_id, "D0001", 2)
    add_cart_item(db_session, user_id, "D0005", 1)

    checkout = validate_checkout(db_session, user_id)
    snapshot = build_confirmation_snapshot(checkout)

    assert snapshot.restaurant_id == "R001"
    assert snapshot.restaurant_city == "Bengaluru"
    assert len(snapshot.items) == 2
    assert snapshot.total == 972
    assert snapshot.delivery.eta_minutes == 57
    assert snapshot.delivery.eta_source == "city_reference"
    assert snapshot.restrictions.diet == "veg"
    assert snapshot.restrictions.budget == 1000
    assert snapshot.requires_additional_confirmation is False

def test_snapshot_changes_after_budget_update(client, db_session):
    response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [],
        "city": "Bengaluru", "budget": 1000,
    })
    assert response.status_code == 200
    token = response.json()["token"]
    user_id = verify_access_token(token)
    assert user_id is not None
    headers = {"Authorization": f"Bearer {token}"}

    original = add_cart_item(db_session, user_id, "D0001", 1)
    first = build_confirmation_snapshot(
        validate_checkout(db_session, user_id)
    )

    updated = client.patch("/api/auth/me", headers=headers, json={
        "default_budget": 500,
    })
    assert updated.status_code == 200

    second = build_confirmation_snapshot(
        validate_checkout(db_session, user_id)
    )

    assert first.restrictions.budget == 1000
    assert second.restrictions.budget == 500
    assert first != second
    assert get_cart(db_session, user_id) == original


@pytest.mark.parametrize("total,expected", [
    (1999, False),
    (2000, False),
    (2001, True),
    (3000, True),
])
def test_snapshot_confirmation_threshold(total, expected):
    owner = User(
        city="Pune", is_eval=True, diet="veg", allergens=[],
    )
    restaurant = Restaurant(id="R1", name="Test Kitchen", city="Pune")
    dish = Dish(id="D1", name="Paneer", price=total, restaurant=restaurant)
    cart = Cart(
        current_allergens=[], budget_under=False,
        items=[CartItem(dish_id="D1", quantity=1)],
    )
    checkout = CheckoutResult(
        owner=owner, cart=cart, dishes={"D1": dish},
        total=total, distance_km=3.5,
        eta_minutes=31, eta_source="city_reference",
    )

    snapshot = build_confirmation_snapshot(checkout)

    assert snapshot.total == total
    assert snapshot.requires_additional_confirmation is expected


def test_successful_order_preview(client, db_session):
    response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [],
        "city": "Bengaluru", "budget": 1000,
    })
    assert response.status_code == 200
    user_id = verify_access_token(response.json()["token"])
    assert user_id is not None

    original = add_cart_item(db_session, user_id, "D0001", 2)
    preview = preview_order(db_session, user_id)

    assert not db_session.in_transaction()
    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation is not None
    assert confirmation.user_id == user_id
    assert confirmation.cart_revision == original.revision
    assert confirmation.expires_at == preview.expires_at
    assert confirmation.consumed_at is None
    assert preview.total == 686
    assert preview.requires_additional_confirmation is False
    assert get_cart(db_session, user_id) == original

    order = db_session.scalar(select(Order).where(Order.user_id == user_id))
    assert order is None


def test_preview_rollback_after_flush(client, db_session, monkeypatch):
    response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [],
        "city": "Bengaluru", "budget": 1000,
    })
    assert response.status_code == 200
    user_id = verify_access_token(response.json()["token"])
    assert user_id is not None

    original = add_cart_item(db_session, user_id, "D0001", 2)
    statement = select(OrderConfirmation.id).where(
        OrderConfirmation.user_id == user_id
    )

    def fail_after_flush(confirmation):
        assert db_session.connection().scalar(statement) == confirmation.id
        raise RuntimeError("Simulated preview failure")

    monkeypatch.setattr(
        "app.checkout.build_order_preview_response", fail_after_flush
    )

    with pytest.raises(RuntimeError, match="Simulated preview failure"):
        preview_order(db_session, user_id)

    assert not db_session.in_transaction()
    assert db_session.scalar(statement) is None
    assert get_cart(db_session, user_id) == original


@pytest.mark.parametrize("offset,expired", [
    (timedelta(minutes=-5), False),
    (timedelta(seconds=-1), False),
    (timedelta(microseconds=-1), False),
    (timedelta(0), True),
    (timedelta(seconds=1), True),
])
def test_confirmation_expiration(offset, expired):
    deadline = datetime(2026, 12, 24, 12, 5, tzinfo=UTC)
    confirmation = OrderConfirmation(
        created_at=deadline - timedelta(minutes=5),
        expires_at=deadline,
    )
    now = deadline + offset

    if expired:
        with pytest.raises(ConfirmationExpiredError, match="Confirmation expired"):
            validate_confirmation_expiration(confirmation, now)
    else:
        assert validate_confirmation_expiration(confirmation, now) is None


def test_valid_order_confirmation(client, db_session):
    response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [],
        "city": "Bengaluru", "budget": 1000,
    })
    assert response.status_code == 200
    user_id = verify_access_token(response.json()["token"])
    assert user_id is not None

    original = add_cart_item(db_session, user_id, "D0001", 2)
    preview = preview_order(db_session, user_id)

    confirmation, checkout = validate_order_confirmation(
        db_session, user_id, preview.confirmation_id
    )

    assert db_session.in_transaction()
    assert confirmation.id == preview.confirmation_id
    assert confirmation.user_id == user_id
    assert confirmation.consumed_at is None
    assert checkout.total == 686
    assert checkout.cart.revision == original.revision
    assert get_cart(db_session, user_id) == original

    order = db_session.scalar(select(Order).where(Order.user_id == user_id))
    assert order is None


@pytest.mark.parametrize("wrong_owner", [False, True])
def test_invalid_order_confirmation(db_session, wrong_owner):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    other = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add_all([owner, other])
    db_session.flush()

    owner_id = owner.id
    other_id = other.id
    add_cart_item(db_session, owner_id, "D0001", 1)
    original = add_cart_item(db_session, other_id, "D0001", 1)
    preview = preview_order(db_session, owner_id)

    confirmation_id = uuid4()
    if wrong_owner:
        confirmation_id = preview.confirmation_id

    with pytest.raises(InvalidConfirmationError, match="Invalid confirmation ID"):
        validate_order_confirmation(db_session, other_id, confirmation_id)

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert get_cart(db_session, other_id) == original


def test_consumed_order_confirmation(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    consumed_at = confirmation.created_at
    confirmation.consumed_at = consumed_at
    db_session.flush()

    with pytest.raises(ConfirmationConsumedError, match="already been used"):
        validate_order_confirmation(
            db_session, user_id, preview.confirmation_id
        )

    db_session.refresh(confirmation)
    assert confirmation.consumed_at == consumed_at
    assert get_cart(db_session, user_id) == original


def test_expired_order_confirmation(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)

    with patch("app.checkout.datetime") as mock_datetime:
        mock_datetime.now.return_value = preview.expires_at

        with pytest.raises(ConfirmationExpiredError, match="Confirmation expired"):
            validate_order_confirmation(
                db_session, user_id, preview.confirmation_id
            )

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == original


@pytest.mark.parametrize("restore_quantity", [False, True])
def test_modified_cart_confirmation(db_session, restore_quantity):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)

    current = update_cart_item_quantity(db_session, user_id, "D0001", 2)
    if restore_quantity:
        current = update_cart_item_quantity(db_session, user_id, "D0001", 1)

    assert current.revision > original.revision

    with pytest.raises(StaleConfirmationError, match="Cart has changed"):
        validate_order_confirmation(
            db_session, user_id, preview.confirmation_id
        )

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == current


def test_confirmation_rejected_after_budget_change(client, db_session):
    response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [],
        "city": "Bengaluru", "budget": 1000,
    })
    assert response.status_code == 200
    token = response.json()["token"]
    user_id = verify_access_token(token)
    assert user_id is not None
    headers = {"Authorization": f"Bearer {token}"}

    original = add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)

    updated = client.patch("/api/auth/me", headers=headers, json={
        "default_budget": 500,
    })
    assert updated.status_code == 200

    with pytest.raises(StaleConfirmationError, match="Checkout details changed"):
        validate_order_confirmation(
            db_session, user_id, preview.confirmation_id
        )

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == original


def test_confirmation_rejected_after_price_change(db_session):
    owner = User(
        is_eval=True, city="Bengaluru", diet="veg", allergens=[], default_budget=500,
    )
    dish = Dish(
        id="TEST_CONFIRM_PRICE", restaurant_id="R001", name="Test Dish",
        veg_type="veg", jain_friendly=False, spice_level=2,
        allergens=[], price=300, prep_minutes=15, rating=4,
    )
    db_session.add_all([owner, dish])
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, dish.id, 1)
    preview = preview_order(db_session, user_id)
    assert preview.total == 300

    dish.price = 400
    db_session.flush()

    with pytest.raises(StaleConfirmationError, match="Checkout details changed"):
        validate_order_confirmation(db_session, user_id, preview.confirmation_id)

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id).revision == original.revision


def test_confirmation_rejected_after_address_change(client, db_session):
    response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500,
    })
    assert response.status_code == 200
    token = response.json()["token"]
    user_id = verify_access_token(token)
    assert user_id is not None
    headers = {"Authorization": f"Bearer {token}"}

    coordinates = {"lat": 13.04221, "lng": 77.61355}
    location = client.patch("/api/auth/me", headers=headers, json={
        "address": "Flat 101", **coordinates,
    })
    assert location.status_code == 200
    original = add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)

    updated = client.patch("/api/auth/me", headers=headers, json={
        "address": "Flat 202", **coordinates,
    })
    assert updated.status_code == 200

    with pytest.raises(StaleConfirmationError, match="Checkout details changed"):
        validate_order_confirmation(db_session, user_id, preview.confirmation_id)

    assert get_cart(db_session, user_id) == original


def test_confirmation_rejected_after_coordinate_change(db_session):
    owner = User(
        is_eval=True, city="Bengaluru", address="Test Address",
        lat=13.04221, lng=77.61055, diet="veg", allergens=[],
    )
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)

    owner.lng = 77.61655
    db_session.flush()

    current = validate_checkout(db_session, user_id)
    assert current.distance_km == preview.delivery.distance_km
    assert current.eta_minutes == preview.delivery.eta_minutes

    with pytest.raises(StaleConfirmationError, match="Checkout details changed"):
        validate_order_confirmation(db_session, user_id, preview.confirmation_id)

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == original


@pytest.mark.parametrize("dish_id,change,message", [
    ("D0002", {"diet": "veg"}, "Dish does not match your diet"),
    ("D0004", {"allergens": ["gluten"]}, "Dish contains a restricted allergen"),
    ("D0001", {"city": "Mumbai"}, "Restaurant is outside your delivery city"),
])
def test_confirmation_revalidates_profile(client, db_session, dish_id, change, message):
    response = client.post("/api/eval/token", json={
        "diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 1000,
    })
    assert response.status_code == 200
    token = response.json()["token"]
    user_id = verify_access_token(token)
    assert user_id is not None
    headers = {"Authorization": f"Bearer {token}"}

    original = add_cart_item(db_session, user_id, dish_id, 1)
    preview = preview_order(db_session, user_id)

    updated = client.patch("/api/auth/me", headers=headers, json=change)
    assert updated.status_code == 200

    with pytest.raises(CartDishIneligible, match=message):
        validate_order_confirmation(db_session, user_id, preview.confirmation_id)

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == original


def test_confirmation_rejected_after_restaurant_closes(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    restaurant = Restaurant(
        id="TEST_CONFIRM_CLOSED", name="Test Restaurant", city="Bengaluru",
        cuisine="Indian", description="", lat=12.97, lng=77.59, rating=4,
        open_hours="09:00-22:00", is_open=True, price_band=2,
    )
    dish = Dish(
        id="TEST_CONFIRM_DISH", restaurant=restaurant, name="Test Dish",
        veg_type="veg", jain_friendly=False, spice_level=2,
        allergens=[], price=300, prep_minutes=15, rating=4,
    )
    db_session.add_all([owner, restaurant, dish])
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, dish.id, 1)
    preview = preview_order(db_session, user_id)

    restaurant.is_open = False
    db_session.flush()

    with pytest.raises(CartDishIneligible, match="Restaurant is closed"):
        validate_order_confirmation(db_session, user_id, preview.confirmation_id)

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == original


@pytest.mark.parametrize("allergen,reason", [
    ("nuts", "ambiguous"),
    ("sesame", "unsupported"),
])
def test_confirmation_rejects_unresolved_allergens(db_session, allergen, reason):
    owner = User(
        is_eval=True, city="Bengaluru", diet="veg", allergens=[], default_budget=500,
    )
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)

    owner.allergens = [allergen]
    db_session.flush()

    with pytest.raises(UnresolvedAllergensError) as error:
        validate_order_confirmation(db_session, user_id, preview.confirmation_id)

    assert error.value.unresolved == {allergen: reason}
    assert owner.allergens == [allergen]
    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == original


def test_confirmation_rejects_reduced_budget(db_session):
    owner = User(
        is_eval=True, city="Bengaluru", diet="veg", allergens=[], default_budget=1000,
    )
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, "D0001", 2)
    preview = preview_order(db_session, user_id)
    assert preview.total == 686

    owner.default_budget = 500
    db_session.flush()

    with pytest.raises(CartBudgetExceeded, match="Cart total exceeds the active budget"):
        validate_order_confirmation(db_session, user_id, preview.confirmation_id)

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert owner.default_budget == 500
    assert get_cart(db_session, user_id) == original


@pytest.mark.parametrize("total", [1999, 2000])
def test_ordinary_order_approval(db_session, total):
    owner = User(
        is_eval=True, city="Bengaluru", diet="veg", allergens=[], default_budget=3000,
    )
    dish = Dish(
        id="TEST_ORDINARY", restaurant_id="R001", name="Test Dish",
        veg_type="veg", jain_friendly=False, spice_level=2,
        allergens=[], price=total, prep_minutes=15, rating=4,
    )
    db_session.add_all([owner, dish])
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, dish.id, 1)
    preview = preview_order(db_session, user_id)

    confirmation, checkout = process_order_approval(
        db_session, user_id, preview.confirmation_id
    )

    assert checkout.total == total
    assert confirmation.first_approved_at is None
    assert confirmation.second_confirmation_id is None
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == original


@pytest.mark.parametrize("total", [2001, 3000])
def test_high_value_first_approval(db_session, total):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    dish = Dish(
        id="TEST_HIGH_VALUE", restaurant_id="R001", name="Test Dish",
        veg_type="veg", jain_friendly=False, spice_level=2,
        allergens=[], price=total, prep_minutes=15, rating=4,
    )
    db_session.add_all([owner, dish])
    db_session.flush()
    user_id = owner.id
    original = add_cart_item(db_session, user_id, dish.id, 1)
    preview = preview_order(db_session, user_id)

    result = process_order_approval(db_session, user_id, preview.confirmation_id)
    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)

    assert isinstance(result, AdditionalConfirmationResponse)
    assert result.confirmation_id == preview.confirmation_id
    assert result.total == total
    assert result.expires_at == preview.expires_at
    assert result.second_confirmation_id != preview.confirmation_id
    assert result.second_confirmation_id == confirmation.second_confirmation_id
    assert confirmation.first_approved_at is not None
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == original
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


def test_repeated_first_approval(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, "D0001", 7)
    preview = preview_order(db_session, user_id)
    assert preview.total == 2401

    first = process_order_approval(db_session, user_id, preview.confirmation_id)
    assert isinstance(first, AdditionalConfirmationResponse)
    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    approved_at = confirmation.first_approved_at
    db_session.commit()

    repeated = process_order_approval(db_session, user_id, preview.confirmation_id)

    db_session.refresh(confirmation)
    assert repeated == first
    assert confirmation.first_approved_at == approved_at
    assert confirmation.second_confirmation_id == first.second_confirmation_id
    assert confirmation.expires_at == preview.expires_at
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == original
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


@pytest.mark.parametrize("reuse_original", [False, True])
def test_invalid_second_confirmation(db_session, reuse_original):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, "D0001", 7)
    preview = preview_order(db_session, user_id)
    first = process_order_approval(db_session, user_id, preview.confirmation_id)
    assert isinstance(first, AdditionalConfirmationResponse)
    db_session.commit()

    invalid_id = uuid4()
    if reuse_original:
        invalid_id = preview.confirmation_id

    with pytest.raises(InvalidConfirmationError, match="Invalid second confirmation ID"):
        process_order_approval(
            db_session, user_id, preview.confirmation_id, invalid_id
        )

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.second_confirmation_id == first.second_confirmation_id
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == original
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


def test_premature_second_approval(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, "D0001", 7)
    preview = preview_order(db_session, user_id)
    assert preview.requires_additional_confirmation is True

    with pytest.raises(InvalidConfirmationError, match="First approval is required"):
        process_order_approval(
            db_session, user_id, preview.confirmation_id, uuid4()
        )

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.first_approved_at is None
    assert confirmation.second_confirmation_id is None
    assert confirmation.consumed_at is None
    assert confirmation.expires_at == preview.expires_at
    assert get_cart(db_session, user_id) == original
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


def test_successful_second_approval(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, "D0001", 7)
    preview = preview_order(db_session, user_id)

    first = process_order_approval(db_session, user_id, preview.confirmation_id)
    assert isinstance(first, AdditionalConfirmationResponse)
    db_session.commit()

    confirmation, checkout = process_order_approval(
        db_session, user_id, preview.confirmation_id,
        first.second_confirmation_id,
    )

    assert db_session.in_transaction()
    assert confirmation.id == preview.confirmation_id
    assert confirmation.second_confirmation_id == first.second_confirmation_id
    assert confirmation.first_approved_at is not None
    assert confirmation.consumed_at is None
    assert confirmation.expires_at == preview.expires_at
    assert checkout.total == 2401
    assert get_cart(db_session, user_id) == original
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


def test_second_approval_after_expiration(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, "D0001", 7)
    preview = preview_order(db_session, user_id)

    first = process_order_approval(db_session, user_id, preview.confirmation_id)
    assert isinstance(first, AdditionalConfirmationResponse)
    db_session.commit()

    with patch("app.checkout.datetime") as mock_datetime:
        mock_datetime.now.return_value = preview.expires_at

        with pytest.raises(ConfirmationExpiredError, match="Confirmation expired"):
            process_order_approval(
                db_session, user_id, preview.confirmation_id,
                first.second_confirmation_id,
            )

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert confirmation.expires_at == preview.expires_at
    assert get_cart(db_session, user_id) == original
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


def test_second_approval_after_cart_change(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, "D0001", 7)
    preview = preview_order(db_session, user_id)

    first = process_order_approval(db_session, user_id, preview.confirmation_id)
    assert isinstance(first, AdditionalConfirmationResponse)
    db_session.commit()

    current = update_cart_item_quantity(db_session, user_id, "D0001", 8)
    assert current.revision > original.revision
    assert current.total == 2744

    with pytest.raises(StaleConfirmationError, match="Cart has changed"):
        process_order_approval(
            db_session, user_id, preview.confirmation_id,
            first.second_confirmation_id,
        )

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == current
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


def test_second_approval_wrong_owner(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    other = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add_all([owner, other])
    db_session.flush()

    owner_id = owner.id
    other_id = other.id
    original = add_cart_item(db_session, owner_id, "D0001", 7)
    other_cart = add_cart_item(db_session, other_id, "D0001", 7)
    preview = preview_order(db_session, owner_id)

    first = process_order_approval(db_session, owner_id, preview.confirmation_id)
    assert isinstance(first, AdditionalConfirmationResponse)
    db_session.commit()

    with pytest.raises(InvalidConfirmationError, match="Invalid confirmation ID"):
        process_order_approval(
            db_session, other_id, preview.confirmation_id,
            first.second_confirmation_id,
        )

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert confirmation.second_confirmation_id == first.second_confirmation_id
    assert get_cart(db_session, owner_id) == original
    assert get_cart(db_session, other_id) == other_cart


def test_unexpected_second_confirmation(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)
    assert preview.requires_additional_confirmation is False

    with pytest.raises(
        InvalidConfirmationError, match="Additional confirmation is not required"
    ):
        process_order_approval(
            db_session, user_id, preview.confirmation_id, uuid4()
        )

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.first_approved_at is None
    assert confirmation.second_confirmation_id is None
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == original
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


@pytest.mark.parametrize("dish_id,field,value,message", [
    ("D0002", "diet", "veg", "Dish does not match your diet"),
    ("D0004", "allergens", ["gluten"], "Dish contains a restricted allergen"),
])
def test_second_approval_profile_change(db_session, dish_id, field, value, message):
    owner = User(is_eval=True, city="Bengaluru", diet="nonveg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id

    original = add_cart_item(db_session, user_id, dish_id, 8)
    preview = preview_order(db_session, user_id)
    first = process_order_approval(db_session, user_id, preview.confirmation_id)
    assert isinstance(first, AdditionalConfirmationResponse)
    db_session.commit()

    setattr(owner, field, value)
    db_session.flush()

    with pytest.raises(CartDishIneligible, match=message):
        process_order_approval(
            db_session, user_id, preview.confirmation_id, first.second_confirmation_id
        )

    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == original
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


def test_second_approval_after_restaurant_closes(db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    restaurant = Restaurant(
        id="TEST_APPROVAL_CLOSED", name="Test Restaurant", city="Bengaluru",
        cuisine="Indian", description="", lat=12.97, lng=77.59, rating=4,
        open_hours="09:00-22:00", is_open=True, price_band=2,
    )
    dish = Dish(
        id="TEST_APPROVAL_DISH", restaurant=restaurant, name="Test Dish",
        veg_type="veg", jain_friendly=False, spice_level=2,
        allergens=[], price=300, prep_minutes=15, rating=4,
    )
    db_session.add_all([owner, restaurant, dish])
    db_session.flush()
    user_id = owner.id
    original = add_cart_item(db_session, user_id, dish.id, 8)
    preview = preview_order(db_session, user_id)
    first = process_order_approval(db_session, user_id, preview.confirmation_id)
    assert isinstance(first, AdditionalConfirmationResponse)
    db_session.commit()

    restaurant.is_open = False
    db_session.flush()
    with pytest.raises(CartDishIneligible, match="Restaurant is closed"):
        process_order_approval(db_session, user_id, preview.confirmation_id, first.second_confirmation_id)
    assert db_session.get(OrderConfirmation, preview.confirmation_id).consumed_at is None
    assert get_cart(db_session, user_id) == original
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None
