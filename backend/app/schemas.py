from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime, BaseModel, ConfigDict, EmailStr, Field,
    SecretStr, StringConstraints, field_validator, model_validator,
)


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: SecretStr = Field(min_length=15, max_length=128)
    city: str
    address: str
    lat: Decimal | None = Field(default=None, ge=-90, le=90)
    lng: Decimal | None = Field(default=None, ge=-180, le=180)
    diet: Literal["veg", "nonveg", "jain", "eggetarian"]
    allergens: list[str]
    default_budget: int | None = Field(default=None, gt=0, strict=True)

    @field_validator("city", "address")
    @classmethod
    def validate_location(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("City and address cannot be blank")
        return value

    @model_validator(mode="after")
    def validate_coordinates(self) -> Self:
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Latitude and longitude must be provided together")
        return self

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, values: list[str]) -> list[str]:
        cleaned = []
        for value in values:
            value = value.strip().lower()
            if not value:
                raise ValueError("Allergen names cannot be blank")
            cleaned.append(value)
        return cleaned



class RegisterResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=128)


class LoginResponse(BaseModel):
    token: str = Field(repr=False)


class UserProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr | None
    city: str
    address: str | None
    lat: Decimal | None
    lng: Decimal | None
    diet: Literal["veg", "nonveg", "jain", "eggetarian"]
    allergens: list[str]
    default_budget: int | None


class UserProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: str | None = None
    address: str | None = None
    lat: Decimal | None = Field(default=None, ge=-90, le=90)
    lng: Decimal | None = Field(default=None, ge=-180, le=180)
    diet: Literal["veg", "nonveg", "jain", "eggetarian"] | None = None
    allergens: list[str] | None = None
    default_budget: int | None = Field(default=None, gt=0, strict=True)

    @model_validator(mode="after")
    def validate_update(self) -> Self:
        fields = self.model_fields_set

        if not fields:
            raise ValueError("At least one field must be provided")

        for field in ("city", "address", "diet", "allergens"):
            if field in fields and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")

        if ("lat" in fields) != ("lng" in fields):
            raise ValueError("Latitude and longitude must be updated together")

        if (self.lat is None) != (self.lng is None):
            raise ValueError("Both coordinates must be set or cleared")

        if self.city is not None:
            self.city = RegisterRequest.validate_location(self.city)

        if self.address is not None:
            self.address = RegisterRequest.validate_location(self.address)

        if self.allergens is not None:
            self.allergens = RegisterRequest.validate_allergens(self.allergens)

        return self


class EvalTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: Literal["veg", "nonveg", "jain", "eggetarian"]
    allergens: list[str]
    city: str
    budget: int = Field(gt=0, strict=True)

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str) -> str:
        return RegisterRequest.validate_location(value)

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, values: list[str]) -> list[str]:
        return RegisterRequest.validate_allergens(values)


class RestaurantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    city: str
    cuisine: str
    lat: Decimal
    lng: Decimal
    rating: Decimal
    open_hours: str
    is_open: bool
    price_band: int


class DishResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    restaurant_id: str
    name: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: Decimal


class DishSearchResponse(DishResponse):
    distance_km: float | None = None
    eta_minutes: int | None = None
    eta_source: Literal["profile", "city_reference"] | None = None


class RestaurantMatch(RestaurantResponse):
    matching_dishes: list[DishSearchResponse]


class RestaurantSearchResult(BaseModel):
    restaurants: list[RestaurantMatch]


class MenuResult(BaseModel):
    restaurant_id: str
    restaurant_name: str
    is_open: bool
    dishes: list[DishResponse]


class CartItemResponse(BaseModel):
    dish_id: str
    dish_name: str
    quantity: int = Field(gt=0)
    unit_price: int = Field(gt=0)
    subtotal: int = Field(gt=0)


class CartResponse(BaseModel):
    restaurant_id: str | None
    revision: int = Field(ge=0)
    items: list[CartItemResponse]
    total: int = Field(ge=0)


class CartViewResponse(CartResponse):
    current_allergens: list[str]
    current_budget: int | None = Field(gt=0)
    budget_under: bool


class CartItemAddRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    quantity: int = Field(gt=0, strict=True)


class CartItemQuantityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(ge=0, strict=True)


class CartItemReplaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    replacement_dish_id: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1)
    ]


class CartBudgetOverrideRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: int = Field(gt=0, le=2_147_483_647, strict=True)
    under: bool = Field(default=False, strict=True)


class CartRestrictionsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allergens: list[str] = Field(default_factory=list)
    budget: CartBudgetOverrideRequest | None = None

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, values: list[str]) -> list[str]:
        return RegisterRequest.validate_allergens(values)


class OrderDeliveryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: str = Field(min_length=1)
    address: str | None = Field(min_length=1)
    distance_km: float = Field(ge=0, allow_inf_nan=False)
    eta_minutes: int = Field(gt=0)
    eta_source: Literal["profile", "city_reference"]


class OrderPreviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: UUID
    expires_at: AwareDatetime
    restaurant_id: str = Field(min_length=1)
    restaurant_name: str = Field(min_length=1)
    items: list[CartItemResponse] = Field(min_length=1)
    total: int = Field(gt=0)
    delivery: OrderDeliveryResponse
    requires_additional_confirmation: bool


class OrderRestrictionsSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: Literal["veg", "nonveg", "jain", "eggetarian"]
    allergens: list[str]
    budget: int | None = Field(gt=0)
    budget_under: bool


class OrderConfirmationSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restaurant_id: str = Field(min_length=1)
    restaurant_name: str = Field(min_length=1)
    restaurant_city: str = Field(min_length=1)
    items: list[CartItemResponse] = Field(min_length=1)
    total: int = Field(gt=0)
    delivery: OrderDeliveryResponse
    delivery_lat: Decimal = Field(ge=-90, le=90)
    delivery_lng: Decimal = Field(ge=-180, le=180)
    restrictions: OrderRestrictionsSnapshot
    requires_additional_confirmation: bool


class AdditionalConfirmationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ADDITIONAL_CONFIRMATION_REQUIRED"]
    confirmation_id: UUID
    second_confirmation_id: UUID
    expires_at: AwareDatetime
    total: int = Field(gt=0)


class OrderPlacementRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: UUID
    second_confirmation_id: UUID | None = None


class OrderPlacementResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["PLACED"]
    order_id: int = Field(gt=0)
    total: int = Field(gt=0)
    placed_at: AwareDatetime


class OrderSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: int = Field(gt=0)
    restaurant_id: str = Field(min_length=1)
    restaurant_name: str = Field(min_length=1)
    restaurant_city: str = Field(min_length=1)
    total: int = Field(gt=0)
    placed_at: AwareDatetime
    status: Literal[
        "PLACED",
        "ACCEPTED",
        "PREPARING",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
        "CANCELLED",
    ]


class OrderDetailResponse(OrderSummaryResponse):
    items: list[CartItemResponse] = Field(min_length=1)
    delivery: OrderDeliveryResponse
