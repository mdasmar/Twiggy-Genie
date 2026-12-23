from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    city: Mapped[str] = mapped_column(Text)
    cuisine: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    lat: Mapped[Decimal]
    lng: Mapped[Decimal]
    rating: Mapped[Decimal]
    open_hours: Mapped[str] = mapped_column(Text)
    is_open: Mapped[bool]
    price_band: Mapped[int]

    dishes: Mapped[list["Dish"]] = relationship(
        back_populates="restaurant"
    )

    __table_args__ = (CheckConstraint("price_band BETWEEN 1 AND 4"),)



class Dish(Base):
    __tablename__ = "dishes"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        Text, ForeignKey("restaurants.id")
    )
    name: Mapped[str] = mapped_column(Text)
    veg_type: Mapped[str] = mapped_column(Text)
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    allergens: Mapped[list[str]] = mapped_column(ARRAY(Text))
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[Decimal]

    restaurant: Mapped[Restaurant] = relationship(
        back_populates="dishes"
    )

    __table_args__ = (
        CheckConstraint("veg_type IN ('veg', 'egg', 'nonveg')"),
        CheckConstraint("spice_level BETWEEN 0 AND 5"),
        CheckConstraint("price > 0"),
        CheckConstraint("prep_minutes > 0"),
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str | None] = mapped_column(Text, unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text)
    is_eval: Mapped[bool] = mapped_column(default=False)

    city: Mapped[str] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)
    lat: Mapped[Decimal | None]
    lng: Mapped[Decimal | None]

    diet: Mapped[str] = mapped_column(Text)
    allergens: Mapped[list[str]] = mapped_column(ARRAY(Text))
    default_budget: Mapped[int | None]

    __table_args__ = (
        CheckConstraint(
            "(is_eval AND email IS NULL AND password_hash IS NULL) OR "
            "(NOT is_eval AND email IS NOT NULL AND password_hash IS NOT NULL)",
            name="check_user_credentials",
        ),
        CheckConstraint(
            "diet IN ('veg', 'nonveg', 'jain', 'eggetarian')",
            name="check_user_diet",
        ),
        CheckConstraint(
            "default_budget IS NULL OR default_budget > 0",
            name="check_user_default_budget",
        ),
        CheckConstraint(
            "lat BETWEEN -90 AND 90",
            name="check_user_latitude",
        ),
        CheckConstraint(
            "lng BETWEEN -180 AND 180",
            name="check_user_longitude",
        ),
        CheckConstraint(
            "(lat IS NULL) = (lng IS NULL)",
            name="check_user_coordinate_pair",
        ),
    )


class Cart(Base):
    __tablename__ = "carts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), unique=True
    )
    restaurant_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("restaurants.id")
    )
    revision: Mapped[int] = mapped_column(server_default="0")
    current_allergens: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default="{}"
    )
    current_budget: Mapped[int | None]
    budget_under: Mapped[bool] = mapped_column(server_default="false")

    items: Mapped[list["CartItem"]] = relationship(back_populates="cart")

    __table_args__ = (
        CheckConstraint("revision >= 0", name="check_cart_revision"),
        CheckConstraint("current_budget > 0", name="check_cart_budget"),
        CheckConstraint(
            "current_budget IS NOT NULL OR NOT budget_under",
            name="check_cart_budget_mode",
        ),
    )


class CartItem(Base):
    __tablename__ = "cart_items"

    cart_id: Mapped[int] = mapped_column(
        ForeignKey("carts.id"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(
        Text, ForeignKey("dishes.id"), primary_key=True
    )
    quantity: Mapped[int]

    cart: Mapped["Cart"] = relationship(back_populates="items")

    __table_args__ = (
        CheckConstraint("quantity > 0", name="check_cart_item_quantity"),
    )
