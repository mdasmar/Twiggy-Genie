from concurrent.futures import ThreadPoolExecutor
from secrets import token_hex
from threading import Barrier

import pytest
from sqlalchemy import select

from app.cart import add_cart_item, get_cart, requires_additional_confirmation
from app.db import SessionLocal
from app.models import Cart, Restaurant
from app.security import verify_access_token


def test_get_cart_returns_empty_for_new_user(client, db_session):
    token_response = client.post("/api/eval/token", json={
        "diet": "veg",
        "allergens": [],
        "city": "Bengaluru",
        "budget": 500,
    })
    assert token_response.status_code == 200
    token = token_response.json()["token"]

    response = client.get("/api/cart", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json() == {
        "restaurant_id": None,
        "revision": 0,
        "items": [],
        "total": 0,
    }

    user_id = verify_access_token(token)
    assert user_id is not None
    assert db_session.scalar(select(Cart.id).where(Cart.user_id == user_id)) is None


def test_add_same_dish_twice_updates_one_cart_item(client):
    token_response = client.post("/api/eval/token", json={
        "diet": "veg",
        "allergens": [],
        "city": "Bengaluru",
        "budget": 1000,
    })
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}

    for quantity, total in [(1, 343), (2, 686)]:
        response = client.post("/api/cart/items", headers=headers, json={
            "dish_id": "D0001",
            "quantity": 1,
        })
        assert response.status_code == 200
        cart = response.json()
        assert cart["restaurant_id"] == "R001"
        assert cart["revision"] == quantity
        assert cart["total"] == total
        assert len(cart["items"]) == 1
        assert cart["items"][0]["dish_id"] == "D0001"
        assert cart["items"][0]["quantity"] == quantity

    saved = client.get("/api/cart", headers=headers)
    assert saved.status_code == 200
    assert saved.json() == cart


def test_over_budget_addition_preserves_cart(client):
    token_response = client.post("/api/eval/token", json={
        "diet": "veg",
        "allergens": [],
        "city": "Bengaluru",
        "budget": 500,
    })
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}

    original = client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 1}
    )
    assert original.status_code == 200

    rejected = client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "D0005", "quantity": 1}
    )
    assert rejected.status_code == 409
    assert rejected.json()["detail"] == "Cart total exceeds the active budget"

    saved = client.get("/api/cart", headers=headers)
    assert saved.status_code == 200
    assert saved.json() == original.json()


def test_patch_cart_item_sets_quantity_and_removes_at_zero(client):
    token_response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1500,
    })
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}

    added = client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 1}
    )
    assert added.status_code == 200

    for quantity, revision in [(3, 2), (2, 3), (2, 3), (0, 4)]:
        response = client.patch(
            "/api/cart/items/D0001", headers=headers, json={"quantity": quantity}
        )
        assert response.status_code == 200
        cart = response.json()
        assert cart["revision"] == revision
        assert cart["total"] == 343 * quantity
        if quantity:
            assert cart["restaurant_id"] == "R001"
            assert [item["quantity"] for item in cart["items"]] == [quantity]
        else:
            assert cart["restaurant_id"] is None
            assert cart["items"] == []


def test_clear_cart_increments_revision_once(client):
    token_response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 700,
    })
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}

    for dish_id in ("D0001", "D0005"):
        added = client.post(
            "/api/cart/items", headers=headers, json={"dish_id": dish_id, "quantity": 1}
        )
        assert added.status_code == 200
    assert added.json()["revision"] == 2
    assert len(added.json()["items"]) == 2

    expected = {"restaurant_id": None, "revision": 3, "items": [], "total": 0}
    for _ in range(2):
        cleared = client.delete("/api/cart", headers=headers)
        assert cleared.status_code == 200
        assert cleared.json() == expected

    saved = client.get("/api/cart", headers=headers)
    assert saved.status_code == 200
    assert saved.json() == expected


