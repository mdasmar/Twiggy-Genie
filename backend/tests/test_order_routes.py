from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.cart import add_cart_item
from app.cart import clear_cart
from app.cart import get_cart
from app.cart import update_cart_item_quantity
from app.checkout import preview_order
from app.models import Order
from app.models import OrderConfirmation
from app.models import User
from app.orders import place_order
from app.security import create_access_token


@pytest.mark.parametrize("method, path", [
    ("GET", "/api/orders"),
    ("GET", "/api/orders/101"),
    ("POST", "/api/orders/101/cancel"),
    ("POST", "/api/orders/preview"),
    ("POST", "/api/orders/place"),
])
@pytest.mark.parametrize("headers", [
    {},
    {"Authorization": "Bearer invalid-token"},
])
def test_order_routes_require_authentication(client, method, path, headers):
    body = None
    if path == "/api/orders/place":
        body = {"confirmation_id": "550e8400-e29b-41d4-a716-446655440000"}
    response = client.request(method, path, headers=headers, json=body)

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid or missing authentication token"
    assert response.headers["www-authenticate"] == "Bearer"


def test_empty_order_history(client):
    token_response = client.post("/api/eval/token", json={
        "diet": "veg",
        "allergens": [],
        "city": "Bengaluru",
        "budget": 500,
    })
    assert token_response.status_code == 200
    token = token_response.json()["token"]

    response = client.get(
        "/api/orders",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize("cleared", [False, True])
def test_empty_cart_preview_api(client, db_session, cleared):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id
    token = create_access_token(user_id)
    headers = {"Authorization": f"Bearer {token}"}

    if cleared:
        add_cart_item(db_session, user_id, "D0001", 1)
        clear_cart(db_session, user_id)

    response = client.post("/api/orders/preview", headers=headers)

    assert response.status_code == 409
    assert response.json()["detail"] == "Cannot checkout an empty cart"
    confirmation = db_session.scalar(
        select(OrderConfirmation).where(OrderConfirmation.user_id == user_id)
    )
    assert confirmation is None
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


def test_authenticated_order_preview(client, db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id
    token = create_access_token(user_id)
    headers = {"Authorization": f"Bearer {token}"}
    original = add_cart_item(db_session, user_id, "D0001", 2)

    response = client.post("/api/orders/preview", headers=headers)

    assert response.status_code == 200
    data = response.json()
    assert data["confirmation_id"]
    assert data["expires_at"]
    assert data["restaurant_id"] == "R001"
    assert data["total"] == 686
    assert data["items"][0]["dish_id"] == "D0001"
    assert data["items"][0]["quantity"] == 2
    assert data["delivery"]["city"] == "Bengaluru"
    assert data["delivery"]["eta_minutes"] > 0
    assert data["requires_additional_confirmation"] is False
    assert get_cart(db_session, user_id) == original
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


@pytest.mark.parametrize("body, field, error_type", [
    ({}, "confirmation_id", "missing"),
    ({"confirmation_id": "invalid"}, "confirmation_id", "uuid_parsing"),
    ({
        "confirmation_id": "550e8400-e29b-41d4-a716-446655440000",
        "second_confirmation_id": "invalid",
    }, "second_confirmation_id", "uuid_parsing"),
])
def test_invalid_placement_input(client, db_session, body, field, error_type):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    token = create_access_token(owner.id)
    headers = {"Authorization": f"Bearer {token}"}

    with patch("app.order_routes.place_order") as mocked_place:
        response = client.post("/api/orders/place", headers=headers, json=body)

    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["loc"] == ["body", field]
    assert error["type"] == error_type
    mocked_place.assert_not_called()


@pytest.mark.parametrize("wrong_owner", [False, True])
def test_invalid_confirmation_api(client, db_session, wrong_owner):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    other = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add_all([owner, other])
    db_session.flush()
    owner_id = owner.id
    other_id = other.id
    token = create_access_token(other_id)
    headers = {"Authorization": f"Bearer {token}"}

    owner_cart = add_cart_item(db_session, owner_id, "D0001", 1)
    other_cart = add_cart_item(db_session, other_id, "D0001", 1)
    preview = preview_order(db_session, owner_id)
    confirmation_id = preview.confirmation_id if wrong_owner else uuid4()
    body = {"confirmation_id": str(confirmation_id)}

    response = client.post("/api/orders/place", headers=headers, json=body)

    assert response.status_code == 422
    assert response.json()["detail"] == "Invalid confirmation ID"
    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert get_cart(db_session, owner_id) == owner_cart
    assert get_cart(db_session, other_id) == other_cart
    assert db_session.scalar(select(Order).where(Order.user_id.in_([owner_id, other_id]))) is None


def test_expired_confirmation_api(client, db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id
    token = create_access_token(user_id)
    headers = {"Authorization": f"Bearer {token}"}

    original = add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)
    body = {"confirmation_id": str(preview.confirmation_id)}

    with patch("app.checkout.datetime") as clock:
        clock.now.return_value = preview.expires_at
        response = client.post("/api/orders/place", headers=headers, json=body)

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Confirmation expired. Please preview your order again."
    )
    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == original
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


@pytest.mark.parametrize("restore_quantity", [False, True])
def test_modified_cart_confirmation_api(client, db_session, restore_quantity):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id
    token = create_access_token(user_id)
    headers = {"Authorization": f"Bearer {token}"}

    original = add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)
    body = {"confirmation_id": str(preview.confirmation_id)}

    current = update_cart_item_quantity(db_session, user_id, "D0001", 2)
    if restore_quantity:
        current = update_cart_item_quantity(db_session, user_id, "D0001", 1)

    assert current.revision > original.revision
    response = client.post("/api/orders/place", headers=headers, json=body)

    assert response.status_code == 409
    assert response.json()["detail"] == "Cart has changed. Please preview your order again."
    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == current
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


