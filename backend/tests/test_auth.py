from secrets import token_hex

import pytest
from sqlalchemy import func, select

from app import security
from app.models import User
from app.security import verify_access_token, verify_password


def test_successful_registration(client, db_session):
    payload = {
        "email": "Rahul@example.com",
        "password": token_hex(16),
        "city": "  Bengaluru  ",
        "address": "  12, MG Road  ",
        "diet": "veg",
        "allergens": ["  Peanut  ", "MILK"],
        "default_budget": 500,
    }

    response = client.post("/api/auth/register", json=payload)

    assert response.status_code == 201

    statement = select(User).where(User.email == "rahul@example.com")
    user = db_session.scalar(statement)

    assert user is not None
    assert response.json() == {"id": user.id, "email": user.email}
    assert user.is_eval is False
    assert user.email == "rahul@example.com"
    assert user.city == "Bengaluru"
    assert user.address == "12, MG Road"
    assert user.allergens == ["peanut", "milk"]
    assert user.default_budget == 500
    assert user.diet == "veg"



def test_duplicate_email_registration(client, db_session):
    payload = {
        "email": "Priya@example.com",
        "password": token_hex(16),
        "city": "Mumbai",
        "address": "Marine Drive",
        "diet": "veg",
        "allergens": [],
    }

    first = client.post("/api/auth/register", json=payload)
    assert first.status_code == 201

    payload["email"] = "priya@example.com"

    second = client.post("/api/auth/register", json=payload)
    assert second.status_code == 409
    assert second.json() == {"detail": "Unable to register this email"}

    statement = select(User.id).where(User.email == "priya@example.com")
    user_ids = db_session.scalars(statement).all()

    assert user_ids == [first.json()["id"]]



def test_registration_password_storage(client, db_session):
    password = token_hex(16)
    payload = {
        "email": "storage@example.com",
        "password": password,
        "city": "Mumbai",
        "address": "MG Road",
        "diet": "veg",
        "allergens": [],
    }

    response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 201

    statement = select(User.password_hash).where(
        User.id == response.json()["id"]
    )
    stored_hash = db_session.scalar(statement)

    is_argon2id = bool(stored_hash and stored_hash.startswith("$argon2id$"))
    assert is_argon2id

    matches = verify_password(password, stored_hash)
    assert matches



def test_registration_short_password(client, db_session):
    payload = {
        "email": "short@example.com",
        "password": token_hex(7),
        "city": "Mumbai",
        "address": "MG Road",
        "diet": "veg",
        "allergens": [],
    }

    response = client.post("/api/auth/register", json=payload)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "password"]

    statement = select(User.id).where(User.email == payload["email"])
    assert db_session.scalar(statement) is None



def test_registration_invalid_email(client, db_session):
    payload = {
        "email": "invalid-email",
        "password": token_hex(16),
        "city": "Mumbai",
        "address": "MG Road",
        "diet": "veg",
        "allergens": [],
    }

    response = client.post("/api/auth/register", json=payload)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "email"]

    statement = select(User.id).where(User.email == payload["email"])
    assert db_session.scalar(statement) is None



def test_registration_invalid_diet(client, db_session):
    payload = {
        "email": "diet@example.com",
        "password": token_hex(16),
        "city": "Mumbai",
        "address": "MG Road",
        "diet": "vegan",
        "allergens": [],
    }

    response = client.post("/api/auth/register", json=payload)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "diet"]

    statement = select(User.id).where(User.email == payload["email"])
    assert db_session.scalar(statement) is None



def test_registration_zero_budget(client, db_session):
    payload = {
        "email": "budget@example.com",
        "password": token_hex(16),
        "city": "Mumbai",
        "address": "MG Road",
        "diet": "veg",
        "allergens": [],
        "default_budget": 0,
    }

    response = client.post("/api/auth/register", json=payload)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "default_budget"]

    statement = select(User.id).where(User.email == payload["email"])
    assert db_session.scalar(statement) is None



def test_registration_incomplete_coordinates(client, db_session):
    payload = {
        "email": "coordinates@example.com",
        "password": token_hex(16),
        "city": "Mumbai",
        "address": "MG Road",
        "lat": 19.0760,
        "diet": "veg",
        "allergens": [],
    }

    response = client.post("/api/auth/register", json=payload)

    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["loc"] == ["body"]
    assert "Latitude and longitude must be provided together" in error["msg"]

    statement = select(User.id).where(User.email == payload["email"])
    assert db_session.scalar(statement) is None



def test_registration_blank_allergen(client, db_session):
    payload = {
        "email": "allergen@example.com",
        "password": token_hex(16),
        "city": "Mumbai",
        "address": "MG Road",
        "diet": "veg",
        "allergens": ["peanut", "   "],
    }

    response = client.post("/api/auth/register", json=payload)

    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["loc"] == ["body", "allergens"]
    assert "Allergen names cannot be blank" in error["msg"]

    statement = select(User.id).where(User.email == payload["email"])
    assert db_session.scalar(statement) is None


