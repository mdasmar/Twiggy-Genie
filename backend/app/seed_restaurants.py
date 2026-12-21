import json
from decimal import Decimal
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert

from app.db import SessionLocal
from app.models import Restaurant


def seed_restaurants():
    project_root = Path(__file__).resolve().parents[2]
    file_path = project_root / "data" / "twiggy_genie_v1" / "restaurants.json"

    with file_path.open(encoding="utf-8") as file:
        restaurants = json.load(file, parse_float=Decimal)

    expected_ids = {f"R{i:03d}" for i in range(1, 121)}
    actual_ids = {restaurant["id"] for restaurant in restaurants}
    if len(restaurants) != 120 or actual_ids != expected_ids:
        raise ValueError("Invalid restaurant dataset")

    statement = insert(Restaurant).on_conflict_do_nothing(index_elements=["id"])

    with SessionLocal.begin() as session:
        session.execute(statement, restaurants)


if __name__ == "__main__":
    seed_restaurants()
