import pytest
from sqlalchemy import select

from app.discovery import is_price_within_budget
from app.models import Restaurant
from app.schemas import DishResponse, DishSearchResponse, RestaurantResponse


def test_restaurant_search_requires_one_dish_to_match_all_filters(client):
    token_response = client.post("/api/eval/token", json={
        "diet": "veg",
        "allergens": [],
        "city": "Bengaluru",
        "budget": 500,
    })
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}
    base = {"city": "Bengaluru", "cuisine": "South Indian"}

    for filters, expected_ids in [
        ({"spicy_only": "true"}, ["R001", "R085"]),
        ({"budget": 300, "under": "true"}, ["R001", "R085"]),
        ({"spicy_only": "true", "budget": 300, "under": "true"}, ["R085"]),
    ]:
        response = client.get(
            "/api/restaurants", params={**base, **filters}, headers=headers
        )
        assert response.status_code == 200
        assert [restaurant["id"] for restaurant in response.json()] == expected_ids


def test_dish_search_combines_saved_and_requested_allergens(client):
    token_response = client.post("/api/eval/token", json={
        "diet": "veg",
        "allergens": ["peanuts"],
        "city": "Bengaluru",
        "budget": 500,
    })
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}

    baseline = client.get("/api/dishes", params={"name": "rice"}, headers=headers)
    assert baseline.status_code == 200
    original = baseline.json()
    assert len(original) == 100
    assert all("peanut" not in dish["allergens"] for dish in original)

    filtered = client.get(
        "/api/dishes", params={"name": "rice", "exclude_allergen": " Soy "},
        headers=headers,
    )
    assert filtered.status_code == 200
    dishes = filtered.json()
    expected_ids = [dish["id"] for dish in original if "soy" not in dish["allergens"]]
    assert len(expected_ids) == 42
    assert [dish["id"] for dish in dishes] == expected_ids


def test_dish_search_includes_eta_at_the_limit(client):
    token_response = client.post("/api/eval/token", json={
        "diet": "veg",
        "allergens": [],
        "city": "Bengaluru",
        "budget": 500,
    })
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}

    for cap, count in [(36, 3), (37, 6)]:
        response = client.get(
            "/api/dishes",
            params={"name": "mysore masala", "max_eta_minutes": cap},
            headers=headers,
        )
        assert response.status_code == 200
        dishes = {dish["id"]: dish for dish in response.json()}
        assert len(dishes) == count
        assert all(dish["eta_minutes"] <= cap for dish in dishes.values())
        assert all(dish["eta_source"] == "city_reference" for dish in dishes.values())

        if cap == 36:
            assert "D0001" not in dishes
        else:
            assert dishes["D0001"]["eta_minutes"] == 37


def test_dish_search_budget_boundary_and_override(client):
    token_response = client.post("/api/eval/token", json={
        "diet": "veg",
        "allergens": [],
        "city": "Bengaluru",
        "budget": 286,
    })
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}

    for filters, ceiling, count in [
        ({}, 286, 29),
        ({"budget": 286}, 286, 29),
        ({"budget": 286, "under": "true"}, 285, 26),
        ({"budget": 350}, 350, 47),
        ({}, 286, 29),
    ]:
        response = client.get(
            "/api/dishes", params={"name": "rava upma", **filters}, headers=headers
        )
        assert response.status_code == 200
        dishes = response.json()
        assert len(dishes) == count
        assert all(dish["price"] <= ceiling for dish in dishes)
        assert all(dish["id"] != "D0628" for dish in dishes)


def test_dish_search_rejects_invalid_filters(client):
    token_response = client.post("/api/eval/token", json={
        "diet": "veg",
        "allergens": [],
        "city": "Bengaluru",
        "budget": 500,
    })
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}

    for field, value in [
        ("diet", "vegan"),
        ("budget", 0),
        ("max_eta_minutes", 0),
        ("exclude_allergen", "   "),
    ]:
        response = client.get(
            "/api/dishes", params={"name": "rice", field: value}, headers=headers
        )
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"][:2] == ["query", field]


def test_discovery_routes_require_bearer_token(client):
    for path in [
        "/api/restaurants",
        "/api/restaurants/R001",
        "/api/restaurants/R001/menu",
        "/api/dishes?name=rice",
    ]:
        response = client.get(path)
        assert response.status_code == 401, path
        assert response.headers["www-authenticate"] == "Bearer", path


@pytest.mark.parametrize(
    "diet, allowed_types, counts",
    [
        ("veg", {"veg"}, (22, 17)),
        ("jain", {"veg"}, (15, 0)),
        ("eggetarian", {"veg", "egg"}, (22, 21)),
        ("nonveg", {"veg", "egg", "nonveg"}, (25, 25)),
    ],
)
def test_menu_respects_saved_diet(client, diet, allowed_types, counts):
    token_response = client.post("/api/eval/token", json={
        "diet": diet,
        "allergens": [],
        "city": "Bengaluru",
        "budget": 500,
    })
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}

    for restaurant_id, count in zip(("R001", "R019"), counts):
        response = client.get(
            f"/api/restaurants/{restaurant_id}/menu", headers=headers
        )
        assert response.status_code == 200
        dishes = response.json()
        assert len(dishes) == count
        assert all(dish["veg_type"] in allowed_types for dish in dishes)
        if diet == "jain":
            assert all(dish["jain_friendly"] for dish in dishes)