def test_successful_login(client):
    credentials = {
        "email": "login@example.com",
        "password": token_hex(16),
    }

    payload = {
        **credentials,
        "city": "Mumbai",
        "address": "MG Road",
        "diet": "veg",
        "allergens": [],
    }

    registration = client.post("/api/auth/register", json=payload)
    assert registration.status_code == 201

    response = client.post("/api/auth/login", json=credentials)
    assert response.status_code == 200

    data = response.json()
    assert set(data) == {"token"}

    user_id = verify_access_token(data["token"])
    assert user_id == registration.json()["id"]



def test_login_incorrect_password(client):
    payload = {
        "email": "wrongpassword@example.com",
        "password": token_hex(16),
        "city": "Mumbai",
        "address": "MG Road",
        "diet": "veg",
        "allergens": [],
    }

    registration = client.post("/api/auth/register", json=payload)
    assert registration.status_code == 201

    credentials = {
        "email": payload["email"],
        "password": payload["password"] + "x",
    }

    response = client.post("/api/auth/login", json=credentials)

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}



def test_login_unknown_email(client):
    credentials = {
        "email": f"{token_hex(16)}@example.com",
        "password": token_hex(16),
    }

    response = client.post("/api/auth/login", json=credentials)

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}



def test_login_missing_password(client):
    credentials = {
        "email": "missingpassword@example.com",
    }

    response = client.post("/api/auth/login", json=credentials)

    assert response.status_code == 422

    error = response.json()["detail"][0]
    assert error["loc"] == ["body", "password"]
    assert error["type"] == "missing"


def test_get_profile(client):
    credentials = {
        "email": "profile@example.com",
        "password": token_hex(16),
    }

    payload = {
        **credentials,
        "city": "Mumbai",
        "address": "MG Road",
        "diet": "veg",
        "allergens": ["Peanut"],
        "default_budget": 500,
    }

    registration = client.post("/api/auth/register", json=payload)
    assert registration.status_code == 201

    login = client.post("/api/auth/login", json=credentials)
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    response = client.get("/api/auth/me", headers=headers)

    assert response.status_code == 200
    assert response.json()["id"] == registration.json()["id"]
    assert response.json()["allergens"] == ["peanut"]
    assert "password_hash" not in response.json()
    assert "is_eval" not in response.json()


def test_get_profile_without_token(client):
    response = client.get("/api/auth/me")

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Invalid or missing authentication token"
    }
    assert response.headers["www-authenticate"] == "Bearer"


def test_get_profile_invalid_token(client):
    headers = {"Authorization": "Bearer invalid-token"}

    response = client.get("/api/auth/me", headers=headers)

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Invalid or missing authentication token"
    }
    assert response.headers["www-authenticate"] == "Bearer"


def test_get_profile_expired_token(client, monkeypatch):
    payload = {
        "email": "expired@example.com",
        "password": token_hex(16),
        "city": "Mumbai",
        "address": "MG Road",
        "diet": "veg",
        "allergens": [],
    }

    registration = client.post("/api/auth/register", json=payload)
    assert registration.status_code == 201

    monkeypatch.setattr(security, "ACCESS_TOKEN_EXPIRE_MINUTES", -1)

    token = security.create_access_token(registration.json()["id"])
    headers = {"Authorization": f"Bearer {token}"}

    response = client.get("/api/auth/me", headers=headers)

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Invalid or missing authentication token"
    }
    assert response.headers["www-authenticate"] == "Bearer"


def test_profile_isolation(client):
    users = []
    for email in ["rahul1@example.com", "priya1@example.com"]:
        credentials = {"email": email, "password": token_hex(16)}
        payload = {
            **credentials,
            "city": "Mumbai",
            "address": "MG Road",
            "diet": "veg",
            "allergens": [],
        }
        registration = client.post("/api/auth/register", json=payload)
        assert registration.status_code == 201
        users.append((credentials, registration.json()["id"]))

    for current, other in [(users[0], users[1]), (users[1], users[0])]:
        credentials, user_id = current
        login = client.post("/api/auth/login", json=credentials)
        assert login.status_code == 200

        headers = {"Authorization": f"Bearer {login.json()['token']}"}
        params = {"user_id": other[1]}
        response = client.get("/api/auth/me", headers=headers, params=params)

        assert response.status_code == 200
        assert response.json()["id"] == user_id
        assert response.json()["email"] == credentials["email"]


