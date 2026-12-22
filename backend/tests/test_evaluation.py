from sqlalchemy import func, select

from app.models import User
from app.security import verify_access_token


def test_create_eval_token(client, db_session):
    payload = {
        "diet": "veg",
        "allergens": [" Peanut "],
        "city": "Mumbai",
        "budget": 500,
    }

    response = client.post("/api/eval/token", json=payload)
    assert response.status_code == 200

    data = response.json()
    assert set(data) == {"token"}

    user_id = verify_access_token(data["token"])
    assert user_id is not None

    user = db_session.get(User, user_id)
    assert user is not None
    assert user.is_eval is True
    assert user.email is None
    assert user.password_hash is None
    assert user.city == "Mumbai"
    assert user.diet == "veg"
    assert user.allergens == ["peanut"]
    assert user.default_budget == 500


def test_eval_token_creates_fresh_users(client, db_session):
    payload = {
        "diet": "jain",
        "allergens": ["milk"],
        "city": "Mumbai",
        "budget": 500,
    }

    first = client.post("/api/eval/token", json=payload)
    second = client.post("/api/eval/token", json=payload)

    assert first.status_code == 200
    assert second.status_code == 200

    first_id = verify_access_token(first.json()["token"])
    second_id = verify_access_token(second.json()["token"])

    assert first_id is not None
    assert second_id is not None
    assert first_id != second_id

    first_user = db_session.get(User, first_id)
    second_user = db_session.get(User, second_id)

    assert first_user.is_eval is True
    assert second_user.is_eval is True


def test_eval_profile_isolation(client):
    payload = {
        "diet": "veg",
        "allergens": [],
        "city": "Mumbai",
        "budget": 500,
    }

    first = client.post("/api/eval/token", json=payload)
    second = client.post("/api/eval/token", json=payload)
    assert first.status_code == 200
    assert second.status_code == 200

    first_headers = {"Authorization": f"Bearer {first.json()['token']}"}
    second_headers = {"Authorization": f"Bearer {second.json()['token']}"}

    update = client.patch(
        "/api/auth/me", headers=first_headers, json={"default_budget": 800}
    )
    assert update.status_code == 200

    first_profile = client.get("/api/auth/me", headers=first_headers)
    second_profile = client.get("/api/auth/me", headers=second_headers)

    assert first_profile.status_code == 200
    assert second_profile.status_code == 200
    assert first_profile.json()["default_budget"] == 800
    assert second_profile.json()["default_budget"] == 500


def test_eval_invalid_diet(client, db_session):
    payload = {
        "diet": "vegan",
        "allergens": [],
        "city": "Mumbai",
        "budget": 500,
    }

    statement = select(func.count()).select_from(User).where(
        User.is_eval.is_(True)
    )

    before = db_session.scalar(statement)
    db_session.rollback()

    response = client.post("/api/eval/token", json=payload)

    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["loc"] == ["body", "diet"]
    assert error["type"] == "literal_error"

    after = db_session.scalar(statement)
    assert after == before


def test_eval_missing_budget(client, db_session):
    payload = {
        "diet": "veg",
        "allergens": [],
        "city": "Mumbai",
    }

    statement = select(func.count()).select_from(User).where(
        User.is_eval.is_(True)
    )

    before = db_session.scalar(statement)
    db_session.rollback()

    response = client.post("/api/eval/token", json=payload)

    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["loc"] == ["body", "budget"]
    assert error["type"] == "missing"

    after = db_session.scalar(statement)
    assert after == before