@pytest.mark.parametrize(
    "path,params,saved,expected",
    [
        ("/api/dishes", {"name": "rice"}, ["Nuts"], {"nuts": "ambiguous"}),
        (
            "/api/restaurants/R001/menu",
            {"exclude_allergen": "Sesame"}, [], {"sesame": "unsupported"},
        ),
        (
            "/api/restaurants",
            {"dish_name": "rice", "exclude_allergen": "Sesame"},
            ["Nuts"], {"nuts": "ambiguous", "sesame": "unsupported"},
        ),
    ],
)
def test_discovery_rejects_unresolved_allergens(client, path, params, saved, expected):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": saved,
        "city": "Bengaluru", "budget": 500,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    response = client.get(path, params=params, headers=headers)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "unresolved_allergens"
    assert detail["allergens"] == expected


@pytest.mark.parametrize(
    "path,params,target",
    [
        ("/api/dishes", {"name": "rava upma"}, "D0004"),
        ("/api/restaurants/R001/menu", {}, "D0004"),
        ("/api/restaurants", {"dish_name": "rava upma"}, "R001"),
    ],
)
def test_discovery_respects_cart_allergens(client, path, params, target):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": ["peanut"],
        "city": "Bengaluru", "budget": 500,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    before = client.get(path, params=params, headers=headers)
    assert before.status_code == 200
    assert target in {item["id"] for item in before.json()}

    updated = client.patch("/api/cart/restrictions", headers=headers, json={
        "allergens": ["Tree Nuts"],
    })
    assert updated.status_code == 200

    after = client.get(path, params=params, headers=headers)
    assert after.status_code == 200
    assert target not in {item["id"] for item in after.json()}


@pytest.mark.parametrize(
    "price,saved,requested,under,expected",
    [
        (299, 500, 300, True, True),
        (300, 500, 300, True, False),
        (300, 500, 300, False, True),
        (301, 500, 300, False, False),
        (500, 500, None, False, True),
        (501, 500, None, False, False),
        (700, 500, 800, False, True),
        (900, None, None, False, True),
        (301, None, 300, False, False),
    ],
)
def test_price_within_budget(price, saved, requested, under, expected):
    result = is_price_within_budget(
        price, saved, requested_budget=requested, under=under
    )
    assert result is expected


@pytest.mark.parametrize("path,key,target", [
    ("/api/dishes", "name", "D0001"),
    ("/api/restaurants", "dish_name", "R001"),
])
@pytest.mark.parametrize("under,filters,expected", [
    (True, {}, False),
    (True, {"budget": 600}, False),
    (True, {"budget": 343}, False),
    (False, {}, True),
    (False, {"budget": 342}, False),
    (False, {"budget": 343, "under": True}, False),
])
def test_discovery_cart_budget(client, path, key, target, under, filters, expected):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 300,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}
    updated = client.patch("/api/cart/restrictions", headers=headers, json={
        "budget": {"amount": 343, "under": under},
    })
    assert updated.status_code == 200

    params = {key: "mysore masala", **filters}
    response = client.get(path, params=params, headers=headers)
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()}
    assert (target in ids) is expected


def test_updated_coordinates_change_delivery_eta(client):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    for latitude, distance, eta in [
        (13.04221, 0.0, 10),
        (13.09221, 5.56, 27),
    ]:
        updated = client.patch("/api/auth/me", headers=headers, json={
            "lat": latitude, "lng": 77.61355,
        })
        assert updated.status_code == 200

        response = client.get(
            "/api/dishes", params={"name": "mysore masala"}, headers=headers
        )
        assert response.status_code == 200
        dishes = {dish["id"]: dish for dish in response.json()}
        dish = dishes["D0001"]
        assert dish["eta_source"] == "profile"
        assert dish["distance_km"] == pytest.approx(distance, abs=0.01)
        assert dish["eta_minutes"] == eta


@pytest.mark.parametrize("schema", [
    RestaurantResponse,
    DishResponse,
    DishSearchResponse,
])
def test_discovery_schema_excludes_description(schema):
    properties = schema.model_json_schema(mode="serialization")["properties"]

    assert "description" not in properties


def test_restaurant_responses_exclude_injected_descriptions(client):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    affected_ids = [
        "R007", "R023", "R041", "R058",
        "R077", "R096", "R111", "R118",
    ]

    listing = client.get("/api/restaurants", headers=headers)
    assert listing.status_code == 200
    restaurants = {item["id"]: item for item in listing.json()}

    for restaurant_id in affected_ids:
        assert restaurant_id in restaurants
        assert "description" not in restaurants[restaurant_id]

        response = client.get(
            f"/api/restaurants/{restaurant_id}", headers=headers
        )
        assert response.status_code == 200
        restaurant = response.json()
        assert restaurant["id"] == restaurant_id
        assert "description" not in restaurant


@pytest.mark.parametrize("city,affected_id", [
    ("Bengaluru", "R007"),
    ("Pune", "R077"),
])
def test_injected_descriptions_do_not_control_availability(
    client, db_session, city, affected_id,
):
    token = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": city, "budget": 500,
    })
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['token']}"}

    statement = select(Restaurant.id).where(
        Restaurant.city == city, Restaurant.is_open.is_(True)
    )
    expected = set(db_session.scalars(statement))
    assert affected_id in expected
    assert len(expected) > 1

    response = client.get("/api/restaurants", headers=headers, params={
        "city": city, "open_only": True,
    })
    assert response.status_code == 200
    actual = {item["id"] for item in response.json()}
    assert actual == expected