def test_replace_cart_item_merges_and_preserves_cart_on_budget_rejection(client):
    token_response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000,
    })
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}
    for dish_id, quantity in [("D0001", 2), ("D0005", 1)]:
        added = client.post("/api/cart/items", headers=headers, json={
            "dish_id": dish_id, "quantity": quantity,
        })
        assert added.status_code == 200

    replaced = client.post("/api/cart/items/D0001/replace", headers=headers, json={
        "replacement_dish_id": "D0005",
    })
    assert replaced.status_code == 200
    cart = replaced.json()
    assert (cart["total"], cart["revision"]) == (858, 3)
    assert [(item["dish_id"], item["quantity"]) for item in cart["items"]] == [("D0005", 3)]

    rejected = client.post("/api/cart/items/D0005/replace", headers=headers, json={
        "replacement_dish_id": "D0001",
    })
    assert rejected.status_code == 409
    assert rejected.json()["detail"] == "Cart total exceeds the active budget"
    saved = client.get("/api/cart", headers=headers)
    assert saved.status_code == 200
    assert saved.json() == cart


def test_cart_restrictions_apply_to_later_additions(client):
    token_response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500,
    })
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}
    updated = client.patch("/api/cart/restrictions", headers=headers, json={
        "allergens": ["Tree Nuts"], "budget": {"amount": 343, "under": True},
    })
    assert updated.status_code == 200
    expected = {"restaurant_id": None, "revision": 1, "items": [], "total": 0}
    assert updated.json() == expected

    for dish_id, status, detail in [
        ("D0001", 409, "Cart total exceeds the active budget"),
        ("D0004", 422, "Dish contains a restricted allergen"),
    ]:
        rejected = client.post("/api/cart/items", headers=headers, json={
            "dish_id": dish_id, "quantity": 1,
        })
        assert rejected.status_code == status
        assert rejected.json()["detail"] == detail

    saved = client.get("/api/cart", headers=headers)
    assert saved.status_code == 200
    assert saved.json() == expected


def test_eval_users_can_only_access_their_own_cart(client):
    auth_headers = []
    for _ in range(2):
        token_response = client.post("/api/eval/token", json={
            "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500,
        })
        assert token_response.status_code == 200
        auth_headers.append({"Authorization": f"Bearer {token_response.json()['token']}"})
    owner_headers, other_headers = auth_headers

    original = client.post("/api/cart/items", headers=owner_headers, json={
        "dish_id": "D0001", "quantity": 1,
    })
    assert original.status_code == 200

    empty = client.get("/api/cart", headers=other_headers)
    assert empty.status_code == 200
    assert empty.json() == {"restaurant_id": None, "revision": 0, "items": [], "total": 0}

    rejected = client.delete("/api/cart/items/D0001", headers=other_headers)
    assert rejected.status_code == 404
    assert rejected.json()["detail"] == "Cart item not found"

    saved = client.get("/api/cart", headers=owner_headers)
    assert saved.status_code == 200
    assert saved.json() == original.json()


def test_concurrent_first_additions_share_one_cart(committed_cart_owner):
    start = Barrier(2, timeout=10)

    def add_one():
        with SessionLocal() as db:
            db.connection().exec_driver_sql("SET LOCAL lock_timeout = '10s'")
            start.wait()
            return add_cart_item(db, committed_cart_owner, "D0001", 1)

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(add_one) for _ in range(2)]
        revisions = sorted(result.result(timeout=25).revision for result in pending)
    assert revisions == [1, 2]

    with SessionLocal() as db:
        cart = get_cart(db, committed_cart_owner)
        assert (cart.restaurant_id, cart.total, cart.revision) == ("R001", 686, 2)
        assert [(item.dish_id, item.quantity) for item in cart.items] == [("D0001", 2)]


def test_cart_rejects_closed_and_out_of_city_restaurants(client):
    token_response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Mumbai", "budget": 500,
    })
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}

    for dish_id, detail in [
        ("D0628", "Restaurant is closed"),
        ("D0001", "Restaurant is outside your delivery city"),
    ]:
        rejected = client.post("/api/cart/items", headers=headers, json={
            "dish_id": dish_id, "quantity": 1,
        })
        assert rejected.status_code == 422
        assert rejected.json()["detail"] == detail

    saved = client.get("/api/cart", headers=headers)
    assert saved.status_code == 200
    assert saved.json() == {
        "restaurant_id": None, "revision": 0, "items": [], "total": 0,
    }


