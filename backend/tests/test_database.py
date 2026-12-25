from uuid import uuid4
import pytest

from sqlalchemy import func, select, text
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from app import init_db
from app.db import SessionLocal, engine
from app.models import Cart, CartItem, Dish, Restaurant, User


def test_repeatable_database_initialization(db_session, monkeypatch):
    connection = db_session.connection()
    schema = f"test_init_{uuid4().hex}"
    connection.execute(text(f"CREATE SCHEMA {schema}"))
    connection.execute(text(f"SET LOCAL search_path TO {schema}"))
    monkeypatch.setattr(init_db, "engine", connection)

    expected = {
        "restaurants", "dishes", "users", "carts", "cart_items",
        "order_confirmations", "orders", "order_items",
    }

    assert inspect(connection).get_table_names(schema=schema) == []
    init_db.initialize_database()
    assert set(inspect(connection).get_table_names(schema=schema)) == expected

    user = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(user)
    db_session.flush()
    user_id = user.id

    init_db.initialize_database()
    assert set(inspect(connection).get_table_names(schema=schema)) == expected
    db_session.expire_all()
    assert db_session.get(User, user_id).city == "Bengaluru"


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


@pytest.mark.parametrize("invalid_quantity", [0, -1])
def test_cart_item_requires_positive_quantity(db_session, invalid_quantity):
    user = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(user)
    db_session.flush()

    cart = Cart(user_id=user.id, restaurant_id="R001")
    item = CartItem(cart=cart, dish_id="D0001", quantity=2)
    db_session.add_all([cart, item])
    db_session.flush()

    with pytest.raises(IntegrityError) as error:
        with db_session.begin_nested():
            item.quantity = invalid_quantity
            db_session.flush()

    assert error.value.orig.diag.constraint_name == "check_cart_item_quantity"
    assert item.quantity == 2


def test_user_cannot_have_two_carts(db_session):
    user = User(is_eval=True, city="Bengaluru", diet="veg", allergens=[])
    db_session.add(user)
    db_session.flush()

    first_cart = Cart(user_id=user.id)
    db_session.add(first_cart)
    db_session.flush()

    with pytest.raises(IntegrityError) as error:
        with db_session.begin_nested():
            db_session.add(Cart(user_id=user.id))
            db_session.flush()

    assert error.value.orig.sqlstate == "23505"
    carts = db_session.scalars(select(Cart).where(Cart.user_id == user.id)).all()
    assert [cart.id for cart in carts] == [first_cart.id]
