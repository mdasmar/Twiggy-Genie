from decimal import Decimal
from typing import Literal, Self

from pydantic import (
    BaseModel, ConfigDict, EmailStr, Field,
    SecretStr, field_validator, model_validator,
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