def test_rejected_additions_preserve_populated_cart(client):
    token_response = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000,
    })
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}
    original = client.post("/api/cart/items", headers=headers, json={
        "dish_id": "D0001", "quantity": 1,
    })
    assert original.status_code == 200

    for dish_id, quantity, status, detail in [
        ("D9999", 1, 404, "Dish not found"),
        ("D0002", 1, 422, "Dish does not match your diet"),
        ("D0451", 1, 409, "Cart already contains items from another restaurant"),
        ("D0001", -1, 422, ["body", "quantity"]),
    ]:
        rejected = client.post("/api/cart/items", headers=headers, json={
            "dish_id": dish_id, "quantity": quantity,
        })
        assert rejected.status_code == status
        error = rejected.json()["detail"]
        assert (error[0]["loc"] if isinstance(error, list) else error) == detail

    saved = client.get("/api/cart", headers=headers)
    assert saved.status_code == 200
    assert saved.json() == original.json()


def test_regular_and_evaluation_carts_are_isolated(client):
    credentials = {"email": "cart-isolation@example.com", "password": token_hex(16)}
    registration = client.post("/api/auth/register", json={
        **credentials, "city": "Bengaluru", "address": "MG Road",
        "diet": "veg", "allergens": [], "default_budget": 500,
    })
    assert registration.status_code == 201
    evaluation = client.post("/api/eval/token", json={
        "city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 500,
    })
    assert evaluation.status_code == 200
    login = client.post("/api/auth/login", json=credentials)
    assert login.status_code == 200

    regular_headers = {"Authorization": f"Bearer {login.json()['token']}"}
    eval_headers = {"Authorization": f"Bearer {evaluation.json()['token']}"}
    cases = [(regular_headers, "D0001"), (eval_headers, "D0005")]
    for headers, dish_id in cases:
        added = client.post("/api/cart/items", headers=headers, json={
            "dish_id": dish_id, "quantity": 1,
        })
        assert added.status_code == 200

    for headers, dish_id in cases:
        saved = client.get("/api/cart", headers=headers)
        assert saved.status_code == 200
        assert [item["dish_id"] for item in saved.json()["items"]] == [dish_id]


@pytest.mark.parametrize(
    "diet,dish_id,allergens,expected_status",
    [
        ("veg", "D0464", [], 422),
        ("nonveg", "D0002", [], 200),
        ("jain", "D0001", [], 422),
        ("jain", "D0005", [], 200),
        ("eggetarian", "D0464", [], 200),
        ("eggetarian", "D0002", [], 422),
        ("eggetarian", "D0464", ["egg"], 422),
        ("jain", "D0004", ["tree_nut"], 422),
    ],
)
def test_cart_diet_eligibility(client, diet, dish_id, allergens, expected_status):
    token_response = client.post("/api/eval/token", json={
        "diet": diet, "allergens": allergens,
        "city": "Bengaluru", "budget": 1000,
    })
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}

    response = client.post("/api/cart/items", headers=headers, json={
        "dish_id": dish_id, "quantity": 1,
    })
    assert response.status_code == expected_status


@pytest.mark.parametrize(
    "allergens,expected",
    [
        (["Nuts"], {"nuts": "ambiguous"}),
        (["Sesame"], {"sesame": "unsupported"}),
        (["Nuts", "Sesame"], {"nuts": "ambiguous", "sesame": "unsupported"}),
    ],
)
def test_cart_rejects_unresolved_allergens(client, allergens, expected):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": allergens,
        "city": "Bengaluru", "budget": 500,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    response = client.post("/api/cart/items", headers=headers, json={
        "dish_id": "D0001", "quantity": 1,
    })
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "unresolved_allergens"
    assert detail["allergens"] == expected

    cart = client.get("/api/cart", headers=headers)
    assert cart.status_code == 200
    assert cart.json() == {"restaurant_id": None, "revision": 0, "items": [], "total": 0}


def test_over_budget_quantity_increase_preserves_cart(client, db_session):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 700,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    for dish_id in ("D0001", "D0005"):
        added = client.post("/api/cart/items", headers=headers, json={
            "dish_id": dish_id, "quantity": 1,
        })
        assert added.status_code == 200

    original = added.json()
    assert original["total"] == 629
    assert original["revision"] == 2

    rejected = client.patch("/api/cart/items/D0005", headers=headers, json={
        "quantity": 2,
    })
    assert rejected.status_code == 409
    assert rejected.json()["detail"] == "Cart total exceeds the active budget"

    db_session.expire_all()
    saved = client.get("/api/cart", headers=headers)
    assert saved.status_code == 200
    assert saved.json() == original