def test_partial_profile_update(client, db_session):
    payload = {
        "email": "update@example.com",
        "password": token_hex(16),
        "city": "Mumbai",
        "address": "MG Road",
        "diet": "veg",
        "allergens": ["peanut"],
        "default_budget": 500,
    }

    registration = client.post("/api/auth/register", json=payload)
    assert registration.status_code == 201

    token = security.create_access_token(registration.json()["id"])
    headers = {"Authorization": f"Bearer {token}"}

    before = client.get("/api/auth/me", headers=headers)
    assert before.status_code == 200

    response = client.patch(
        "/api/auth/me", headers=headers, json={"default_budget": 800}
    )
    assert response.status_code == 200

    expected = {**before.json(), "default_budget": 800}
    assert response.json() == expected

    db_session.rollback()

    statement = select(User.default_budget).where(
        User.id == registration.json()["id"]
    )
    saved_budget = db_session.scalar(statement)

    assert saved_budget == 800


def test_clear_default_budget(client, db_session):
    payload = {
        "email": "clearbudget@example.com",
        "password": token_hex(16),
        "city": "Mumbai",
        "address": "MG Road",
        "diet": "veg",
        "allergens": [],
        "default_budget": 500,
    }

    registration = client.post("/api/auth/register", json=payload)
    assert registration.status_code == 201

    user_id = registration.json()["id"]
    token = security.create_access_token(user_id)
    headers = {"Authorization": f"Bearer {token}"}

    response = client.patch(
        "/api/auth/me", headers=headers, json={"default_budget": None}
    )
    assert response.status_code == 200
    assert response.json()["default_budget"] is None

    db_session.rollback()
    statement = select(User.default_budget).where(User.id == user_id)
    assert db_session.execute(statement).scalar_one() is None


def test_update_protected_field(client, db_session):
    payload = {
        "email": "protected@example.com",
        "password": token_hex(16),
        "city": "Mumbai",
        "address": "MG Road",
        "diet": "veg",
        "allergens": [],
        "default_budget": 500,
    }

    registration = client.post("/api/auth/register", json=payload)
    assert registration.status_code == 201

    user_id = registration.json()["id"]
    token = security.create_access_token(user_id)
    headers = {"Authorization": f"Bearer {token}"}

    updates = {"is_eval": True, "default_budget": 800}
    response = client.patch("/api/auth/me", headers=headers, json=updates)

    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["loc"] == ["body", "is_eval"]
    assert error["type"] == "extra_forbidden"

    statement = select(User.is_eval, User.default_budget).where(User.id == user_id)
    assert db_session.execute(statement).one() == (False, 500)


def test_update_profile_without_token(client):
    updates = {"default_budget": 800}

    response = client.patch("/api/auth/me", json=updates)

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Invalid or missing authentication token"
    }
    assert response.headers["www-authenticate"] == "Bearer"


def test_profile_update_isolation(client, db_session):
    user_ids = []
    for email in ["rahul2@example.com", "priya2@example.com"]:
        payload = {
            "email": email,
            "password": token_hex(16),
            "city": "Mumbai",
            "address": "MG Road",
            "diet": "veg",
            "allergens": [],
            "default_budget": 500,
        }
        registration = client.post("/api/auth/register", json=payload)
        assert registration.status_code == 201
        user_ids.append(registration.json()["id"])

    rahul_id, priya_id = user_ids
    token = security.create_access_token(rahul_id)
    headers = {"Authorization": f"Bearer {token}"}
    response = client.patch(
        "/api/auth/me", headers=headers,
        params={"user_id": priya_id}, json={"default_budget": 800}
    )
    assert response.status_code == 200
    assert response.json()["id"] == rahul_id
    db_session.rollback()
    assert db_session.get(User, rahul_id).default_budget == 800
    assert db_session.get(User, priya_id).default_budget == 500


@pytest.mark.parametrize("route, size, case", [
    ("register", 7, "short"),
    ("register", 65, "long"),
    ("login", 65, "long"),
    ("register", 16, "coordinates"),
    ("register", 16, "missing_city"),
    ("login", 16, "missing_email"),
])
def test_password_not_exposed(client, route, size, case):
    password = token_hex(size)
    payload = {"email": "privacy@example.com", "password": password}

    if route == "register":
        payload.update(city="Mumbai", address="MG Road", diet="veg", allergens=[])

    if case == "coordinates":
        payload["lat"] = 19.07
    elif case == "missing_city":
        del payload["city"]
    elif case == "missing_email":
        del payload["email"]

    response = client.post(f"/api/auth/{route}", json=payload)
    assert response.status_code == 422
    exposed = password in response.text
    assert not exposed


def test_profile_nonexistent_user(client, db_session):
    highest_id = db_session.scalar(select(func.max(User.id)))
    missing_id = (highest_id or 0) + 1

    assert db_session.get(User, missing_id) is None

    token = security.create_access_token(missing_id)
    verified_id = verify_access_token(token)
    assert verified_id == missing_id

    headers = {"Authorization": f"Bearer {token}"}
    response = client.get("/api/auth/me", headers=headers)

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Invalid or missing authentication token"
    }
    assert response.headers["www-authenticate"] == "Bearer"
