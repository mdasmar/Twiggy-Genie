from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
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


class OrderConfirmation(Base):
    __tablename__ = "order_confirmations"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    cart_id: Mapped[int] = mapped_column(ForeignKey("carts.id"))
    cart_revision: Mapped[int]
    preview_snapshot: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    second_confirmation_id: Mapped[UUID | None] = mapped_column(unique=True)

    __table_args__ = (
        CheckConstraint(
            "cart_revision >= 0",
            name="check_confirmation_cart_revision",
        ),
        CheckConstraint(
            "jsonb_typeof(preview_snapshot) = 'object'",
            name="check_confirmation_snapshot_object",
        ),
        CheckConstraint(
            "expires_at = created_at + INTERVAL '5 minutes'",
            name="check_confirmation_expiration",
        ),
        CheckConstraint(
            "consumed_at IS NULL OR "
            "(consumed_at >= created_at AND consumed_at < expires_at)",
            name="check_confirmation_consumption",
        ),
        CheckConstraint(
            "(first_approved_at IS NULL) = (second_confirmation_id IS NULL)",
            name="check_second_confirmation_pair",
        ),
        CheckConstraint(
            "first_approved_at IS NULL OR "
            "(first_approved_at >= created_at AND first_approved_at < expires_at)",
            name="check_first_approval_time",
        ),
        CheckConstraint(
            "second_confirmation_id IS NULL OR second_confirmation_id <> id",
            name="check_distinct_confirmation_ids",
        ),
        CheckConstraint(
            "first_approved_at IS NULL OR consumed_at IS NULL OR "
            "consumed_at >= first_approved_at",
            name="check_confirmation_approval_sequence",
        ),
    )


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    confirmation_id: Mapped[UUID] = mapped_column(
        ForeignKey("order_confirmations.id"), unique=True
    )
    cart_id: Mapped[int] = mapped_column(ForeignKey("carts.id"))
    cart_revision: Mapped[int]
    restaurant_id: Mapped[str] = mapped_column(
        Text, ForeignKey("restaurants.id")
    )
    restaurant_name: Mapped[str] = mapped_column(Text)
    restaurant_city: Mapped[str] = mapped_column(Text)
    total: Mapped[int] = mapped_column(BigInteger)
    delivery_snapshot: Mapped[dict] = mapped_column(JSONB)
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order"
    )

    __table_args__ = (
        CheckConstraint(
            "cart_revision >= 0",
            name="check_order_cart_revision",
        ),
        UniqueConstraint(
            "cart_id", "cart_revision",
            name="unique_order_cart_revision",
        ),
        CheckConstraint("total > 0", name="check_order_total"),
        CheckConstraint(
            "jsonb_typeof(delivery_snapshot) = 'object'",
            name="check_order_delivery_snapshot",
        ),
        CheckConstraint(
            "cancelled_at IS NULL OR "
            "(cancelled_at >= placed_at AND "
            "cancelled_at < placed_at + INTERVAL '60 seconds')",
            name="check_order_cancellation_time",
        ),
    )


class OrderItem(Base):
    __tablename__ = "order_items"

    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(
        Text, ForeignKey("dishes.id"), primary_key=True
    )
    dish_name: Mapped[str] = mapped_column(Text)
    unit_price: Mapped[int]
    quantity: Mapped[int]

    order: Mapped["Order"] = relationship(
        back_populates="items"
    )

    __table_args__ = (
        CheckConstraint("unit_price > 0", name="check_order_item_unit_price"),
        CheckConstraint("quantity > 0", name="check_order_item_quantity"),
    )