def test_rejected_budget_update_preserves_restrictions(client, db_session):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500,
    })
    assert token.status_code == 200
    access_token = token.json()["token"]
    headers = {"Authorization": f"Bearer {access_token}"}
    added = client.post("/api/cart/items", headers=headers, json={
        "dish_id": "D0001", "quantity": 1,
    })
    assert added.status_code == 200
    original = client.patch("/api/cart/restrictions", headers=headers, json={
        "budget": {"amount": 400, "under": False},
    })
    assert original.status_code == 200
    assert original.json()["revision"] == 2

    rejected = client.patch("/api/cart/restrictions", headers=headers, json={
        "budget": {"amount": 343, "under": True},
    })
    assert rejected.status_code == 409
    assert rejected.json()["detail"] == "Cart total exceeds the active budget"

    db_session.expire_all()
    user_id = verify_access_token(access_token)
    cart = db_session.scalar(select(Cart).where(Cart.user_id == user_id))
    assert (cart.current_budget, cart.budget_under) == (400, False)
    assert client.get("/api/cart", headers=headers).json() == original.json()


@pytest.mark.parametrize("saved,override", [
    (None, None),
    (500, 686),
])
def test_cart_missing_budget_and_override(client, saved, override):
    credentials = {"email": "budget@example.com", "password": token_hex(16)}
    registration = client.post("/api/auth/register", json={
        **credentials, "city": "Bengaluru", "address": "MG Road",
        "diet": "veg", "allergens": [], "default_budget": saved,
    })
    assert registration.status_code == 201
    login = client.post("/api/auth/login", json=credentials)
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['token']}"}

    if override is not None:
        updated = client.patch("/api/cart/restrictions", headers=headers, json={
            "budget": {"amount": override, "under": False},
        })
        assert updated.status_code == 200

    added = client.post("/api/cart/items", headers=headers, json={
        "dish_id": "D0001", "quantity": 2,
    })
    assert added.status_code == 200
    assert added.json()["total"] == 686
    profile = client.get("/api/auth/me", headers=headers)
    assert profile.json()["default_budget"] == saved


def test_cross_restaurant_replacement_preserves_cart(client, db_session):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    original = client.post("/api/cart/items", headers=headers, json={
        "dish_id": "D0001", "quantity": 1,
    })
    assert original.status_code == 200
    assert original.json()["restaurant_id"] == "R001"

    rejected = client.post("/api/cart/items/D0001/replace", headers=headers, json={
        "replacement_dish_id": "D0451",
    })
    assert rejected.status_code == 409
    assert rejected.json()["detail"] == (
        "Cart already contains items from another restaurant"
    )

    db_session.expire_all()
    saved = client.get("/api/cart", headers=headers)
    assert saved.status_code == 200
    assert saved.json() == original.json()


def test_switch_restaurant_after_clearing_cart(client):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    first = client.post("/api/cart/items", headers=headers, json={
        "dish_id": "D0001", "quantity": 1,
    })
    assert first.status_code == 200
    assert first.json()["restaurant_id"] == "R001"

    cleared = client.delete("/api/cart", headers=headers)
    assert cleared.status_code == 200
    assert cleared.json()["restaurant_id"] is None
    assert cleared.json()["revision"] == 2

    second = client.post("/api/cart/items", headers=headers, json={
        "dish_id": "D0451", "quantity": 1,
    })
    assert second.status_code == 200
    cart = second.json()
    assert cart["restaurant_id"] == "R019"
    assert cart["total"] == 286
    assert cart["revision"] == 3
    assert [item["dish_id"] for item in cart["items"]] == ["D0451"]


def test_restaurant_closure_preserves_existing_cart(client, db_session):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    original = client.post("/api/cart/items", headers=headers, json={
        "dish_id": "D0001", "quantity": 1,
    })
    assert original.status_code == 200

    restaurant = db_session.get(Restaurant, "R001")
    assert restaurant.is_open is True
    restaurant.is_open = False
    db_session.commit()

    rejected = client.patch("/api/cart/items/D0001", headers=headers, json={
        "quantity": 2,
    })
    assert rejected.status_code == 422
    assert rejected.json()["detail"] == "Restaurant is closed"

    saved = client.get("/api/cart", headers=headers)
    assert saved.status_code == 200
    assert saved.json() == original.json()


