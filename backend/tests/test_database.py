import pytest

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.db import SessionLocal, engine
from app.models import Dish, Restaurant


def test_database_connection():
    with engine.connect() as connection:
        result = connection.execute(text("SELECT 1"))
        assert result.scalar_one() == 1


def test_restaurant_count():
    with SessionLocal() as session:
        statement = select(func.count()).select_from(Restaurant)
        count = session.scalar(statement)
        assert count == 120


def test_dish_count():
    with SessionLocal() as session:
        statement = select(func.count()).select_from(Dish)
        count = session.scalar(statement)
        assert count == 3000


def test_dishes_per_restaurant():
    with SessionLocal() as session:
        statement = (
            select(Restaurant.id, func.count(Dish.id))
            .outerjoin(Restaurant.dishes)
            .group_by(Restaurant.id)
        )

        results = session.execute(statement).all()

        assert len(results) == 120

        for restaurant_id, dish_count in results:
            assert dish_count == 25, restaurant_id


def test_dish_requires_existing_restaurant():
    with SessionLocal() as session:
        dish = session.get(Dish, "D0001")

        assert dish is not None
        assert session.get(Restaurant, "R999") is None

        try:
            dish.restaurant_id = "R999"

            with pytest.raises(IntegrityError) as error:
                session.flush()

            assert error.value.orig.sqlstate == "23503"
        finally:
            session.rollback()



def test_dish_price_must_be_positive():
    with SessionLocal() as session:
        dish = session.get(Dish, "D0001")

        assert dish is not None

        try:
            dish.price = 0

            with pytest.raises(IntegrityError) as error:
                session.flush()

            assert error.value.orig.sqlstate == "23514"
        finally:
            session.rollback()


def test_dish_spice_level_cannot_exceed_five():
    with SessionLocal() as session:
        dish = session.get(Dish, "D0001")

        assert dish is not None

        try:
            dish.spice_level = 6

            with pytest.raises(IntegrityError) as error:
                session.flush()

            assert error.value.orig.sqlstate == "23514"
        finally:
            session.rollback()



def test_dish_spice_level_cannot_be_negative():
    with SessionLocal() as session:
        dish = session.get(Dish, "D0001")

        assert dish is not None

        try:
            dish.spice_level = -1

            with pytest.raises(IntegrityError) as error:
                session.flush()

            assert error.value.orig.sqlstate == "23514"
        finally:
            session.rollback()



def test_dish_preparation_time_must_be_positive():
    with SessionLocal() as session:
        dish = session.get(Dish, "D0001")

        assert dish is not None

        try:
            dish.prep_minutes = 0

            with pytest.raises(IntegrityError) as error:
                session.flush()

            assert error.value.orig.sqlstate == "23514"
        finally:
            session.rollback()



def test_dish_rejects_invalid_veg_type():
    with SessionLocal() as session:
        dish = session.get(Dish, "D0001")

        assert dish is not None

        try:
            dish.veg_type = "jain"

            with pytest.raises(IntegrityError) as error:
                session.flush()

            assert error.value.orig.sqlstate == "23514"
        finally:
            session.rollback()



def test_restaurant_price_band_cannot_exceed_four():
    with SessionLocal() as session:
        restaurant = session.get(Restaurant, "R001")

        assert restaurant is not None

        try:
            restaurant.price_band = 5

            with pytest.raises(IntegrityError) as error:
                session.flush()

            assert error.value.orig.sqlstate == "23514"
        finally:
            session.rollback()



def test_restaurant_price_band_cannot_be_below_one():
    with SessionLocal() as session:
        restaurant = session.get(Restaurant, "R001")

        assert restaurant is not None

        try:
            restaurant.price_band = 0

            with pytest.raises(IntegrityError) as error:
                session.flush()

            assert error.value.orig.sqlstate == "23514"
        finally:
            session.rollback()
