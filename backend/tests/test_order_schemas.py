import pytest
from pydantic import ValidationError

from app.schemas import OrderConfirmationSnapshot
from app.schemas import OrderDeliveryResponse, OrderPreviewResponse


def test_valid_delivery_response():
    delivery = OrderDeliveryResponse(
        city="Bengaluru", address=None, distance_km=8.734,
        eta_minutes=57, eta_source="city_reference",
    )
    assert delivery.eta_minutes == 57
    assert delivery.address is None


@pytest.mark.parametrize("field,value", [
    ("city", ""),
    ("address", ""),
    ("distance_km", -1),
    ("distance_km", float("inf")),
    ("distance_km", float("nan")),
    ("eta_minutes", 0),
    ("eta_source", "unknown"),
    ("user_id", 123),
])
def test_invalid_delivery_response(field, value):
    data = {"city": "Pune", "address": "MG Road", "distance_km": 2.5,
            "eta_minutes": 20, "eta_source": "profile", field: value}
    with pytest.raises(ValidationError):
        OrderDeliveryResponse(**data)

@pytest.fixture
def preview_data():
    return {
        "confirmation_id": "12345678-1234-4234-8234-123456789abc",
        "expires_at": "2026-12-25T12:05:00Z",
        "restaurant_id": "R001", "restaurant_name": "Test Kitchen",
        "items": [{"dish_id": "D001", "dish_name": "Paneer",
                   "quantity": 2, "unit_price": 150, "subtotal": 300}],
        "total": 300, "requires_additional_confirmation": False,
        "delivery": {"city": "Pune", "address": None, "distance_km": 3,
                     "eta_minutes": 25, "eta_source": "city_reference"},
    }

def test_valid_order_preview(preview_data):
    preview = OrderPreviewResponse(**preview_data)
    assert preview.total == 300
    assert preview.items[0].quantity == 2


@pytest.mark.parametrize("field,value", [
    ("confirmation_id", "invalid"), ("expires_at", "2026-12-25T12:05:00"),
    ("restaurant_id", ""), ("restaurant_name", ""),
    ("items", []), ("total", 0), ("user_id", 123),
])
def test_invalid_order_preview(preview_data, field, value):
    preview_data[field] = value
    with pytest.raises(ValidationError):
        OrderPreviewResponse(**preview_data)

@pytest.fixture
def snapshot_data(preview_data):
    preview_data.pop("confirmation_id")
    preview_data.pop("expires_at")
    preview_data.update({
        "restaurant_city": "Pune",
        "delivery_lat": 18.5204,
        "delivery_lng": 73.8567,
        "restrictions": {
            "diet": "veg", "allergens": ["peanut"],
            "budget": 500, "budget_under": True,
        },
    })
    return preview_data

def test_valid_confirmation_snapshot(snapshot_data):
    snapshot = OrderConfirmationSnapshot(**snapshot_data)
    assert snapshot.restrictions.diet == "veg"
    assert snapshot.restrictions.budget == 500

@pytest.mark.parametrize("field,value", [
    ("delivery_lat", 91), ("delivery_lng", -181),
    ("restaurant_city", ""), ("items", []), ("user_id", 123),
])
def test_invalid_confirmation_snapshot(snapshot_data, field, value):
    snapshot_data[field] = value
    with pytest.raises(ValidationError):
        OrderConfirmationSnapshot(**snapshot_data)


@pytest.mark.parametrize("diet", [
    "veg", "nonveg", "jain", "eggetarian",
])
def test_valid_snapshot_diet(snapshot_data, diet):
    snapshot_data["restrictions"]["diet"] = diet
    snapshot = OrderConfirmationSnapshot(**snapshot_data)
    assert snapshot.restrictions.diet == diet


def test_snapshot_without_budget(snapshot_data):
    snapshot_data["restrictions"]["budget"] = None
    snapshot = OrderConfirmationSnapshot(**snapshot_data)
    assert snapshot.restrictions.budget is None


@pytest.mark.parametrize("field,value", [
    ("diet", "vegan"),
    ("allergens", "peanut"),
    ("budget", 0),
    ("budget", -100),
    ("budget_under", "unknown"),
    ("user_id", 123),
])
def test_invalid_snapshot_restrictions(snapshot_data, field, value):
    snapshot_data["restrictions"][field] = value
    with pytest.raises(ValidationError):
        OrderConfirmationSnapshot(**snapshot_data)