def test_diet_change_revalidates_existing_cart(client, db_session):
    token = client.post("/api/eval/token", json={
        "diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 1000,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    original = client.post("/api/cart/items", headers=headers, json={
        "dish_id": "D0002", "quantity": 1,
    })
    assert original.status_code == 200

    updated = client.patch("/api/auth/me", headers=headers, json={
        "diet": "veg",
    })
    assert updated.status_code == 200
    assert updated.json()["diet"] == "veg"

    rejected = client.patch("/api/cart/items/D0002", headers=headers, json={
        "quantity": 2,
    })
    assert rejected.status_code == 422
    assert rejected.json()["detail"] == "Dish does not match your diet"

    db_session.expire_all()
    saved = client.get("/api/cart", headers=headers)
    assert saved.status_code == 200
    assert saved.json() == original.json()


def test_new_profile_allergen_revalidates_cart(client, db_session):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    original = client.post("/api/cart/items", headers=headers, json={
        "dish_id": "D0010", "quantity": 1,
    })
    assert original.status_code == 200

    updated = client.patch("/api/auth/me", headers=headers, json={
        "allergens": ["peanut"],
    })
    assert updated.status_code == 200
    assert updated.json()["allergens"] == ["peanut"]

    rejected = client.post("/api/cart/items", headers=headers, json={
        "dish_id": "D0001", "quantity": 1,
    })
    assert rejected.status_code == 422
    assert rejected.json()["detail"] == "Dish contains a restricted allergen"

    db_session.expire_all()
    saved = client.get("/api/cart", headers=headers)
    assert saved.status_code == 200
    assert saved.json() == original.json()


def test_reduced_profile_budget_revalidates_cart(client, db_session):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1200,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    original = client.post("/api/cart/items", headers=headers, json={
        "dish_id": "D0001", "quantity": 2,
    })
    assert original.status_code == 200

    updated = client.patch("/api/auth/me", headers=headers, json={
        "default_budget": 500,
    })
    assert updated.status_code == 200
    assert updated.json()["default_budget"] == 500

    rejected = client.patch("/api/cart/items/D0001", headers=headers, json={
        "quantity": 3,
    })
    assert rejected.status_code == 409
    assert rejected.json()["detail"] == "Cart total exceeds the active budget"

    db_session.expire_all()
    saved = client.get("/api/cart", headers=headers)
    assert saved.status_code == 200
    assert saved.json() == original.json()


def test_city_change_revalidates_existing_cart(client, db_session):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    original = client.post("/api/cart/items", headers=headers, json={
        "dish_id": "D0001", "quantity": 1,
    })
    assert original.status_code == 200

    updated = client.patch("/api/auth/me", headers=headers, json={
        "city": "Mumbai",
    })
    assert updated.status_code == 200
    assert updated.json()["city"] == "Mumbai"

    rejected = client.patch("/api/cart/items/D0001", headers=headers, json={
        "quantity": 2,
    })
    assert rejected.status_code == 422
    assert rejected.json()["detail"] == "Restaurant is outside your delivery city"

    db_session.expire_all()
    saved = client.get("/api/cart", headers=headers)
    assert saved.status_code == 200
    assert saved.json() == original.json()


@pytest.mark.parametrize("change", [
    {"address": "Indiranagar"},
    {"city": "Mumbai"},
])
def test_location_change_clears_coordinates(client, change):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    location = client.patch("/api/auth/me", headers=headers, json={
        "address": "MG Road", "lat": 12.975, "lng": 77.606,
    })
    assert location.status_code == 200
    assert location.json()["lat"] is not None
    assert location.json()["lng"] is not None

    original = client.post("/api/cart/items", headers=headers, json={
        "dish_id": "D0001", "quantity": 1,
    })
    assert original.status_code == 200

    updated = client.patch("/api/auth/me", headers=headers, json=change)
    assert updated.status_code == 200
    assert updated.json()["lat"] is None
    assert updated.json()["lng"] is None
    assert client.get("/api/cart", headers=headers).json() == original.json()