@pytest.mark.parametrize("refill, message", [
    (False, "Cannot checkout an empty cart"),
    (True, "Confirmation has already been used."),
])
def test_duplicate_placement_api(client, db_session, refill, message):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id
    token = create_access_token(user_id)
    headers = {"Authorization": f"Bearer {token}"}
    add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)
    body = {"confirmation_id": str(preview.confirmation_id)}

    first = client.post("/api/orders/place", headers=headers, json=body)
    assert first.status_code == 200
    if refill:
        add_cart_item(db_session, user_id, "D0001", 1)
    current = get_cart(db_session, user_id)

    retry = client.post("/api/orders/place", headers=headers, json=body)
    assert retry.status_code == 409
    assert retry.json()["detail"] == message
    order = db_session.scalars(select(Order).where(Order.user_id == user_id)).one()
    assert order.id == first.json()["order_id"]
    assert get_cart(db_session, user_id) == current


def test_authenticated_order_placement(client, db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id
    token = create_access_token(user_id)
    headers = {"Authorization": f"Bearer {token}"}
    original = add_cart_item(db_session, user_id, "D0001", 2)

    preview = client.post("/api/orders/preview", headers=headers)
    assert preview.status_code == 200
    body = {"confirmation_id": preview.json()["confirmation_id"]}

    response = client.post("/api/orders/place", headers=headers, json=body)

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "PLACED"
    assert data["total"] == 686
    assert data["placed_at"]
    order = db_session.get(Order, data["order_id"])
    assert order is not None
    assert order.user_id == user_id
    assert order.total == data["total"]
    cart = get_cart(db_session, user_id)
    assert cart.items == []
    assert cart.revision == original.revision + 1


def test_high_value_first_approval_api(client, db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id
    token = create_access_token(user_id)
    headers = {"Authorization": f"Bearer {token}"}
    original = add_cart_item(db_session, user_id, "D0001", 7)

    preview = client.post("/api/orders/preview", headers=headers)
    assert preview.status_code == 200
    details = preview.json()
    assert details["requires_additional_confirmation"] is True
    body = {"confirmation_id": details["confirmation_id"]}

    response = client.post("/api/orders/place", headers=headers, json=body)

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ADDITIONAL_CONFIRMATION_REQUIRED"
    assert data["total"] == 2401
    assert data["confirmation_id"] == details["confirmation_id"]
    assert data["second_confirmation_id"] != data["confirmation_id"]
    assert data["expires_at"] == details["expires_at"]
    repeated = client.post("/api/orders/place", headers=headers, json=body)

    assert repeated.status_code == 200
    assert repeated.json() == data
    assert get_cart(db_session, user_id) == original
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


@pytest.mark.parametrize("reuse_original", [False, True])
def test_invalid_second_confirmation_api(client, db_session, reuse_original):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id
    token = create_access_token(user_id)
    headers = {"Authorization": f"Bearer {token}"}

    original = add_cart_item(db_session, user_id, "D0001", 7)
    preview = preview_order(db_session, user_id)
    body = {"confirmation_id": str(preview.confirmation_id)}
    first = client.post("/api/orders/place", headers=headers, json=body)
    assert first.status_code == 200
    assert first.json()["status"] == "ADDITIONAL_CONFIRMATION_REQUIRED"

    invalid_id = preview.confirmation_id if reuse_original else uuid4()
    body["second_confirmation_id"] = str(invalid_id)
    response = client.post("/api/orders/place", headers=headers, json=body)

    assert response.status_code == 422
    assert response.json()["detail"] == "Invalid second confirmation ID."
    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert str(confirmation.second_confirmation_id) == first.json()["second_confirmation_id"]
    assert confirmation.consumed_at is None
    assert get_cart(db_session, user_id) == original
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


@pytest.mark.parametrize("quantity, required, message", [
    (7, True, "First approval is required."),
    (1, False, "Additional confirmation is not required."),
])
def test_unexpected_second_approval_api(
    client, db_session, quantity, required, message,
):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id
    token = create_access_token(user_id)
    headers = {"Authorization": f"Bearer {token}"}

    original = add_cart_item(db_session, user_id, "D0001", quantity)
    preview = preview_order(db_session, user_id)
    assert preview.requires_additional_confirmation is required
    body = {
        "confirmation_id": str(preview.confirmation_id),
        "second_confirmation_id": str(uuid4()),
    }

    response = client.post("/api/orders/place", headers=headers, json=body)

    assert response.status_code == 422
    assert response.json()["detail"] == message
    confirmation = db_session.get(OrderConfirmation, preview.confirmation_id)
    assert confirmation.first_approved_at is None
    assert confirmation.second_confirmation_id is None
    assert confirmation.consumed_at is None
    assert confirmation.expires_at == preview.expires_at
    assert get_cart(db_session, user_id) == original
    assert db_session.scalar(select(Order).where(Order.user_id == user_id)) is None


def test_high_value_second_approval_api(client, db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id
    token = create_access_token(user_id)
    headers = {"Authorization": f"Bearer {token}"}
    original = add_cart_item(db_session, user_id, "D0001", 7)

    preview = client.post("/api/orders/preview", headers=headers)
    assert preview.status_code == 200
    body = {"confirmation_id": preview.json()["confirmation_id"]}

    first = client.post("/api/orders/place", headers=headers, json=body)
    assert first.status_code == 200
    assert first.json()["status"] == "ADDITIONAL_CONFIRMATION_REQUIRED"
    body["second_confirmation_id"] = first.json()["second_confirmation_id"]

    second = client.post("/api/orders/place", headers=headers, json=body)
    assert second.status_code == 200
    data = second.json()
    assert data["status"] == "PLACED"
    order = db_session.scalars(select(Order).where(Order.user_id == user_id)).one()
    assert order.id == data["order_id"]
    assert order.total == data["total"] == 2401
    cart = get_cart(db_session, user_id)
    assert cart.items == []
    assert cart.revision == original.revision + 1


def test_authenticated_order_tracking(client, db_session):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id
    token = create_access_token(user_id)
    headers = {"Authorization": f"Bearer {token}"}
    add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)
    result = place_order(db_session, user_id, preview.confirmation_id)

    with patch("app.orders.datetime") as clock:
        clock.now.return_value = result.placed_at + timedelta(seconds=75)
        history = client.get("/api/orders", headers=headers)
        detail = client.get(f"/api/orders/{result.order_id}", headers=headers)
    assert history.status_code == detail.status_code == 200
    assert history.json()[0]["order_id"] == detail.json()["order_id"] == result.order_id
    assert history.json()[0]["status"] == detail.json()["status"] == "PREPARING"
    assert detail.json()["total"] == 343


def test_cross_user_order_access(client, db_session):
    alice = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    bob = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add_all([alice, bob])
    db_session.flush()

    alice_id = alice.id
    bob_id = bob.id

    add_cart_item(db_session, alice_id, "D0001", 1)
    preview = preview_order(db_session, alice_id)
    result = place_order(db_session, alice_id, preview.confirmation_id)

    token = create_access_token(bob_id)
    headers = {"Authorization": f"Bearer {token}"}

    history = client.get("/api/orders", headers=headers)
    detail = client.get(f"/api/orders/{result.order_id}", headers=headers)

    assert history.status_code == 200
    assert history.json() == []
    assert detail.status_code == 404
    assert detail.json() == {"detail": "Order not found"}


@pytest.mark.parametrize("method, suffix", [
    ("GET", ""),
    ("POST", "/cancel"),
])
def test_missing_order(client, db_session, method, suffix):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    token = create_access_token(owner.id)
    headers = {"Authorization": f"Bearer {token}"}

    highest_id = db_session.scalar(select(func.max(Order.id))) or 0
    path = f"/api/orders/{highest_id + 1}{suffix}"
    response = client.request(method, path, headers=headers)

    assert response.status_code == 404
    assert response.json() == {"detail": "Order not found"}


@pytest.mark.parametrize("method, suffix", [
    ("GET", ""),
    ("POST", "/cancel"),
])
@pytest.mark.parametrize("order_id", ["0", "-1", "abc", "2147483648"])
def test_invalid_order_id(client, db_session, order_id, method, suffix):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    token = create_access_token(owner.id)
    headers = {"Authorization": f"Bearer {token}"}

    path = f"/api/orders/{order_id}{suffix}"
    response = client.request(method, path, headers=headers)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["path", "order_id"]


@pytest.mark.parametrize("seconds", [15, 45])
def test_successful_cancellation_api(client, db_session, seconds):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id
    token = create_access_token(user_id)
    headers = {"Authorization": f"Bearer {token}"}

    add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)
    result = place_order(db_session, user_id, preview.confirmation_id)
    path = f"/api/orders/{result.order_id}"

    with patch("app.orders.datetime") as clock:
        clock.now.return_value = result.placed_at + timedelta(seconds=seconds)
        response = client.post(f"{path}/cancel", headers=headers)

    assert response.status_code == 200
    assert response.json()["status"] == "CANCELLED"
    assert response.json()["order_id"] == result.order_id
    assert response.json()["total"] == 343

    detail = client.get(path, headers=headers)
    assert detail.status_code == 200
    assert detail.json()["status"] == "CANCELLED"


@pytest.mark.parametrize("seconds, repeated", [
    (60, False),
    (90, False),
    (120, False),
    (45, True),
])
def test_cancellation_api_conflict(client, db_session, seconds, repeated):
    owner = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(owner)
    db_session.flush()
    user_id = owner.id
    headers = {"Authorization": f"Bearer {create_access_token(user_id)}"}
    add_cart_item(db_session, user_id, "D0001", 1)
    preview = preview_order(db_session, user_id)
    result = place_order(db_session, user_id, preview.confirmation_id)
    path = f"/api/orders/{result.order_id}/cancel"

    with patch("app.orders.datetime") as clock:
        if repeated:
            clock.now.return_value = result.placed_at + timedelta(seconds=15)
            assert client.post(path, headers=headers).status_code == 200
        clock.now.return_value = result.placed_at + timedelta(seconds=seconds)
        response = client.post(path, headers=headers)

    assert response.status_code == 409
    expected = "already cancelled" if repeated else "cannot be cancelled"
    assert expected in response.json()["detail"]


def test_cross_user_cancellation_api(client, db_session):
    alice = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    bob = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add_all([alice, bob])
    db_session.flush()

    alice_id = alice.id
    bob_id = bob.id
    alice_headers = {"Authorization": f"Bearer {create_access_token(alice_id)}"}
    bob_headers = {"Authorization": f"Bearer {create_access_token(bob_id)}"}

    add_cart_item(db_session, alice_id, "D0001", 1)
    preview = preview_order(db_session, alice_id)
    result = place_order(db_session, alice_id, preview.confirmation_id)
    path = f"/api/orders/{result.order_id}/cancel"

    with patch("app.orders.datetime") as clock:
        clock.now.return_value = result.placed_at + timedelta(seconds=15)

        denied = client.post(path, headers=bob_headers)
        assert denied.status_code == 404
        assert denied.json() == {"detail": "Order not found"}

        allowed = client.post(path, headers=alice_headers)
        assert allowed.status_code == 200
        assert allowed.json()["status"] == "CANCELLED"
