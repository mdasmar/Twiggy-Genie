import json
from decimal import Decimal
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert

from app.db import SessionLocal
from app.models import Dish


def seed_dishes():
    project_root = Path(__file__).resolve().parents[2]
    file_path = project_root / "data" / "twiggy_genie_v1" / "dishes.json"

    with file_path.open(encoding="utf-8") as file:
        dishes = json.load(file, parse_float=Decimal)

    expected_ids = {f"D{i:04d}" for i in range(1, 3001)}
    actual_ids = {dish["id"] for dish in dishes}
    if len(dishes) != 3000 or actual_ids != expected_ids:
        raise ValueError("Invalid dish dataset")

    statement = insert(Dish).on_conflict_do_nothing(index_elements=["id"])

    with SessionLocal.begin() as session:
        session.execute(statement, dishes)


if __name__ == "__main__":
    seed_dishes()