def test_remove_and_clear_incompatible_items(client):
    token = client.post("/api/eval/token", json={
        "diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 1000,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    for dish_id in ("D0002", "D0014"):
        added = client.post("/api/cart/items", headers=headers, json={
            "dish_id": dish_id, "quantity": 1,
        })
        assert added.status_code == 200

    updated = client.patch("/api/auth/me", headers=headers, json={"diet": "veg"})
    assert updated.status_code == 200
    assert updated.json()["diet"] == "veg"

    removed = client.delete("/api/cart/items/D0002", headers=headers)
    assert removed.status_code == 200
    cart = removed.json()
    assert [item["dish_id"] for item in cart["items"]] == ["D0014"]
    assert (cart["total"], cart["revision"]) == (343, 3)

    cleared = client.delete("/api/cart", headers=headers)
    assert cleared.status_code == 200
    assert cleared.json() == {
        "restaurant_id": None, "revision": 4, "items": [], "total": 0,
    }


@pytest.mark.parametrize("dish_id,change,status", [
    ("D0001", {"default_budget": 500}, 409),
    ("D0002", {"diet": "veg"}, 422),
])
def test_corrective_quantity_reduction(client, dish_id, change, status):
    token = client.post("/api/eval/token", json={
        "diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 1200,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    added = client.post("/api/cart/items", headers=headers, json={
        "dish_id": dish_id, "quantity": 3,
    })
    assert added.status_code == 200
    updated = client.patch("/api/auth/me", headers=headers, json=change)
    assert updated.status_code == 200

    path = f"/api/cart/items/{dish_id}"
    reduced = client.patch(path, headers=headers, json={"quantity": 2})
    assert reduced.status_code == 200
    cart = reduced.json()
    assert cart["items"][0]["quantity"] == 2
    assert cart["revision"] == 2

    rejected = client.patch(path, headers=headers, json={"quantity": 3})
    assert rejected.status_code == status
    assert client.get("/api/cart", headers=headers).json() == cart


@pytest.mark.parametrize("first,second,change", [
    ("D0002", "D0014", {"diet": "veg"}),
    ("D0010", "D0015", {"allergens": ["peanut"]}),
])
def test_progressive_cart_replacements(client, first, second, change):
    token = client.post("/api/eval/token", json={
        "diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 1000,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    for dish_id in (first, second):
        added = client.post("/api/cart/items", headers=headers, json={
            "dish_id": dish_id, "quantity": 1,
        })
        assert added.status_code == 200

    updated = client.patch("/api/auth/me", headers=headers, json=change)
    assert updated.status_code == 200

    for old, new in [(first, "D0005"), (second, "D0007")]:
        response = client.post(f"/api/cart/items/{old}/replace", headers=headers,
                               json={"replacement_dish_id": new})
        assert response.status_code == 200

    cart = response.json()
    assert {item["dish_id"] for item in cart["items"]} == {"D0005", "D0007"}
    assert (cart["total"], cart["revision"]) == (572, 4)


def test_corrective_budget_replacement(client):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1200,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}
    added = client.post("/api/cart/items", headers=headers, json={
        "dish_id": "D0001", "quantity": 3,
    })
    assert added.status_code == 200
    updated = client.patch("/api/auth/me", headers=headers, json={"default_budget": 500})
    assert updated.status_code == 200

    replaced = client.post("/api/cart/items/D0001/replace", headers=headers, json={
        "replacement_dish_id": "D0005",
    })
    assert replaced.status_code == 200
    cart = replaced.json()
    assert (cart["total"], cart["revision"]) == (858, 2)
    assert cart["items"][0]["quantity"] == 3

    for dish_id in ("D0007", "D0001"):
        rejected = client.post("/api/cart/items/D0005/replace", headers=headers, json={
            "replacement_dish_id": dish_id,
        })
        assert rejected.status_code == 409
        assert rejected.json()["detail"] == "Cart total exceeds the active budget"
        assert client.get("/api/cart", headers=headers).json() == cart


@pytest.mark.parametrize("total,expected", [
    (1999, False),
    (2000, False),
    (2001, True),
    (3000, True),
])
def test_high_value_confirmation_policy(total, expected):
    result = requires_additional_confirmation(total)
    assert result is expected


def test_cart_rollback_after_flush(client, db_session, monkeypatch):
    response = client.post("/api/eval/token", json={
        "diet": "veg",
        "allergens": [],
        "city": "Bengaluru",
        "budget": 1000,
    })
    assert response.status_code == 200
    user_id = verify_access_token(response.json()["token"])
    assert user_id is not None

    original = add_cart_item(db_session, user_id, "D0001", 1)

    def fail_after_flush(db, owner_id):
        db.expire_all()
        updated = get_cart(db, owner_id)
        assert updated.items[0].quantity == 2
        assert updated.revision == 2
        raise RuntimeError("Simulated failure after flush")

    monkeypatch.setattr("app.cart.get_cart", fail_after_flush)

    with pytest.raises(RuntimeError, match="Simulated failure after flush"):
        add_cart_item(db_session, user_id, "D0001", 1)

    db_session.expire_all()
    assert get_cart(db_session, user_id) == original


@pytest.mark.parametrize("method,path,payload", [
    ("GET", "/api/cart", None),
    ("DELETE", "/api/cart", None),
    ("POST", "/api/cart/items", {"dish_id": "D0001", "quantity": 1}),
    ("PATCH", "/api/cart/items/D0001", {"quantity": 2}),
    ("DELETE", "/api/cart/items/D0001", None),
    ("POST", "/api/cart/items/D0001/replace", {
        "replacement_dish_id": "D0002",
    }),
    ("PATCH", "/api/cart/restrictions", {"allergens": ["milk"]}),
])
def test_cart_requires_authentication(client, method, path, payload):
    response = client.request(method, path, json=payload)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["detail"] == "Invalid or missing authentication token"

@pytest.mark.parametrize("field,value", [
    ("user_id", 999999),
    ("price", 1),
    ("unit_price", 1),
])
def test_cart_rejects_client_ownership_and_prices(client, field, value):
    response = client.post("/api/eval/token", json={
        "diet": "veg",
        "allergens": [],
        "city": "Bengaluru",
        "budget": 1000,
    })
    assert response.status_code == 200
    headers = {"Authorization": f"Bearer {response.json()['token']}"}

    original = client.get("/api/cart", headers=headers)
    assert original.status_code == 200

    payload = {"dish_id": "D0001", "quantity": 1, field: value}
    rejected = client.post("/api/cart/items", headers=headers, json=payload)

    assert rejected.status_code == 422
    error = rejected.json()["detail"][0]
    assert error["type"] == "extra_forbidden"
    assert error["loc"] == ["body", field]

    saved = client.get("/api/cart", headers=headers)
    assert saved.status_code == 200
    assert saved.json() == original.json()


def test_same_dish_isolated_between_users(client):
    auth_headers = []
    for _ in range(2):
        response = client.post("/api/eval/token", json={
            "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000,
        })
        assert response.status_code == 200
        headers = {"Authorization": f"Bearer {response.json()['token']}"}
        auth_headers.append(headers)
        added = client.post("/api/cart/items", headers=headers, json={
            "dish_id": "D0001", "quantity": 1,
        })
        assert added.status_code == 200
        assert added.json()["revision"] == 1

    first, second = auth_headers
    updated = client.patch("/api/cart/items/D0001", headers=first, json={"quantity": 2})
    assert updated.status_code == 200
    assert updated.json()["revision"] == 2
    assert updated.json()["items"][0]["quantity"] == 2

    other = client.get("/api/cart", headers=second)
    assert other.status_code == 200
    assert other.json()["revision"] == 1
    assert other.json()["items"][0]["quantity"] == 1
    assert other.json()["total"] == 343


def test_cart_view_includes_only_owners_restrictions(client):
    def account():
        result = client.post("/api/eval/token", json={
            "diet": "veg", "city": "Bengaluru", "allergens": [], "budget": 500,
        })
        return {"Authorization": f"Bearer {result.json()['token']}"}

    assert client.get("/api/cart/view").status_code == 401
    owner, second = account(), account()
    saved = client.patch("/api/cart/restrictions", headers=owner, json={
        "budget": {"amount": 450, "under": True}, "allergens": ["soy"],
    })
    assert saved.status_code == 200
    view = client.get("/api/cart/view", headers=owner)
    assert view.json() == {
        **saved.json(), "current_budget": 450, "budget_under": True, "current_allergens": ["soy"],
    }
    other = client.get("/api/cart/view", headers=second).json()
    assert other["current_allergens"] == []
    assert other["current_budget"] is None
